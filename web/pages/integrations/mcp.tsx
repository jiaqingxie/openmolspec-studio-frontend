import Head from "next/head";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeftIcon, PlugsConnectedIcon } from "@phosphor-icons/react";
import { MolspecMark } from "@/components/brand";
import { CopyButton } from "@/components/copy-button";
import { api } from "@/lib/api";
import { assetUrl, portalHomeUrl } from "@/lib/base-path";
import { groupMindSpecTools } from "@/lib/science";
import type { ServiceStatus } from "@/lib/types";

const mcpClients = [
  {
    id: "claude",
    name: "Claude Code",
    docs: "https://code.claude.com/docs/en/mcp",
    steps: [
      "在本地安装 MindSpec（openmolspec）Python 环境，确认 python -m openmolspec.mcp 可正常运行。",
      "将下方配置合并到项目根目录 .mcp.json 的 mcpServers 字段中。",
      "重启 Claude Code，运行 /mcp 确认 mindspec 工具列表（spectra_tasks / spectra_predict / spectra_verify_closed_loop）可见。",
    ],
    config: [
      {
        name: ".mcp.json",
        value: JSON.stringify(
          {
            mcpServers: {
              mindspec: {
                command: "python",
                args: ["-m", "openmolspec.mcp"],
              },
            },
          },
          null,
          2,
        ),
      },
    ],
  },
  {
    id: "codex",
    name: "Codex CLI",
    docs: "https://developers.openai.com/codex/mcp",
    steps: [
      "在本地配置好 MindSpec Python 环境。",
      "将下方 TOML 段加入 ~/.codex/config.toml。",
      "重启 Codex，运行 /mcp 或 codex mcp list 核对 MindSpec MCP 已就绪。",
    ],
    config: [
      {
        name: "config.toml",
        value: `[mcp_servers.mindspec]\ncommand = "python"\nargs = ["-m", "openmolspec.mcp"]`,
      },
    ],
  },
  {
    id: "python",
    name: "Python MCP SDK",
    docs: "https://modelcontextprotocol.io",
    steps: [
      "安装官方 mcp Python SDK：pip install mcp。",
      "直接以 stdio 方式拉起 openmolspec.mcp，即可调用全部 MindSpec 波谱工具。",
    ],
    config: [
      {
        name: "connect_mindspec_mcp.py",
        value: `import asyncio, sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    params = StdioServerParameters(command=sys.executable, args=["-m", "openmolspec.mcp"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print(await session.list_tools())
            res = await session.call_tool("spectra_predict", {
                "task": "nmr.forward.13C",
                "inputs": {"smiles": "CCO"},
            })
            print(res)

asyncio.run(main())`,
      },
    ],
  },
] as const;

export default function McpGuide() {
  const [status, setStatus] = useState<ServiceStatus | null>(null);
  const [selected, setSelected] =
    useState<(typeof mcpClients)[number]["id"]>("claude");

  const client =
    mcpClients.find((item) => item.id === selected) ?? mcpClients[0];
  const groups = groupMindSpecTools(status?.tools || []);

  useEffect(() => {
    void api
      .status()
      .then((res) => setStatus(res))
      .catch(() => setStatus(null));
  }, []);

  return (
    <>
      <Head>
        <title>连接外部 Agent · 书生·析微 · MindSpec</title>
        <meta
          name="description"
          content="在 Claude Code、Codex 与 Python Agent 中接入书生·析微（MindSpec）MCP 分子波谱工具。"
        />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <link
          rel="icon"
          href={assetUrl("/molspec-mark.svg")}
          type="image/svg+xml"
        />
      </Head>
      <main className="mcp-guide">
        <nav aria-label="页面导航">
          <Link href="/">
            <ArrowLeftIcon size={17} />
            返回对话空间
          </Link>
          <span>
            <MolspecMark size={26} />
            MindSpec · 书生·析微
          </span>
        </nav>
        <header>
          <span className="mcp-eyebrow">
            <PlugsConnectedIcon size={18} /> MCP 接入指南
          </span>
          <h1>将 MindSpec 接入外部 Agent</h1>
          <p>
            让你常用的 AI Agent 通过标准 Model Context Protocol (MCP)
            直接调用书生·析微（MindSpec）的 ¹H/¹³C/杂核 NMR、2D HSQC、IR/Raman、MS/MS
            与 RSI 物理闭环验证工具。
          </p>
          <a className="button button-primary" href={portalHomeUrl()}>
            查看 MindSpec 官网与文档 ↗
          </a>
        </header>

        <section aria-labelledby="mcp-client-title">
          <h2 id="mcp-client-title">按客户端配置</h2>
          <div className="mcp-clients" aria-label="客户端">
            {mcpClients.map((item) => (
              <button
                key={item.id}
                type="button"
                className="button"
                aria-pressed={selected === item.id}
                onClick={() => setSelected(item.id)}
              >
                {item.name}
              </button>
            ))}
          </div>
          <article key={client.id}>
            <h3>{client.name}</h3>
            <p>
              <a href={client.docs} target="_blank" rel="noreferrer">
                官方文档 ↗
              </a>
            </p>
            <ol>
              {client.steps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
            {client.config.map(({ name, value }) => (
              <div className="mcp-config" key={name}>
                <div>
                  <strong>{name}</strong>
                  <CopyButton value={value} label="复制配置" />
                </div>
                <pre>
                  <code>{value}</code>
                </pre>
              </div>
            ))}
          </article>
        </section>

        <section aria-labelledby="mcp-tools-title">
          <h2 id="mcp-tools-title">
            当前在线 MindSpec MCP 工具
            {status?.tools?.length ? `（${status.tools.length} 项）` : ""}
          </h2>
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
              在线服务连接后将实时列出全部可用工具；本地通过{" "}
              <code>python -m openmolspec.mcp</code>{" "}
              启动后可调用完整的波谱预测、指认、检索、生成与闭环验证工具集。
            </p>
          )}
        </section>
      </main>
    </>
  );
}
