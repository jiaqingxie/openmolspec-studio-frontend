"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorMessage, type LiveRunResponse } from "./api";
import { summarizeAttachmentsForPrompt } from "./chemistry-client";
import { formatToolName } from "./science";
import type {
  Conversation,
  ConversationSummary,
  Message,
  MessageInput,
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
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

function persistConversations(list: Conversation[]): void {
  if (typeof window === "undefined") return;
  try {
    // Strip heavy inline spectrum arrays before saving to localStorage to stay under quota
    const trimmed = list.slice(0, 30).map((conv) => ({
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
    localStorage.setItem(STORAGE_KEY, JSON.stringify(trimmed));
  } catch {
    /* ignore quota errors */
  }
}

function titleFromPrompt(text: string): string {
  const firstLine = text.trim().split(/\r?\n/)[0] || "新的探索";
  const cleaned = firstLine.replace(/\{[\s\S]*\}/g, "").trim() || firstLine;
  return cleaned.length > 26 ? `${cleaned.slice(0, 26)}…` : cleaned;
}

function parseEventsToTools(events: LiveRunResponse["events"]): ToolRecord[] {
  const map = new Map<string, ToolRecord>();
  for (const ev of events || []) {
    const data = ev.data || {};
    if (ev.type === "tool_start") {
      const id = String(data.id || `tool_${map.size + 1}`);
      map.set(id, {
        id,
        name: String(data.name || "tool"),
        args:
          data.args && typeof data.args === "object"
            ? (data.args as Record<string, unknown>)
            : {},
        status: "running",
      });
    } else if (ev.type === "tool_end") {
      const id = String(data.id || "");
      const existing = map.get(id);
      map.set(id || `tool_${map.size + 1}`, {
        id: id || `tool_${map.size + 1}`,
        name: String(data.name || existing?.name || "tool"),
        args: existing?.args || {},
        status: "completed",
        elapsed_seconds:
          typeof data.elapsed_seconds === "number"
            ? data.elapsed_seconds
            : undefined,
        cache_hit: Boolean(data.cache_hit),
        result:
          data.result && typeof data.result === "object"
            ? (data.result as Record<string, unknown>)
            : undefined,
      });
    }
  }
  return Array.from(map.values());
}

function stageLabelFromRun(run: LiveRunResponse, elapsedSec: number): string {
  if (run.status === "queued") return `正在排队等待推理引擎… (${elapsedSec}s)`;
  const evs = run.events || [];
  const latestTool = [...evs]
    .reverse()
    .find((e) => e.type === "tool_start" || e.type === "status");
  if (run.live_stream?.content) {
    return `${run.live_stream.model || "MindSpec"} 正在生成回答…`;
  }
  if (run.live_stream?.reasoning) {
    return `${run.live_stream.model || "DeepSeek"} 正在深度思考… (${elapsedSec}s)`;
  }
  if (latestTool?.type === "tool_start" && latestTool.data?.name) {
    return `正在调用 ${formatToolName(String(latestTool.data.name))}…`;
  }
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
  const [error, setError] = useState<string | null>(null);

  const conversationsRef = useRef<Conversation[]>([]);
  const controllerRef = useRef<AbortController | null>(null);
  const generationRef = useRef(0);

  const commitConversations = useCallback((next: Conversation[]) => {
    conversationsRef.current = next;
    setConversations(next);
    persistConversations(next);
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
    const stored = loadStoredConversations();
    conversationsRef.current = stored;
    setConversations(stored);
  }, []);

  const openConversation = useCallback((id: string) => {
    controllerRef.current?.abort();
    ++generationRef.current;
    const found = conversationsRef.current.find((c) => c.id === id);
    if (!found) return;
    setConversationId(found.id);
    setBusy(false);
    setCancelling(false);
    setConnection("idle");
    setError(null);
    setLoading(false);
    setState(emptyRunState(found.messages));
    try {
      localStorage.setItem(ACTIVE_KEY, found.id);
    } catch {}
  }, []);

  const newConversation = useCallback(() => {
    controllerRef.current?.abort();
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

  const send = useCallback(
    async (input: MessageInput): Promise<boolean> => {
      if (busy) return false;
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

      let targetId = conversationId;
      let previousMessages: Message[] = [];
      if (!targetId) {
        targetId = `conv_${crypto.randomUUID().slice(0, 12)}`;
        const created: Conversation = {
          id: targetId,
          title: titleFromPrompt(input.content),
          created_at: now,
          updated_at: now,
          messages: [userMessage, assistantPlaceholder],
          active_run_id: null,
        };
        commitConversations([created, ...conversationsRef.current]);
        setConversationId(targetId);
        try {
          localStorage.setItem(ACTIVE_KEY, targetId);
        } catch {}
      } else {
        const existing = conversationsRef.current.find((c) => c.id === targetId);
        previousMessages = existing?.messages || [];
        const updatedList = conversationsRef.current.map((c) =>
          c.id === targetId
            ? {
                ...c,
                updated_at: now,
                messages: [...c.messages, userMessage, assistantPlaceholder],
              }
            : c,
        );
        commitConversations(updatedList);
      }

      const initialMessages = [
        ...previousMessages,
        userMessage,
        assistantPlaceholder,
      ];

      controllerRef.current?.abort();
      const abort = new AbortController();
      controllerRef.current = abort;
      const version = ++generationRef.current;

      setBusy(true);
      setError(null);
      setConnection("connected");
      setState({
        messages: initialMessages,
        runId: null,
        assistantId,
        tools: [],
        reasoning: "",
        stage: "正在提交至 MindSpec 智能体…",
        error: null,
        terminal: false,
      });

      const started = performance.now();
      const attachmentContext = summarizeAttachmentsForPrompt(
        input.attachments || [],
      );
      const effectivePrompt = attachmentContext
        ? `${input.content}\n\n${attachmentContext}`
        : input.content;

      const llmHistory = previousMessages
        .filter((m) => m.status === "completed" && m.content.trim())
        .slice(-8)
        .map((m) => ({ role: m.role, content: m.content }));

      const updateAssistant = (patch: Partial<Message>) => {
        setState((prev) => ({
          ...prev,
          messages: prev.messages.map((m) =>
            m.id === assistantId ? { ...m, ...patch } : m,
          ),
        }));
      };

      const saveFinalAssistant = (finalMsg: Message) => {
        const nextList = conversationsRef.current.map((c) =>
          c.id === targetId
            ? {
                ...c,
                updated_at: new Date().toISOString(),
                messages: c.messages.map((m) =>
                  m.id === assistantId ? finalMsg : m,
                ),
              }
            : c,
        );
        commitConversations(nextList);
      };

      try {
        const submitted = await api.submitAgentRun(
          effectivePrompt,
          llmHistory,
          abort.signal,
        );
        if (abort.signal.aborted || version !== generationRef.current)
          return false;

        const runId = submitted.id;
        setState((prev) => ({ ...prev, runId }));

        let consecutiveErrors = 0;
        let lastTools: ToolRecord[] = [];
        let lastReasoning = "";

        for (let tick = 0; tick < 900; tick++) {
          if (abort.signal.aborted || version !== generationRef.current)
            return false;

          let job: LiveRunResponse;
          try {
            job = await api.getRun(runId, abort.signal);
            consecutiveErrors = 0;
            setConnection("connected");
          } catch (problem) {
            if (abort.signal.aborted || version !== generationRef.current)
              return false;
            consecutiveErrors++;
            if (consecutiveErrors >= 6) throw problem;
            setConnection("reconnecting");
            await sleep(
              Math.min(800 * 2 ** (consecutiveErrors - 1), 6000),
              abort.signal,
            );
            continue;
          }

          const tools = parseEventsToTools(job.events);
          if (tools.length) lastTools = tools;
          const live = job.live_stream;
          if (live?.reasoning) lastReasoning = live.reasoning;
          const elapsedSec = Math.round((performance.now() - started) / 1000);

          if (job.status === "completed") {
            const res = job.result || {};
            const multiResults =
              Array.isArray(res.results) && res.results.length
                ? res.results.filter(Boolean)
                : res.result
                  ? [res.result]
                  : [];
            const finalReasoning = res.reasoning || lastReasoning || undefined;
            const finalMsg: Message = {
              id: assistantId,
              role: "assistant",
              content: res.answer || "已完成分析。",
              reasoning: finalReasoning,
              created_at: now,
              status: "completed",
              attachments: [],
              tool_calls: lastTools,
              results: multiResults,
              meta: {
                model: res.model || live?.model || "MindSpec Harness",
                elapsed_s: Number(((performance.now() - started) / 1000).toFixed(1)),
                transport: res.transport || "MCP stdio + Warm Worker",
                tasks: res.tasks,
              },
            };
            saveFinalAssistant(finalMsg);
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

        throw new Error("计算等待超时，请稍后重试。");
      } catch (problem) {
        if (abort.signal.aborted) {
          const stoppedMsg: Message = {
            id: assistantId,
            role: "assistant",
            content: "已停止本次对话输出。",
            created_at: now,
            status: "failed",
            attachments: [],
            tool_calls: [],
          };
          saveFinalAssistant(stoppedMsg);
          updateAssistant(stoppedMsg);
          setBusy(false);
          setCancelling(false);
          setConnection("idle");
          return false;
        }
        const msg = errorMessage(problem);
        const failedMsg: Message = {
          id: assistantId,
          role: "assistant",
          content: "",
          created_at: now,
          status: "failed",
          attachments: [],
          tool_calls: [],
        };
        saveFinalAssistant(failedMsg);
        setState((prev) => ({
          ...prev,
          error: msg,
          stage: "",
          terminal: true,
          messages: prev.messages.map((m) =>
            m.id === assistantId ? failedMsg : m,
          ),
        }));
        setError(msg);
        setBusy(false);
        setConnection("disconnected");
        return false;
      }
    },
    [busy, commitConversations, conversationId],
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
    refreshHistory,
    openConversation,
    newConversation,
    deleteConversation,
    send,
    cancelRun,
  };
}
