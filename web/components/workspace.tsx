"use client";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState, type SetStateAction } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ArrowClockwiseIcon,
  ArrowUpIcon,
  AtomIcon,
  CaretDownIcon,
  ChatCircleIcon,
  CheckIcon,
  CubeIcon,
  FlaskIcon,
  ListIcon,
  PaperclipIcon,
  PlusIcon,
  SidebarSimpleIcon,
  SpinnerGapIcon,
  StopIcon,
  TrashIcon,
  WarningCircleIcon,
  WaveformIcon,
  XIcon,
} from "@phosphor-icons/react";
import { api, errorMessage } from "@/lib/api";
import {
  parseSpectrumFile,
  parseXyzMolecule,
} from "@/lib/chemistry-client";
import {
  createMessageInput,
  agentReadiness,
  appendPromptPreset,
  promptPresets,
  insertSmiles,
  settleSubmittedDraft,
  type ComposerDraft,
} from "@/lib/composer";
import { downloadJson, formatToolName } from "@/lib/science";
import { useChat } from "@/lib/use-chat";
import type {
  Attachment,
  Message,
  Modality,
  ServiceStatus,
  SpectrumMetadata,
  ToolRecord,
} from "@/lib/types";
import { AttachmentCard } from "./attachment-card";
import { AttachmentPreview } from "./attachment-preview";
import { MolspecMark } from "./brand";
import { MindSpecResultCard } from "./mindspec-result";
import { SidebarAccount } from "./sidebar-account";
import { SpectrumUpload } from "./spectrum-upload";
import { ModelPicker, StatusDialog } from "./status-dialog";

const MoleculeComposer = dynamic(() => import("./molecule-composer"), {
  ssr: false,
  loading: () => (
    <div className="loading-overlay" role="status">
      <SpinnerGapIcon size={22} className="spin" />
      正在打开分子编辑器…
    </div>
  ),
});

function ToolProgressView({ tools }: { tools: ToolRecord[] }) {
  if (!tools.length) return null;
  return (
    <div className="tool-progress">
      {tools.map((tool) => (
        <details key={tool.id} className="tool-step" data-status={tool.status}>
          <summary>
            {tool.status === "running" ? (
              <SpinnerGapIcon size={16} className="spin" />
            ) : tool.status !== "completed" ? (
              <WarningCircleIcon size={16} />
            ) : (
              <CheckIcon size={16} />
            )}
            <span>{tool.name === "spectra_predict" && typeof tool.args.task === "string"
              ? formatToolName(tool.args.task) : formatToolName(tool.name)}</span>
            <small>
              {tool.status === "running"
                ? "进行中"
                : tool.status === "failed"
                  ? "本次调用失败"
                : tool.status === "interrupted"
                  ? "已中断"
                : tool.elapsed_seconds != null
                  ? `${tool.elapsed_seconds.toFixed(2)} s${tool.cache_hit ? " · 热缓存" : ""}`
                  : "已返回"}
            </small>
            <CaretDownIcon size={13} />
          </summary>
          <div className="tool-data">
            {tool.error && <p className="tool-error">{tool.error}</p>}
            <strong>输入参数</strong>
            <pre>{JSON.stringify(tool.args, null, 2)}</pre>
            {tool.result && (
              <>
                <strong>工具返回</strong>
                <pre>{JSON.stringify(tool.result, null, 2)}</pre>
              </>
            )}
          </div>
        </details>
      ))}
    </div>
  );
}

function ChatMessage({
  message,
  tools,
  reasoning,
  running,
  stage,
  onResume,
  onAttachment,
  onOpenMolecule,
}: {
  message: Message;
  tools?: ToolRecord[];
  reasoning?: string;
  running?: boolean;
  stage?: string;
  onResume?: () => void;
  onAttachment: (attachment: Attachment) => void;
  onOpenMolecule: (smiles: string) => void;
}) {
  const user = message.role === "user";
  const activeTools = tools?.length ? tools : message.tool_calls || [];
  const activeReasoning = reasoning || message.reasoning || "";
  const steps = message.meta?.steps;
  const results = message.results || [];

  return (
    <article
      className={`message ${user ? "message-user" : "message-assistant"}`}
    >
      {!user && (
        <div className="assistant-label">
          <MolspecMark size={30} />
          <strong>MindSpec</strong>
          <small className="ms-assistant-sub">书生·析微</small>
          {message.status === "failed" && (
            <span className="failed-label">{message.unassignedResults?.length ? "有结果待核对"
              : results.length ? "已保留部分结果" : "本次回答已中断"}</span>
          )}
        </div>
      )}
      {message.attachments?.length > 0 && (
        <div className="message-attachments">
          {message.attachments.map((attachment) => (
            <AttachmentCard
              key={attachment.id}
              attachment={attachment}
              onOpen={() => onAttachment(attachment)}
            />
          ))}
        </div>
      )}
      {!user && activeReasoning && (
        <details className="ms-reasoning-box" open={running && !message.content}>
          <summary>
            <FlaskIcon size={14} />
            <span>思考过程</span>
            <CaretDownIcon size={13} />
          </summary>
          <div className="ms-reasoning-body">{activeReasoning}</div>
        </details>
      )}
      {!user && activeTools.length > 0 && (
        <ToolProgressView tools={activeTools} />
      )}
      {message.content && (
        <div className={`message-content ${user ? "" : "markdown"}`}>
          {user || (message.status === "failed" && !message.results?.length) ? (
            message.content
          ) : (
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: ({ children, ...props }) => (
                  <a {...props} target="_blank" rel="noopener noreferrer">
                    {children}
                  </a>
                ),
              }}
            >
              {message.content}
            </ReactMarkdown>
          )}
        </div>
      )}
      {!user && (results.length > 0 || !!steps?.length) && (
        <div className="ms-results-stack">
          {steps?.length ? steps.map((step, i) => {
            const item = step.resultIndex == null ? undefined : results[step.resultIndex];
            const label = step.task === "LLM" ? "模型解读" : step.task ? formatToolName(step.task) : "工具结果";
            const showLabel = steps.length > 1 || !item || step.task.startsWith("vibrational.gap.");
            return (
              <div key={i} className="ms-result-step" data-status={step.status}>
                {(showLabel || step.subject) && (
                  <div className="ms-result-source">
                    {steps.length > 1 && <span className="ms-step-number">{i + 1}</span>}
                    {showLabel && <span>{label}</span>}
                    {step.subject && <code>{step.subject}</code>}
                  </div>
                )}
                {item ? (
                  <MindSpecResultCard result={item} task={step.task} onOpenMolecule={onOpenMolecule} />
                ) : (
                  <div className="ms-step-notice">
                    <strong>{step.status === "skipped" ? "已跳过" : "未完成"}</strong>
                    {step.detail && <span>{step.detail}</span>}
                  </div>
                )}
              </div>
            );
          }) : results.map((item, idx) => (
            <MindSpecResultCard key={idx} result={item} task={message.meta?.tasks?.[idx]} onOpenMolecule={onOpenMolecule} />
          ))}
          {!!message.unassignedResults?.length && (
            <div className="ms-step-notice">
              <strong>未确认归属的结果</strong>
              <button type="button" className="text-button"
                onClick={() => downloadJson(message.unassignedResults, "mindspec-unassigned.json")}>
                下载原始 JSON
              </button>
            </div>
          )}
        </div>
      )}
      {running && (
        <div className="stream-status" role="status">
          <span className="thinking-dot" />
          {stage || "正在思考…"}
        </div>
      )}
      {!message.content && !running && message.status === "failed" && (
        <p className="error-text">
          暂时无法完成回答，请检查右下角服务状态或稍后重试。你的问题与附件已保留。
        </p>
      )}
      {message.recovery && !running && (
        <button type="button" className="text-button resume-run"
          disabled={!onResume} onClick={onResume}>
          <ArrowClockwiseIcon size={15} /> 查询原任务
        </button>
      )}
      {!user && message.meta && message.status === "completed" && (
        <div className="ms-message-meta">
          {[
            message.meta.model,
            message.meta.elapsed_s != null ? `${message.meta.elapsed_s} s` : null,
            message.meta.transport,
          ]
            .filter(Boolean)
            .join(" · ")}
        </div>
      )}
    </article>
  );
}

export function Workspace({
  composer,
  setComposer,
}: {
  composer: ComposerDraft;
  setComposer: (draft: SetStateAction<ComposerDraft>) => void;
}) {
  const chat = useChat();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const { text: draft, attachments } = composer;
  const composerVersion = useRef(0);

  function setDraft(text: string) {
    setComposer((previous) => ({ ...previous, text }));
  }
  function setAttachments(value: SetStateAction<Attachment[]>) {
    setComposer((previous) => ({
      ...previous,
      attachments:
        typeof value === "function" ? value(previous.attachments) : value,
    }));
  }

  const [status, setStatus] = useState<ServiceStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [statusOpen, setStatusOpen] = useState(false);
  const [spectrumFile, setSpectrumFile] = useState<File | null>(null);

  async function refreshStatus() {
    try {
      setStatus(await api.status());
      setStatusError(null);
    } catch (problem) {
      setStatus(null);
      setStatusError(errorMessage(problem));
    }
  }

  useEffect(() => {
    void refreshStatus();
    const onProviderUpdate = () => void refreshStatus();
    window.addEventListener("mindspec-provider-updated", onProviderUpdate);
    const interval = setInterval(() => void refreshStatus(), 25000);
    return () => {
      window.removeEventListener("mindspec-provider-updated", onProviderUpdate);
      clearInterval(interval);
    };
  }, []);

  const [uploading, setUploading] = useState(false);
  const [attachmentMenu, setAttachmentMenu] = useState(false);
  const [uploadModality, setUploadModality] = useState<Modality>("ir");
  const [uploadKind, setUploadKind] = useState<"spectrum" | "molecule">(
    "spectrum",
  );
  const [editor, setEditor] = useState<{ smiles: string } | null>(null);
  const [preview, setPreview] = useState<Attachment | null>(null);
  const insertionRange = useRef<{ start: number; end: number } | undefined>(
    undefined,
  );
  const fileInput = useRef<HTMLInputElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const nearBottom = useRef(true);
  const lastMessageId = useRef<string | undefined>(undefined);
  const attachmentPopover = useRef<HTMLDivElement>(null);

  const selectedConversation = chat.history.find(
    (item) => item.id === chat.conversationId,
  );
  const hasMessages = chat.state.messages.length > 0;
  const canSend =
    (!!draft.trim() || attachments.length > 0) &&
    !chat.busy &&
    !chat.loading &&
    !uploading;

  useEffect(() => {
    const latestId = chat.state.messages.at(-1)?.id;
    if (latestId !== lastMessageId.current || nearBottom.current)
      bottom.current?.scrollIntoView({ behavior: "instant", block: "end" });
    lastMessageId.current = latestId;
  }, [
    chat.state.messages,
    chat.state.tools,
    chat.state.stage,
    chat.state.reasoning,
  ]);

  useEffect(() => {
    if (!attachmentMenu) return;
    function close(event: PointerEvent) {
      if (!attachmentPopover.current?.contains(event.target as Node))
        setAttachmentMenu(false);
    }
    function escape(event: KeyboardEvent) {
      if (event.key === "Escape") setAttachmentMenu(false);
    }
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", escape);
    };
  }, [attachmentMenu]);

  useEffect(() => {
    if (!sidebarOpen) return;
    function close(event: KeyboardEvent) {
      if (event.key === "Escape") setSidebarOpen(false);
    }
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [sidebarOpen]);

  // Support optional ?prompt=... or ?smiles=... URL parameters when jumped from MindSpec homepage
  useEffect(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      const prefillPrompt = params.get("prompt");
      const prefillSmiles = params.get("smiles");
      if (prefillPrompt) {
        setDraft(prefillPrompt);
      } else if (prefillSmiles) {
        setDraft(`请预测分子 SMILES: ${prefillSmiles} 的 ¹H 与 ¹³C NMR 化学位移。`);
      }
    } catch {
      /* ignore URL parsing issues */
    }
  }, []);

  function newChat() {
    ++composerVersion.current;
    chat.newConversation();
    setComposer({ text: "", attachments: [] });
    setSpectrumFile(null);
    setUploading(false);
    setSidebarOpen(false);
    setAttachmentMenu(false);
    textarea.current?.focus();
  }

  function openEditor(smiles = "") {
    const input = textarea.current;
    insertionRange.current = input
      ? { start: input.selectionStart, end: input.selectionEnd }
      : undefined;
    setPreview(null);
    setAttachmentMenu(false);
    setSidebarOpen(false);
    setEditor({ smiles });
  }

  function addSmiles(smiles: string) {
    const insertion = insertSmiles(draft, smiles, insertionRange.current);
    setDraft(insertion.text);
    requestAnimationFrame(() => {
      textarea.current?.focus();
      textarea.current?.setSelectionRange(insertion.caret, insertion.caret);
    });
  }

  function addAttachment(attachment: Attachment) {
    if (attachments.length >= 20) {
      chat.setError("一次最多添加 20 个附件");
      return;
    }
    setAttachments((previous) => [...previous, attachment]);
    requestAnimationFrame(() => textarea.current?.focus());
  }

  async function send() {
    if (!canSend) return;
    const version = composerVersion.current;
    const submitted = composer;
    const input = createMessageInput(draft, attachments);
    if (!input) return;
    setComposer((current) => settleSubmittedDraft(current, submitted));
    setAttachmentMenu(false);
    nearBottom.current = true;
    const accepted = await chat.send(input);
    if (version === composerVersion.current) {
      if (accepted === false) {
        setComposer((current) => current.text || current.attachments.length ? current : submitted);
      }
      void refreshStatus();
    }
  }

  function selectUpload(
    kind: "spectrum" | "molecule",
    modality: Modality = "ir",
  ) {
    setUploadKind(kind);
    setUploadModality(modality);
    setAttachmentMenu(false);
    requestAnimationFrame(() => fileInput.current?.click());
  }

  async function handleFileUpload(file: File, metadata?: SpectrumMetadata) {
    if (file.size > 10 * 1024 * 1024) {
      chat.setError("文件超过 10 MiB 上限");
      return;
    }
    if (attachments.length >= 20) {
      chat.setError("一次最多添加 20 个附件");
      return;
    }
    const version = composerVersion.current;
    setUploading(true);
    chat.setError(null);
    try {
      const content = await file.text();
      if (version !== composerVersion.current) return;
      if (uploadKind === "molecule") {
        const molecule = parseXyzMolecule(content, file.name);
        addAttachment(api.createMoleculeAttachment(molecule));
      } else {
        const spectrum = parseSpectrumFile(
          content,
          file.name,
          uploadModality,
          metadata,
        );
        addAttachment(
          api.createSpectrumAttachment(spectrum, uploadModality, file.size),
        );
      }
    } catch (problem) {
      if (version === composerVersion.current) {
        chat.setError(errorMessage(problem));
      }
    } finally {
      if (version === composerVersion.current) setUploading(false);
    }
  }

  return (
    <div
      className={`app-shell molspec-shell ${collapsed ? "sidebar-collapsed" : ""}`}
    >
      {sidebarOpen && (
        <button
          className="sidebar-backdrop"
          aria-label="收起导航"
          onClick={() => setSidebarOpen(false)}
        />
      )}
      <aside
        className={`sidebar ${sidebarOpen ? "mobile-open" : ""}`}
        aria-label="主导航"
      >
        <div className="sidebar-brand">
          <button
            className="brand"
            onClick={newChat}
            aria-label="书生·析微 · MindSpec 首页"
          >
            <MolspecMark size={45} />
            <span>
              MindSpec<small>书生·析微 · 分子波谱</small>
            </span>
          </button>
          <button
            className="icon-button sidebar-toggle"
            aria-label={collapsed ? "展开侧栏" : "收起侧栏"}
            onClick={() => {
              setCollapsed(!collapsed);
              setSidebarOpen(false);
            }}
          >
            <SidebarSimpleIcon size={19} />
          </button>
        </div>
        <button className="new-chat" onClick={newChat} title="新建对话">
          <PlusIcon size={20} />
          <span>新建对话</span>
        </button>
        <div className="history-heading">
          <span>最近对话</span>
          <button
            className="icon-button"
            aria-label="刷新对话列表"
            onClick={() => void chat.refreshHistory()}
          >
            <ArrowClockwiseIcon size={15} />
          </button>
        </div>
        <div className="conversation-history">
          {chat.history.length ? (
            chat.history.map((item) => (
              <div
                key={item.id}
                className={`history-row ${chat.conversationId === item.id ? "selected" : ""}`}
              >
                <button
                  className="history-link"
                  title={item.title}
                  onClick={() => {
                    ++composerVersion.current;
                    chat.openConversation(item.id);
                    setSidebarOpen(false);
                    setComposer({ text: "", attachments: [] });
                    setSpectrumFile(null);
                    setUploading(false);
                    setAttachmentMenu(false);
                  }}
                >
                  <ChatCircleIcon size={15} />
                  <span>{item.title}</span>
                </button>
                <button
                  className="history-delete icon-button"
                  title="删除对话"
                  aria-label={`删除对话 ${item.title}`}
                  disabled={chat.conversationId === item.id && chat.busy}
                  onClick={() => chat.deleteConversation(item.id)}
                >
                  <TrashIcon size={14} />
                </button>
              </div>
            ))
          ) : (
            <div className="history-empty">
              <ChatCircleIcon size={21} weight="light" />
              <p>一点好奇，一个新发现</p>
              <span>对话会自动保存在本地浏览器</span>
            </div>
          )}
        </div>
        <SidebarAccount
          status={status}
          onOpenSettings={() => setStatusOpen(true)}
        />
      </aside>
      <main className="main-canvas">
        <header className="main-topbar">
          <div className="topbar-left">
            <button
              className="icon-button mobile-menu"
              aria-label="打开导航菜单"
              aria-expanded={sidebarOpen}
              onClick={() => setSidebarOpen(true)}
            >
              <ListIcon size={23} />
            </button>
            {collapsed && (
              <button
                className="icon-button desktop-expand"
                onClick={() => setCollapsed(false)}
                aria-label="展开导航"
              >
                <SidebarSimpleIcon size={20} />
              </button>
            )}
            <span className="workspace-breadcrumb">
              {hasMessages
                ? (selectedConversation?.title ?? "新的波谱探索")
                : "分子与波谱，聊聊就好"}
            </span>
          </div>
          <span className="topbar-wordmark">
            书生·析微 · MindSpec
            <span className={status?.connected ? "is-online" : ""}>●</span>
          </span>
        </header>
        <div
          className={`chat-area ${hasMessages ? "has-messages" : "is-empty"}`}
        >
          {!hasMessages && !chat.loading && (
            <section className="welcome">
              <div className="welcome-identity">
                <MolspecMark size={102} />
                <span>MindSpec</span>
                <small className="welcome-cn">书生·析微</small>
              </div>
              <h1>从一个分子，开始探索</h1>
              <p>画下结构、上传光谱，或直接聊聊你的 NMR / IR / Raman / MS 问题。</p>
            </section>
          )}
          {hasMessages && (
            <div
              className="messages-scroll"
              onScroll={(event) => {
                const element = event.currentTarget;
                nearBottom.current =
                  element.scrollHeight -
                    element.scrollTop -
                    element.clientHeight <
                  110;
              }}
            >
              <div
                className="messages"
                role="log"
                aria-label="对话记录"
                aria-live="polite"
                aria-relevant="additions"
              >
                {chat.state.messages.map((message) => (
                  <ChatMessage
                    key={message.id}
                    message={message}
                    tools={
                      message.id === chat.state.assistantId
                        ? chat.state.tools
                        : undefined
                    }
                    reasoning={
                      message.id === chat.state.assistantId
                        ? chat.state.reasoning
                        : undefined
                    }
                    running={
                      message.id === chat.state.assistantId &&
                      chat.busy &&
                      !chat.state.terminal
                    }
                    stage={chat.state.stage}
                    onResume={chat.busy ? undefined : () => chat.resumeRun(message.id)}
                    onAttachment={setPreview}
                    onOpenMolecule={openEditor}
                  />
                ))}
                <div ref={bottom} />
              </div>
            </div>
          )}
          <div className="composer-area">
            {chat.storageWarning && (
              <div className="chat-error" role="alert">
                浏览器未能保存对话，刷新前请下载重要结果。
              </div>
            )}
            {(chat.error || chat.state.error) && (
              <div className="chat-error" role="alert">
                <span>{chat.error || chat.state.error}</span>
                {chat.error && (
                  <button
                    className="icon-button"
                    aria-label="关闭错误提示"
                    onClick={() => chat.setError(null)}
                  >
                    <XIcon size={16} />
                  </button>
                )}
              </div>
            )}
            <form
              className={`composer ${chat.busy ? "composer-busy" : ""}`}
              onSubmit={(event) => {
                event.preventDefault();
                void send();
              }}
            >
              {(attachments.length > 0 || uploading) && (
                <div className="composer-attachments">
                  {attachments.map((attachment) => (
                    <AttachmentCard
                      key={attachment.id}
                      attachment={attachment}
                      onOpen={() => setPreview(attachment)}
                      onRemove={() =>
                        setAttachments((previous) =>
                          previous.filter((item) => item.id !== attachment.id),
                        )
                      }
                    />
                  ))}
                  {uploading && (
                    <span className="attachment-chip">
                      <SpinnerGapIcon className="spin" size={14} />
                      正在解析文件…
                    </span>
                  )}
                </div>
              )}
              <textarea
                ref={textarea}
                aria-label="输入波谱研究问题"
                placeholder="想了解哪个分子？输入 SMILES、中文分子名、实验峰表，或点下方「画分子」…"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (
                    event.key === "Enter" &&
                    !event.shiftKey &&
                    !event.nativeEvent.isComposing
                  ) {
                    event.preventDefault();
                    void send();
                  }
                }}
                disabled={chat.loading}
                rows={3}
              />
              <div className="composer-controls">
                <div className="composer-left">
                  <div
                    className="attachment-popover-anchor"
                    ref={attachmentPopover}
                  >
                    <button
                      type="button"
                      className={`icon-button attach-button ${attachmentMenu ? "selected" : ""}`}
                      aria-label="添加光谱或分子附件"
                      aria-expanded={attachmentMenu}
                      onClick={() => setAttachmentMenu(!attachmentMenu)}
                      disabled={uploading || chat.busy || attachments.length >= 20}
                    >
                      <PaperclipIcon size={21} />
                    </button>
                    {attachmentMenu && (
                      <div className="attachment-menu">
                        <span>添加到这次对话</span>
                        <button
                          type="button"
                          onClick={() => selectUpload("spectrum", "nmr_1h")}
                        >
                          <WaveformIcon size={17} />
                          ¹H NMR 峰表<small>CSV / TXT</small>
                        </button>
                        <button
                          type="button"
                          onClick={() => selectUpload("spectrum", "nmr_13c")}
                        >
                          <WaveformIcon size={17} />
                          ¹³C NMR 峰表<small>CSV / TXT</small>
                        </button>
                        <button
                          type="button"
                          onClick={() => selectUpload("spectrum", "hsqc")}
                        >
                          <WaveformIcon size={17} />
                          2D HSQC 峰表<small>C, H CSV</small>
                        </button>
                        <button
                          type="button"
                          onClick={() => selectUpload("spectrum", "ir")}
                        >
                          <WaveformIcon size={17} />
                          IR 红外光谱<small>CSV / TXT</small>
                        </button>
                        <button
                          type="button"
                          onClick={() => selectUpload("spectrum", "raman")}
                        >
                          <WaveformIcon size={17} />
                          Raman 拉曼光谱<small>CSV / TXT</small>
                        </button>
                        <button
                          type="button"
                          onClick={() => selectUpload("molecule")}
                        >
                          <CubeIcon size={17} />
                          分子三维坐标<small>XYZ</small>
                        </button>
                      </div>
                    )}
                  </div>
                  <button
                    type="button"
                    className="draw-molecule-button"
                    onClick={() => openEditor()}
                    disabled={
                      chat.busy ||
                      chat.loading ||
                      uploading ||
                      attachments.length >= 20
                    }
                  >
                    <AtomIcon size={18} />
                    <span>画分子</span>
                  </button>
                </div>
                <div className="composer-right">
                  <ModelPicker status={status} disabled={chat.busy} onSettings={() => setStatusOpen(true)} />
                  {chat.busy ? (
                    <button
                      key="stop"
                      type="button"
                      className="send-button stop-button"
                      aria-label="停止对话分析"
                      title="停止当前输出"
                      disabled={chat.cancelling}
                      onClick={(event) => {
                        // Aborting may synchronously restore the draft and the submit button.
                        event.preventDefault();
                        void chat.cancelRun();
                      }}
                    >
                      {chat.cancelling ? (
                        <SpinnerGapIcon size={18} className="spin" />
                      ) : (
                        <StopIcon size={17} weight="fill" />
                      )}
                    </button>
                  ) : (
                    <button
                      key="send"
                      type="submit"
                      className="send-button"
                      aria-label="发送消息"
                      title="发送消息"
                      disabled={!canSend}
                    >
                      <ArrowUpIcon size={21} />
                    </button>
                  )}
                </div>
              </div>
            </form>
            <input
              ref={fileInput}
              type="file"
              hidden
              accept={
                uploadKind === "molecule" ? ".xyz" : ".csv,.txt,.tsv,.dat"
              }
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) {
                  if (uploadKind === "spectrum") setSpectrumFile(file);
                  else void handleFileUpload(file);
                }
                event.target.value = "";
              }}
            />
            <div className="composer-presets" aria-label="常用提问">
              {promptPresets.map((preset) => (
                <button
                  type="button"
                  key={preset.label}
                  onClick={() => {
                    setDraft(appendPromptPreset(draft, preset.text));
                    requestAnimationFrame(() => textarea.current?.focus());
                  }}
                >
                  {preset.label}
                </button>
              ))}
            </div>
            <p className="composer-note">
              {chat.connection === "reconnecting" ? (
                <>
                  <SpinnerGapIcon size={12} className="spin" />
                  正在恢复连接，分析会继续进行
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="readiness-button"
                    onClick={() => setStatusOpen(true)}
                  >
                    {agentReadiness(status?.agent)}
                    {status?.tools?.length
                      ? ` · ${status.tools.length} 项 MCP 能力`
                      : " · 查看服务与 API"}
                  </button>
                  <span className="keyboard-hint">
                    Enter 发送 · Shift + Enter 换行
                  </span>
                </>
              )}
            </p>
          </div>
        </div>
        <footer className="canvas-footer">
          <span>书生·析微 · MindSpec</span>
          <span className="footer-dot">·</span>保持好奇，认真求证
        </footer>
      </main>
      {statusOpen && (
        <StatusDialog
          status={status}
          error={statusError}
          onClose={() => setStatusOpen(false)}
          onRefresh={() => void refreshStatus()}
        />
      )}
      {spectrumFile && (
        <SpectrumUpload
          file={spectrumFile}
          modality={uploadModality}
          onClose={() => setSpectrumFile(null)}
          onSubmit={(metadata) => {
            const target = spectrumFile;
            setSpectrumFile(null);
            void handleFileUpload(target, metadata);
          }}
        />
      )}
      {editor && (
        <MoleculeComposer
          initialSmiles={editor.smiles}
          onInsert={addSmiles}
          onAttach={addAttachment}
          onClose={() => setEditor(null)}
        />
      )}
      {preview && (
        <AttachmentPreview
          key={preview.id}
          attachment={preview}
          onClose={() => setPreview(null)}
          onEdit={openEditor}
        />
      )}
    </div>
  );
}
