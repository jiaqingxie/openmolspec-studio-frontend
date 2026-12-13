import type {
  Attachment,
  MessageInput,
  Modality,
  SpectrumMetadata,
} from "./types.ts";

export interface SpectrumReference {
  id: string;
  name: string;
  modality: Modality;
}

export interface PendingUpload {
  id: string;
  file: File;
  modality: Modality;
  metadata?: SpectrumMetadata;
}

export interface ComposerDraft {
  text: string;
  attachments: Attachment[];
  spectra?: SpectrumReference[];
  pendingUploads?: PendingUpload[];
}

/** A send may complete after the user has already started their next question. */
export function settleSubmittedDraft(
  current: ComposerDraft,
  submitted: ComposerDraft,
): ComposerDraft {
  const sentIds = new Set(
    submitted.attachments.map((attachment) => attachment.id),
  );
  return {
    ...current,
    ...(current.spectra && {
      spectra: current.spectra.filter(
        (item) => !submitted.spectra?.some((sent) => sent.id === item.id),
      ),
    }),
    text: current.text === submitted.text ? "" : current.text,
    attachments: current.attachments.filter(
      (attachment) => !sentIds.has(attachment.id),
    ),
  };
}

/** Keep the user's question intact when a modal editor inserts a structure. */
export function insertSmiles(
  draft: string,
  smiles: string,
  range = { start: draft.length, end: draft.length },
): { text: string; caret: number } {
  const before = draft.slice(0, range.start);
  const after = draft.slice(range.end);
  const insertion = `${before && !before.endsWith("\n") ? "\n" : ""}SMILES: ${smiles.trim()}`;
  return {
    text:
      before +
      insertion +
      (after && !after.startsWith("\n") ? "\n" : "") +
      after,
    caret: before.length + insertion.length,
  };
}

export function createMessageInput(
  draft: string,
  attachments: Attachment[],
  spectra: SpectrumReference[] = [],
): MessageInput | null {
  if (!draft.trim() && !attachments.length && !spectra.length) return null;
  return {
    content: draft.trim() || "请查看这些附件，帮我分析其中的分子或波谱信息。",
    mode: "deep",
    ...(spectra.length && {
      context: Object.fromEntries(
        spectra.map(({ modality, id }) => [`${modality}_id`, id]),
      ),
    }),
    attachment_ids: attachments.map((attachment) => attachment.id),
    attachments,
  };
}

export const promptPresets = [
  {
    label: "预测 ¹H 氢谱与积分",
    text: "请预测阿司匹林 (CC(=O)Oc1ccccc1C(=O)O) 在 CDCl3 中的 ¹H NMR 化学位移、质子积分和裂分。",
  },
  {
    label: "预测 2D HSQC 交叉峰",
    text: "请预测丁腈 (CCCC#N) 在 CDCl3 中的 ¹H–¹³C 2D HSQC 交叉峰与碳原子编号。",
  },
  {
    label: "实测峰位原子指认",
    text: '请指认槲皮素在 CD3OD 中的 14 个实测 ¹³C 峰位：{"smiles":"O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12","nucleus":"13C","solvent":"CD3OD","peaks_ppm":[94.5,98.2,103,115,115.6,121.9,124.5,135.7,145,147.8,156.1,160.7,163.9,176.8]}',
  },
  {
    label: "青蒿素 · MS/MS",
    text: "请用 MechFragMS 预测青蒿素的 MS/MS，Orbitrap，[M+H]+，30 eV。{\"smiles\":\"C[C@@H]1CC[C@H]2[C@H](C(=O)O[C@H]3[C@@]24[C@H]1CC[C@](O3)(OO4)C)C\"}",
  },
  {
    label: "预测 IR / Raman",
    text: "请预测乙醇 (CCO) 的理论红外 (IR) 与拉曼 (Raman) 光谱。",
  },
] as const;

export function appendPromptPreset(draft: string, preset: string) {
  return draft.trim() ? `${draft.trimEnd()}\n\n${preset}` : preset;
}

export function agentReadiness(agent?: {
  configured: boolean;
  verified?: boolean;
}) {
  if (!agent) return "正在连接 MindSpec 服务…";
  if (!agent.configured) return "直连工具模式在线（可配置自定义 API）";
  return agent.verified ? "智能体与 MCP 在线" : "智能体在线";
}
