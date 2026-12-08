"use client";
import Link from "next/link";
import {
  HouseIcon,
  PlugsConnectedIcon,
  SlidersHorizontalIcon,
} from "@phosphor-icons/react";
import { loadProviderSettings } from "@/lib/api";
import { portalHomeUrl } from "@/lib/base-path";
import type { ServiceStatus } from "@/lib/types";
import { MolspecMark } from "./brand";

export function SidebarAccount({
  status,
  onOpenSettings,
}: {
  status: ServiceStatus | null;
  onOpenSettings: () => void;
}) {
  const byok = loadProviderSettings();
  const hasByok = Boolean(byok.api_key?.trim());
  const toolCount = status?.tools?.length ?? 0;

  const statusHeadline = status?.connected
    ? hasByok
      ? `BYOK · ${byok.model || "已配置"}`
      : status.server_llm_configured
        ? `${status.agent.model || "DeepSeek"} 在线`
        : "直连谱学工具在线"
    : "连接 MindSpec 服务…";

  const statusDetail = status?.connected
    ? `${toolCount || 28} 项 MCP 能力 · API 设置`
    : "点击查看状态或配置 API";

  return (
    <div className="sidebar-bottom account-nav">
      <a className="integration-link" href={portalHomeUrl()}>
        <HouseIcon size={17} />
        返回 MindSpec 官网
      </a>
      <Link className="integration-link" href="/integrations/mcp">
        <PlugsConnectedIcon size={17} />
        连接外部 Agent
      </Link>
      <button
        type="button"
        className="workspace-label account-trigger"
        onClick={onOpenSettings}
      >
        <span className="workspace-avatar">
          <MolspecMark size={28} />
        </span>
        <span className="account-trigger-copy">
          <strong>
            <span
              className={`ms-status-dot ${status?.connected ? "is-online" : ""}`}
            />
            {statusHeadline}
          </strong>
          <span>{statusDetail}</span>
        </span>
        <SlidersHorizontalIcon size={15} aria-hidden />
      </button>
    </div>
  );
}
