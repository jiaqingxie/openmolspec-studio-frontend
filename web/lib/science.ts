import type { Modality, Operation, Spectrum } from "./types.ts";

export const operationLabels: Record<Operation, string> = {
  predict_spectra: "结构 → 光谱",
  retrieve: "光谱 → 分子检索",
  predict_gap: "HOMO–LUMO 能隙",
  generate: "光谱 → 分子生成",
};

export const modalityLabels: Record<Modality, string> = {
  ir: "红外 IR",
  raman: "拉曼 Raman",
  nmr_1h: "¹H NMR 氢谱",
  nmr_13c: "¹³C NMR 碳谱",
  hsqc: "2D HSQC",
};

export const jobStatusLabels = {
  queued: "排队中",
  running: "计算中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

export const toolLabels: Record<string, string> = {
  // MindSpec live MCP tools
  "nmr.forward.1H": "预测 ¹H 氢谱与质子积分",
  "nmr.forward.13C": "预测 ¹³C 碳谱化学位移",
  "nmr.forward.19F": "预测 ¹⁹F 氟谱化学位移",
  "nmr.forward.31P": "预测 ³¹P 磷谱化学位移",
  "nmr.forward.11B": "预测 ¹¹B 硼谱化学位移",
  "nmr.forward.29Si": "预测 ²⁹Si 硅谱化学位移",
  "nmr.hsqc.transpeaknet": "预测 / 指认 2D HSQC 交叉峰",
  "nmr.assignment": "NMR 峰位原子指认",
  "nmr.solvent_transfer": "跨溶剂化学位移迁移",
  "nmr.retrieval.h.s2m": "¹H 氢谱 → 候选结构检索",
  "nmr.retrieval.c.s2m": "¹³C 碳谱 → 候选结构检索",
  "nmr.retrieval.hc.s2m": "¹H + ¹³C 联合结构检索",
  "nmr.generation.hc": "¹H + ¹³C 核磁结构解析生成",
  "vibrational.forward": "预测理论 IR 与 Raman 光谱",
  "vibrational.gap.ir": "由 IR 估算 HOMO–LUMO 能隙",
  "vibrational.gap.raman": "由 Raman 估算 HOMO–LUMO 能隙",
  "vibrational.gap.ir_raman": "由 IR + Raman 估算能隙",
  "vibrational.gap.ir_raman_hc": "由四模态光谱估算能隙",
  "vibrational.retrieval": "IR + Raman 结构检索",
  "vibrational.retrieval.ir": "IR 单谱结构检索",
  "vibrational.retrieval.raman": "Raman 单谱结构检索",
  "vibrational.retrieval.hc": "四模态联合结构检索",
  "vibrational.generation.hc": "四模态联合结构生成",
  "spectroscopy.reranking": "IR + Raman 候选重排",
  "spectroscopy.reranking.hc": "四模态候选结构重排",
  "ms.forward.mechfragms": "预测 MS/MS 质谱（MechFragMS）",
  "ms.retrieval.iceberg": "用 ICEBERG 对候选结构排序",
  "ms.retrieval.glacier": "用 GLACIER 对候选结构排序",
  "ms.generation.casmi": "从 MS/MS 生成候选结构（CASMI）",
  "ms.forward.glacier": "预测 MS/MS 质谱（GLACIER）",
  "ms.forward.iceberg": "预测 MS/MS 质谱（ICEBERG）",
  "nmr.forward.15N": "预测氮谱",
  "nmr.forward.195Pt": "预测铂谱",
  "nmr.forward.119Sn": "预测锡谱",
  "nmr.forward.77Se": "预测硒谱",
  "nmr.forward.17O": "预测氧谱",
  "nmr.forward.jcoupling": "计算质子耦合常数",
  "nmr.cosy.forward": "预测 COSY 交叉峰",
  "nmr.hmbc.forward": "预测 HMBC 相关峰",
  "nmr.hsqc.retrieval": "用 HSQC 交叉峰检索结构",
  "nmr.relaxation.noe_t1_forward": "预测 NOE 和 T1 弛豫时间",
  "nmr.inversion.t1": "反演 T1 弛豫分布",
  "nmr.inversion.t2": "反演 T2 弛豫分布",
  "nmr.inversion.diffusion": "反演扩散系数分布",
  "nmr.retrieval.h.m2s": "按分子结构检索氢谱参考谱",
  "nmr.retrieval.c.m2s": "按分子结构检索碳谱参考谱",
  "nmr.retrieval.hc.m2s": "按分子结构检索氢谱和碳谱参考谱",
  "nmr.generation.h": "从氢谱生成分子结构",
  "nmr.generation.c": "从碳谱生成分子结构",
  "ms.eims.forward": "预测电子轰击质谱",
  "ms.eims.retrieval": "用电子轰击质谱检索谱库",
  "ms.fingerprint.predict": "预测质谱指纹",
  "ms.annotation.magma": "用 MAGMa 注释碎片",
  "ms.retrieval.ultrams": "根据二级质谱搜索谱库",
  "ms.generation.denovo": "从二级质谱生成新分子结构",
  "ms.transfer.cross_instrument": "做二级质谱跨仪器迁移",
  "multispectral.formula": "用精确质量和核磁位移推断分子式",
  "multispectral.elucidate": "做多谱联合结构解析",
  "vibrational.generation": "从红外和拉曼生成结构",
  "vibrational.exp_ir.forward": "预测实验红外谱",
  "vibrational.exp_ir.retrieval": "根据实验红外峰检索候选分子",
  "vibrational.exp_raman.forward": "预测实验拉曼谱",
  "vibrational.ir.nist_calibrate": "用 NIST 校准理论红外谱",
  "vibrational.dipole": "计算偶极矩",
  "vibrational.polarizability": "计算极化率",
  "uvvis.forward": "预测紫外可见吸收光谱",
  "uvvis.retrieval": "用紫外可见吸收峰检索候选分子",
  "chromatography.hplc_rt": "预测液相色谱保留时间",
  "signal.denoise_peakpick": "给原始信号去噪并提取峰",
  // MCP wrapper tools
  spectra_tasks: "查询可用 MCP 谱学工具",
  spectra_validate: "校验分子与谱图输入",
  spectra_predict: "调用 MindSpec 谱学模型",
  // Compatibility aliases
  get_capabilities: "检查计算能力",
  inspect_molecule: "解析分子结构",
  predict_spectra: "预测理论光谱",
  retrieve_candidates: "检索候选分子",
  predict_gap: "计算 HOMO–LUMO 能隙",
  generate_candidates: "生成候选分子",
  get_calculation: "读取计算结果",
};

export function formatToolName(name: string): string {
  return Object.prototype.hasOwnProperty.call(toolLabels, name) ? toolLabels[name] : name;
}

export function isPublicTool(id: unknown): id is string {
  return typeof id === "string" && id.length > 0 &&
    (id === "ms.forward.mechfragms" || !id.toLowerCase().includes("mechfrag")) &&
    id !== "nmr.verify.closed_loop" && id !== "spectra_verify_closed_loop";
}

export function groupMindSpecTools(tools: string[]): {
  group: string;
  items: { id: string; label: string }[];
}[] {
  const safeTools = tools.filter(isPublicTool);
  const groups: Record<string, { id: string; label: string }[]> = {
    "核磁共振 (1D / 2D NMR)": [],
    "振动光谱 (IR / Raman)": [],
    "质谱 (MS / MS/MS)": [],
    "紫外可见光谱、色谱与信号处理": [],
    "多模态检索与分析": [],
  };
  for (const id of safeTools) {
    const entry = { id, label: formatToolName(id) };
    if (id.startsWith("spectroscopy.")) {
      groups["多模态检索与分析"].push(entry);
    } else if (id.startsWith("nmr.")) {
      groups["核磁共振 (1D / 2D NMR)"].push(entry);
    } else if (id.startsWith("vibrational.")) {
      groups["振动光谱 (IR / Raman)"].push(entry);
    } else if (id.startsWith("ms.")) {
      groups["质谱 (MS / MS/MS)"].push(entry);
    } else if (/^(uvvis|chromatography|signal)\./.test(id)) {
      groups["紫外可见光谱、色谱与信号处理"].push(entry);
    } else {
      groups["多模态检索与分析"].push(entry);
    }
  }
  return Object.entries(groups)
    .filter(([, items]) => items.length > 0)
    .map(([group, items]) => ({ group, items }));
}

export function parseShifts(text: string): number[] {
  if (!text.trim()) return [];
  const tokens = text
    .trim()
    .split(/[\s,;，；]+/)
    .filter(Boolean);
  const decimal = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;
  const shifts = tokens.map(Number);
  if (
    !tokens.every((token) => decimal.test(token)) ||
    !shifts.every(Number.isFinite)
  )
    throw new Error("NMR 位移必须为有限数值，以逗号或空格分隔");
  return shifts;
}

export function buildJobInputs(
  operation: Operation,
  input: {
    moleculeId?: string;
    irId?: string;
    ramanId?: string;
    nmrH: string;
    nmrC: string;
    limit: number;
  },
): Record<string, unknown> {
  if (operation === "predict_spectra") {
    if (!input.moleculeId) throw new Error("请先解析一个有效分子");
    return { molecule_id: input.moleculeId };
  }
  if (!input.irId && !input.ramanId)
    throw new Error("请先导入 IR 或 Raman 光谱");
  const result: Record<string, unknown> = {};
  if (input.irId) result.ir_id = input.irId;
  if (input.ramanId) result.raman_id = input.ramanId;
  const h = parseShifts(input.nmrH),
    c = parseShifts(input.nmrC);
  if (h.length) result.nmr_h = h;
  if (c.length) result.nmr_c = c;
  if (operation === "retrieve" || operation === "generate") {
    if (!Number.isInteger(input.limit) || input.limit < 1 || input.limit > 20)
      throw new Error("候选数量应为 1–20 的整数");
    result.limit = input.limit;
  }
  return result;
}

function finiteArray(value: unknown): value is number[] {
  return (
    Array.isArray(value) &&
    value.length > 1 &&
    value.every((item) => typeof item === "number" && Number.isFinite(item))
  );
}

export function resultSpectra(result: Record<string, unknown>): Spectrum[] {
  if (!finiteArray(result.wavenumber)) return [];
  const x = result.wavenumber;
  return (["ir", "raman"] as const).flatMap((modality) => {
    const values = result[modality];
    if (!finiteArray(values) || values.length !== x.length) return [];
    return [
      {
        id: `result-${modality}`,
        name: `预测 ${modality === "ir" ? "IR" : "Raman"}`,
        modality,
        axis_unit: "cm^-1" as const,
        intensity_unit: "归一化 [0,1]",
        domain: "theoretical" as const,
        wavenumber: x,
        intensity: values,
      },
    ];
  });
}

export function downloadJson(value: unknown, name: string) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
