"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, errorMessage, type LiveRunResponse } from "./api";
import { spectrumInputs, summarizeAttachmentsForPrompt, xyzInput } from "./chemistry-client";
import { completedHistory, previousRun, resultSteps, toolAttempts } from "./turns";
import { formatToolName } from "./science";
import type {
  Conversation,
  ConversationSummary,
  Message,
  MessageInput,
  RunReference,
  ToolRecord,
} from "./types";

const STORAGE_KEY = "mindspec.app.conversations.v1";
const ACTIVE_KEY = "mindspec.app.active_conversation.v1";

export interface LiveChatState {
  messages: Message[];
  runId: string | null;
  assistantId: string | null;
  tools: ToolRecord[];
  reasoning: string;
  stage: string;
  error: string | null;
  terminal: boolean;
}

function emptyRunState(messages: Message[] = []): LiveChatState {
  return {
    messages,
    runId: null,
    assistantId: null,
    tools: [],
    reasoning: "",
    stage: "",
    error: null,
    terminal: false,
  };
}

function loadStoredConversations(): Conversation[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]");
    if (!Array.isArray(raw)) return [];
    return raw.filter((item) => item && typeof item.id === "string" && Array.isArray(item.messages))
      .map((conversation: Conversation) => ({
        ...conversation,
        messages: conversation.messages.filter((m) => m && typeof m.content === "string").map(interruptedMessage),
      }));
  } catch {
    return [];
  }
}

function interruptedMessage(message: Message): Message {
  if (message.status !== "running" && message.tool_calls?.some(t => t.status === "running")) {
    return {...message, tool_calls:message.tool_calls.map(t =>
      t.status === "running" ? {...t, status:"interrupted"} : t)};
  }
  if (message.status !== "running" || message.recovery) return message;
  return { ...message, status: "failed", content: "未收到任务编号，无法确认是否已提交。请先核对任务记录。" };
}

function persistConversations(list: Conversation[]): boolean {
  if (typeof window === "undefined") return false;
  try {
    // Strip heavy inline spectrum arrays before saving to localStorage to stay under quota
    const recent = [...list].sort((a,b) => b.updated_at.localeCompare(a.updated_at));
    const trimmed = recent.filter((c,i) => i < 30 || c.messages.some((m) => m.recovery)).map((conv) => ({
      ...conv,
      messages: conv.messages.map((msg) => ({
        ...msg,
        attachments: (msg.attachments || []).map((att) => ({
          ...att,
          spectrum:
            att.spectrum && att.spectrum.wavenumber.length > 2500
              ? undefined
              : att.spectrum,
        })),
      })),
    }));
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(trimmed));
    } catch {
      // Verbose tool events often duplicate the result arrays.
      const compact = trimmed.map((c) => ({
        ...c,
        messages: c.messages.map((m) => ({
          ...m, reasoning: undefined,
          tool_calls: m.tool_calls?.map(({ id, name, status, error }) => ({ id, name, status, error, args: {} })),
        })),
      }));
      localStorage.setItem(STORAGE_KEY, JSON.stringify(compact));
    }
    return true;
  } catch {
    return false;
  }
}

function titleFromPrompt(text: string): string {
  const firstLine = text.trim().split(/\r?\n/)[0] || "新的探索";
  const cleaned = firstLine.replace(/\{[\s\S]*\}/g, "").trim() || firstLine;
  return cleaned.length > 26 ? `${cleaned.slice(0, 26)}…` : cleaned;
}

function stageLabelFromRun(run: LiveRunResponse, elapsedSec: number): string {
  if (run.status === "queued") return `正在排队等待推理引擎… (${elapsedSec}s)`;
  const evs = run.events || [];
  const latestTool = [...evs]
    .reverse()
    .find((e) => e && ["tool_start","tool_end","tool_error","status"].includes(e.type));
  if (run.live_stream?.content) {
    return `${run.live_stream.model || "MindSpec"} 正在生成回答…`;
  }
  if (run.live_stream?.reasoning) {
    return `${run.live_stream.model || "MindSpec"} 正在深度思考… (${elapsedSec}s)`;
  }
  if (latestTool?.type === "tool_start" && latestTool.data?.name) {
    return `正在调用 ${formatToolName(String(latestTool.data.name))}…`;
  }
  if (latestTool?.type === "tool_error") return "正在处理工具返回的错误…";
  if (latestTool?.type === "tool_end") return "正在整理计算结果…";
  if (latestTool?.type === "status" && latestTool.data?.label) {
    return String(latestTool.data.label);
  }
  return `正在运行 MindSpec 智能体… (${elapsedSec}s)`;
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    }
    if (signal.aborted) onAbort();
    else signal.addEventListener("abort", onAbort, { once: true });
  });
}

export function useChat() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [state, setState] = useState<LiveChatState>(() => emptyRunState());
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [connection, setConnection] = useState<
    "idle" | "connected" | "reconnecting" | "disconnected"
  >("idle");
  const [storageWarning, setStorageWarning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const conversationsRef = useRef<Conversation[]>([]);
  const controllerRef = useRef<AbortController | null>(null);
  const generationRef = useRef(0);

  const commitConversations = useCallback((next: Conversation[]) => {
    conversationsRef.current = next;
    setConversations(next);
    setStorageWarning(!persistConversations(next));
  }, []);

  useEffect(() => {
    const stored = loadStoredConversations();
    conversationsRef.current = stored;
    setConversations(stored);
    try {
      const urlId = new URL(window.location.href).searchParams.get("conversation");
      const savedId = urlId || localStorage.getItem(ACTIVE_KEY);
      const found = stored.find((c) => c.id === savedId);
      if (found) {
        setConversationId(found.id);
        setState(emptyRunState(found.messages));
      }
    } catch {
      /* ignore URL/storage errors */
    }
    return () => {
      ++generationRef.current;
      controllerRef.current?.abort();
      controllerRef.current = null;
    };
  }, []);

  const history: ConversationSummary[] = conversations.map(
    ({ id, title, created_at, updated_at }) => ({
      id,
      title,
      created_at,
      updated_at,
    }),
  );

  const refreshHistory = useCallback(async () => {
    if (controllerRef.current || storageWarning) return;
    const stored = loadStoredConversations();
    conversationsRef.current = stored;
    setConversations(stored);
  }, [storageWarning]);

  const openConversation = useCallback((id: string) => {
    const found = conversationsRef.current.find((c) => c.id === id);
    if (!found) return;
    if (id === conversationId && controllerRef.current) return;
    controllerRef.current?.abort();
    controllerRef.current = null;
    ++generationRef.current;
    setConversationId(found.id);
    setBusy(false);
    setCancelling(false);
    setConnection("idle");
    setError(null);
    setLoading(false);
    setState(emptyRunState(found.messages.map(interruptedMessage)));
    try {
      localStorage.setItem(ACTIVE_KEY, found.id);
    } catch {}
  }, [conversationId]);

  const newConversation = useCallback(() => {
    controllerRef.current?.abort();
    controllerRef.current = null;
    ++generationRef.current;
    setConversationId(null);
    setBusy(false);
    setCancelling(false);
    setConnection("idle");
    setError(null);
    setLoading(false);
    setState(emptyRunState());
    try {
      localStorage.removeItem(ACTIVE_KEY);
    } catch {}
  }, []);

  const deleteConversation = useCallback(
    (id: string) => {
      if (id === conversationId && busy) return;
      const next = conversationsRef.current.filter((c) => c.id !== id);
      commitConversations(next);
      if (id === conversationId) {
        setConversationId(null);
        setState(emptyRunState());
        try {
          localStorage.removeItem(ACTIVE_KEY);
        } catch {}
      }
    },
    [busy, commitConversations, conversationId],
  );

  // Both paths share polling and completion. Only a fresh user action may submit a POST.
  const track = useCallback(async (
    conversation: Conversation,
    assistant: Message,
    input?: MessageInput,
  ): Promise<boolean> => {
      if (controllerRef.current) return false;
      const targetId = conversation.id;
      const assistantId = assistant.id;
      const now = assistant.created_at;
      let reference = assistant.recovery;
      const initialMessages = conversation.messages.map((m) => m.id === assistantId
        ? { ...assistant, status: "running" as const, content: "" } : m);
      const abort = new AbortController();
      controllerRef.current = abort;
      const version = ++generationRef.current;

      setBusy(true);
      setCancelling(false);
      setError(null);
      setConnection("connected");
      setState({
        messages: initialMessages,
        runId: null,
        assistantId,
        tools: [],
        reasoning: "",
        stage: input ? "正在提交至 MindSpec 智能体…" : "正在查询原任务…",
        error: null,
        terminal: false,
      });

      const started = performance.now();
      const updateAssistant = (patch: Partial<Message>) => {
        setState((prev) => ({
          ...prev,
          messages: prev.messages.map((m) =>
            m.id === assistantId ? { ...m, ...patch } : m,
          ),
        }));
      };

      const saveAssistant = (message: Message) => {
        const next = conversationsRef.current.map((c) => c.id === targetId
          ? {
              ...c,
              active_run_id: message.status === "running" ? message.recovery?.id ?? null : null,
              updated_at: new Date().toISOString(),
              messages: c.messages.map((m) => m.id === assistantId ? message : m),
            }
          : c);
        commitConversations(next);
      };
      const remember = (ref: RunReference) => {
        reference = ref;
        saveAssistant({ ...assistant, status: "running", content: "", recovery: ref });
      };

      let lastTools: ToolRecord[] = [];
      let acknowledged = false;
      try {
        let submitted: { id: string; base: string };
        if (input) {
          const attachments = input.attachments || [];
          const context = summarizeAttachmentsForPrompt(attachments.filter(a => a.kind === "molecule"));
          const previousMessages = conversation.messages.slice(0, -2);
          const previous = previousRun(previousMessages);
          submitted = await api.submitAgentRun(
            context ? input.content + "\n\n" + context : input.content,
            completedHistory(previousMessages), abort.signal, previous,
            (base, requestId) => remember({base, requestId, id:null}),
            spectrumInputs(attachments),
            xyzInput(attachments),
          );
        } else {
          if (!reference) throw new Error("任务编号不可用。");
          submitted = await api.recoverRun(reference.base, reference.id, reference.requestId, abort.signal);
        }
        if (version !== generationRef.current) return false;
        acknowledged = true;
        remember(submitted);
        abort.signal.throwIfAborted();
        const runId = submitted.id;
        setState((prev) => ({ ...prev, runId }));

        let consecutiveErrors = 0;
        let lastReasoning = "";

        for (let tick = 0; performance.now() - started < 15 * 60 * 1000; tick++) {
          if (version !== generationRef.current) return false;
          abort.signal.throwIfAborted();

          let job: LiveRunResponse;
          try {
            job = await api.getRun(runId, abort.signal, submitted.base);
            if (version !== generationRef.current) return false;
            abort.signal.throwIfAborted();
            consecutiveErrors = 0;
            setConnection("connected");
          } catch (problem) {
            if (version !== generationRef.current) return false;
            abort.signal.throwIfAborted();
            if (problem instanceof ApiError && [401,403,404,410].includes(problem.status)) throw problem;
            consecutiveErrors++;
            if (consecutiveErrors >= 6) throw problem;
            setConnection("reconnecting");
            await sleep(
              Math.min(800 * 2 ** (consecutiveErrors - 1), 6000),
              abort.signal,
            );
            continue;
          }

          const terminal = job.status === "completed" || job.status === "failed";
          const tools = toolAttempts(job.events, terminal);
          if (tools.length) lastTools = tools;
          else if (terminal) lastTools = lastTools.map(t =>
            t.status === "running" ? {...t, status:"interrupted"} : t);
          const live = job.live_stream;
          if (live?.reasoning) lastReasoning = live.reasoning;
          const elapsedSec = Math.round((performance.now() - started) / 1000);

          if (job.status === "completed" || (job.status === "failed" && job.result)) {
            const res = job.result || {};
            const { results, steps, incomplete, unassigned } = resultSteps(res);
            const failed = job.status === "failed" || incomplete;
            const finalReasoning = res.reasoning || lastReasoning || undefined;
            const finalMsg: Message = {
              id: assistantId,
              role: "assistant",
              content: incomplete && job.status === "completed"
                ? "部分结果与执行记录不一致，请查看各项任务的状态。"
                : res.answer || job.error || (failed ? "部分任务未完成。" : "已完成分析。"),
              reasoning: finalReasoning,
              created_at: now,
              status: failed ? "failed" : "completed",
              attachments: [],
              tool_calls: lastTools,
              results,
              unassignedResults: unassigned.length ? unassigned : undefined,
              meta: {
                ...(res.tasks?.length || res.clarification_kind || res.transport === "Input clarification"
                   || res.has_spectra === true || res.has_xyz === true || failed
                  ? { run_id: runId, api_base: submitted.base } : {}),
                model: res.model || live?.model || "MindSpec Harness",
                elapsed_s: input ? Number(((performance.now() - started) / 1000).toFixed(1)) : undefined,
                transport: res.transport || "MCP stdio + Warm Worker",
                tasks: res.tasks, steps,
              },
            };
            saveAssistant(finalMsg);
            setState((prev) => ({
              ...prev,
              tools: lastTools,
              reasoning: finalReasoning || "",
              stage: "",
              terminal: true,
              messages: prev.messages.map((m) =>
                m.id === assistantId ? finalMsg : m,
              ),
            }));
            setBusy(false);
            setConnection("idle");
            return true;
          }

          if (job.status === "failed") {
            reference = undefined;
            throw new Error(job.error || "智能体执行失败，请稍后重试。");
          }

          setState((prev) => ({
            ...prev,
            tools: lastTools,
            reasoning: lastReasoning,
            stage: stageLabelFromRun(job, elapsedSec),
            messages: prev.messages.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    content: live?.content || m.content,
                    reasoning: lastReasoning || m.reasoning,
                    tool_calls: lastTools,
                  }
                : m,
            ),
          }));

          await sleep(tick < 20 ? 200 : 350, abort.signal);
        }

        throw new Error("等待超时，可继续查询原任务。");
      } catch (problem) {
        if (version !== generationRef.current) return false;
        const stopped = abort.signal.aborted;
        const httpError = problem instanceof ApiError && problem.code === "http_error";
        const rejected = input && !acknowledged && httpError && [400,401,403,413,422,429].includes(problem.status);
        if (rejected) reference = undefined;
        const expired = httpError && [404,410].includes(problem.status) && !!reference;
        let content = errorMessage(problem);
        if (stopped) content = reference ? "已停止等待，原任务可能仍在运行。" : "已停止本次对话输出。";
        else if (expired) content = "未找到原任务，可能尚未接单或记录已过期。";
        else if (reference && !(problem instanceof ApiError && problem.code === "different_service")) {
          content = "暂时无法取得任务结果。可以继续查询，无需重新提交。";
        }
        const failedMsg: Message = {
          id: assistantId, role: "assistant", created_at: now,
          content, status: "failed", recovery: reference, attachments: [], tool_calls: reference ? [] : lastTools.filter(t => t.status !== "running"),
        };
        saveAssistant(failedMsg);
        updateAssistant(failedMsg);
        setState((prev) => ({...prev, stage: "", tools: [], reasoning: "", terminal: true}));
        setBusy(false);
        setCancelling(false);
        setConnection(stopped ? "idle" : "disconnected");
        // Do not put a potentially accepted request back into the composer on a network failure.
        return Boolean(reference && !stopped);
      } finally {
        if (controllerRef.current === abort) controllerRef.current = null;
      }
    },
    [commitConversations],
  );

  const resumeRun = useCallback((assistantId?: string) => {
    const conversation = conversationsRef.current.find((c) => c.id === conversationId);
    if (!conversation || controllerRef.current) return;
    const pending = conversation.messages.find((m) => m.role === "assistant" && m.recovery &&
      (assistantId ? m.id === assistantId : m.status === "running"));
    if (pending) void track(conversation, pending);
  }, [conversationId, track]);

  useEffect(() => { resumeRun(); }, [resumeRun]);

  const send = useCallback(
    async (input: MessageInput): Promise<boolean> => {
      if (busy || controllerRef.current) return false;
      const now = new Date().toISOString();
      const userMessage: Message = {
        id: `msg_${crypto.randomUUID().slice(0, 12)}`,
        role: "user",
        content: input.content,
        created_at: now,
        status: "completed",
        attachments: input.attachments || [],
        tool_calls: [],
        context: input.context,
      };
      const assistantId = `msg_${crypto.randomUUID().slice(0, 12)}`;
      const assistantPlaceholder: Message = {
        id: assistantId,
        role: "assistant",
        content: "",
        created_at: now,
        status: "running",
        attachments: [],
        tool_calls: [],
      };

      const existing = conversationsRef.current.find((c) => c.id === conversationId);
      const targetId = existing?.id || `conv_${crypto.randomUUID().slice(0, 12)}`;
      const conversation: Conversation = {
        id: targetId,
        title: existing?.title || titleFromPrompt(input.content),
        created_at: existing?.created_at || now,
        updated_at: now,
        messages: [...(existing?.messages || []).map(interruptedMessage), userMessage, assistantPlaceholder],
        active_run_id: null,
      };
      commitConversations([conversation, ...conversationsRef.current.filter((c) => c.id !== targetId)]);
      setConversationId(targetId);
      try { localStorage.setItem(ACTIVE_KEY, targetId); } catch {}
      return track(conversation, assistantPlaceholder, input);
    },
    [busy, commitConversations, conversationId, track],
  );

  const cancelRun = useCallback(async () => {
    setCancelling(true);
    controllerRef.current?.abort();
  }, []);

  return {
    history,
    conversationId,
    state,
    loading,
    busy,
    cancelling,
    connection,
    error,
    setError,
    storageWarning,
    resumeRun,
    refreshHistory,
    openConversation,
    newConversation,
    deleteConversation,
    send,
    cancelRun,
  };
}
