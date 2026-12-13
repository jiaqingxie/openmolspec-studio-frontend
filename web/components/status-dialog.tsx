"use client";
import { useState, useEffect, useRef } from "react";
import {
  ArrowClockwiseIcon,
  CheckCircleIcon,
  CircleIcon,
  KeyIcon,
  PlugIcon,
} from "@phosphor-icons/react";
import {
  selectModel,
  TOKENPLAN_BASE,
  TOKENPLAN_MODEL,
  loadProviderSettings,
  saveProviderSettings,
} from "@/lib/api";
import { agentReadiness } from "@/lib/composer";
import { groupMindSpecTools } from "@/lib/science";
import type { ServiceStatus } from "@/lib/types";
import { Dialog } from "./dialog";

export function StatusDialog({
  status,
  error,
  onClose,
  onRefresh,
}: {
  status: ServiceStatus | null;
  error: string | null;
  onClose: () => void;
  onRefresh: () => void;
}) {
  const initial = loadProviderSettings();
  const [baseUrl, setBaseUrl] = useState(
    initial.base_url || status?.default_base_url || TOKENPLAN_BASE,
  );
  const [model, setModel] = useState(
    initial.model || status?.default_model || TOKENPLAN_MODEL,
  );
  const [apiKey, setApiKey] = useState(initial.api_key || "");
  const [apiBaseOverride, setApiBaseOverride] = useState(
    initial.api_base_override || "",
  );
  const [savedNote, setSavedNote] = useState("");

  const groups = groupMindSpecTools(status?.tools || []);

  function saveSettings(event: React.FormEvent) {
    event.preventDefault();
    saveProviderSettings({
      base_url: baseUrl.trim() || TOKENPLAN_BASE,
      model: model.trim() || TOKENPLAN_MODEL,
      api_key: apiKey.trim(),
      api_base_override: apiBaseOverride.trim(),
    });
    setSavedNote("已保存到当前浏览器会话 ✓");
    onRefresh();
    setTimeout(() => setSavedNote(""), 2200);
  }

  function clearByok() {
    setBaseUrl(status?.default_base_url || TOKENPLAN_BASE);
    setModel(status?.default_model || TOKENPLAN_MODEL);
    setApiKey("");
    setApiBaseOverride("");
    saveProviderSettings({
      base_url: status?.default_base_url || TOKENPLAN_BASE,
      model: status?.default_model || TOKENPLAN_MODEL,
      api_key: "",
      api_base_override: "",
    });
    selectModel(status?.default_model || TOKENPLAN_MODEL);
    setSavedNote("已恢复默认服务配置 ✓");
    onRefresh();
    setTimeout(() => setSavedNote(""), 2200);
  }

  return (
    <Dialog
      title="服务能力与 API 设置"
      subtitle="书生·析微 · MindSpec 在线推理引擎与 MCP 工具状态"
      onClose={onClose}
    >
      <div className="status-content">
        <section className="service-section">
          <h3>
            <PlugIcon size={18} /> 对话智能体状态
          </h3>
          <div
            className={`service-state ${status?.connected ? "available" : ""}`}
          >
            {status?.connected ? (
              <CheckCircleIcon size={18} />
            ) : (
              <CircleIcon size={18} />
            )}
            <strong>
              {status?.connected
                ? `${agentReadiness(status.agent)}${status.agent.model ? ` · ${status.agent.model}` : ""}`
                : "正在连接在线推理服务…"}
            </strong>
          </div>
          {error && <p className="error-text">{error}</p>}
          {status?.api_base && (
            <p className="ms-status-sub">
              当前接入地址：<code>{status.api_base}</code> ·{" "}
              {status.transport || "MCP stdio + Warm Worker Pool"}
            </p>
          )}
        </section>

        <section className="service-section">
          <h3>
            <KeyIcon size={18} /> 可选自定义模型 API（BYOK）
          </h3>
          <p className="ms-status-sub">
            {status?.provider || "服务端模型"} · {status?.tools.length ?? "…"} 项工具。
            自定义密钥保存在当前标签页，随请求发送至所选 MindSpec 后端。请只使用可信的后端地址。
          </p>
          <form className="ms-byok-form" onSubmit={saveSettings}>
            <label>
              <span>API Base URL</span>
              <input
                type="url"
                value={baseUrl}
                placeholder={TOKENPLAN_BASE}
                onChange={(e) => setBaseUrl(e.target.value)}
              />
            </label>
            <label>
              <span>Model ID</span>
              <input
                type="text"
                value={model}
                placeholder={TOKENPLAN_MODEL}
                onChange={(e) => setModel(e.target.value)}
              />
            </label>
            <label>
              <span>API Key（留空则使用服务端默认额度）</span>
              <input
                type="password"
                autoComplete="off"
                value={apiKey}
                placeholder="sk-..."
                onChange={(e) => setApiKey(e.target.value)}
              />
            </label>
            <details className="ms-advanced-endpoint">
              <summary>高级：自定义 MindSpec 后端地址（本地部署调试用）</summary>
              <label>
                <span>MindSpec API Root（留空自动读取 service-config.json）</span>
                <input
                  type="url"
                  value={apiBaseOverride}
                  placeholder="例如 http://127.0.0.1:8721"
                  onChange={(e) => setApiBaseOverride(e.target.value)}
                />
              </label>
            </details>
            <div className="ms-byok-actions">
              <button type="submit" className="button button-primary">
                保存设置
              </button>
              <button type="button" className="button" onClick={clearByok}>
                恢复默认
              </button>
              {savedNote && <span className="ms-saved-note">{savedNote}</span>}
            </div>
          </form>
        </section>

        <section className="service-section">
          <h3>
            已接入 MindSpec MCP 工具{" "}
            <span className="small-label">
              {status?.tools?.length
                ? `${status.tools.length} 项在线`
                : "等待连接"}
            </span>
          </h3>
          {groups.length > 0 ? (
            <div className="ms-tool-groups">
              {groups.map((grp) => (
                <div key={grp.group} className="ms-tool-group">
                  <h4>{grp.group}</h4>
                  <div className="ms-tool-pills">
                    {grp.items.map((item) => (
                      <span
                        key={item.id}
                        className="ms-tool-pill"
                        title={item.id}
                      >
                        {item.label}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p>
              在线服务就绪后将显示完整的 1D/2D NMR、IR/Raman、MS/MS 与 RSI
              闭环验证工具列表。分子绘图与本地光谱预览始终可用。
            </p>
          )}
        </section>

        <div className="status-footer">
          <span>书生·析微 · MindSpec {status?.version ?? "1.1"}</span>
          <button type="button" className="text-button" onClick={onRefresh}>
            <ArrowClockwiseIcon size={16} />
            刷新状态
          </button>
        </div>
      </div>
    </Dialog>
  );
}

export function ModelPicker({ status, disabled, onSettings }: {
  status: ServiceStatus | null;
  disabled: boolean;
  onSettings: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const container = useRef<HTMLDivElement>(null);
  const custom = Boolean(loadProviderSettings().api_key.trim());
  const current = status?.agent.model;
  useEffect(() => {
    if (!open) return;
    function dismiss(event: PointerEvent) {
      if (!container.current?.contains(event.target as Node)) setOpen(false);
    }
    function close(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  function choose(id: string) {
    try {
      if (custom) {
        saveProviderSettings({ ...loadProviderSettings(), api_key: "",
          base_url: status?.default_base_url || TOKENPLAN_BASE, model: id });
      }
      selectModel(id);
      setOpen(false);
      setError("");
    } catch {
      setError("无法保存模型选择，请检查浏览器存储权限。");
    }
  }

  return (
    <div className="model-picker-anchor" ref={container}>
      <button type="button" className={`ms-model-trigger${open ? " selected" : ""}`}
        disabled={disabled} aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className={`ms-model-dot${status?.connected && status.agent.verified ? " is-online" : ""}`} />
        <span className="ms-model-name">{custom ? "自定义 · " : ""}{current || "选择模型"}</span>
        <span aria-hidden="true">⌄</span>
      </button>
      {open && !disabled && (
        <div className="ms-model-menu">
          <div className="ms-model-menu-head">
            <span>{status?.provider || "选择模型"}</span>
            <small>{status?.tools.length ?? "…"} 项工具</small>
          </div>
          {custom && <p className="ms-model-desc">选择服务端模型将清除本页的自定义密钥。</p>}
          {error && <p role="alert">{error}</p>}
          <div className="ms-model-menu-list">
            {status?.server_llm_configured && status.model_options?.map((option) => {
              const active = !custom && option.id === current;
              return (
                <button key={option.id} type="button" aria-pressed={active}
                  className={`ms-model-option${active ? " is-selected" : ""}`} onClick={() => choose(option.id)}>
                  <span className="ms-model-option-top">
                    <strong>{option.label}</strong>
                    {option.tag && <span className="ms-model-tag">{option.tag}</span>}
                    {active && <span className="ms-model-check">✓</span>}
                  </span>
                  {option.description && <span className="ms-model-desc">{option.description}</span>}
                </button>
              );
            })}
          </div>
          <button type="button" className="ms-model-footer-btn" onClick={() => { setOpen(false); onSettings(); }}>
            服务与 API 设置
          </button>
        </div>
      )}
    </div>
  );
}
