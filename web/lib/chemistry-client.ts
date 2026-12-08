import type {
  Attachment,
  Modality,
  Molecule,
  Spectrum,
  SpectrumMetadata,
} from "./types.ts";

export const COMMON_MOLECULE_SMILES: Record<string, string> = {
  ethanol: "CCO",
  乙醇: "CCO",
  酒精: "CCO",
  methanol: "CO",
  甲醇: "CO",
  acetone: "CC(=O)C",
  丙酮: "CC(=O)C",
  benzene: "c1ccccc1",
  苯: "c1ccccc1",
  toluene: "Cc1ccccc1",
  甲苯: "Cc1ccccc1",
  phenol: "Oc1ccccc1",
  苯酚: "Oc1ccccc1",
  aniline: "Nc1ccccc1",
  苯胺: "Nc1ccccc1",
  aspirin: "CC(=O)Oc1ccccc1C(=O)O",
  阿司匹林: "CC(=O)Oc1ccccc1C(=O)O",
  乙酰水杨酸: "CC(=O)Oc1ccccc1C(=O)O",
  caffeine: "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
  咖啡因: "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
  ibuprofen: "CC(C)Cc1ccc(C(C)C(=O)O)cc1",
  布洛芬: "CC(C)Cc1ccc(C(C)C(=O)O)cc1",
  paracetamol: "CC(=O)Nc1ccc(O)cc1",
  acetaminophen: "CC(=O)Nc1ccc(O)cc1",
  对乙酰氨基酚: "CC(=O)Nc1ccc(O)cc1",
  quercetin: "O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12",
  槲皮素: "O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12",
  sucrose:
    "C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O",
  蔗糖: "C([C@@H]1[C@H]([C@@H]([C@H]([C@H](O1)O[C@]2([C@H]([C@@H]([C@H](O2)CO)O)O)CO)O)O)O)O",
  glucose: "OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O",
  葡萄糖: "OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O",
  butanenitrile: "CCCC#N",
  丁腈: "CCCC#N",
  vanillin: "COc1cc(C=O)ccc1O",
  香草醛: "COc1cc(C=O)ccc1O",
  "benzoic acid": "O=C(O)c1ccccc1",
  苯甲酸: "O=C(O)c1ccccc1",
  "salicylic acid": "O=C(O)c1ccccc1O",
  水杨酸: "O=C(O)c1ccccc1O",
  "terephthalic acid": "O=C(O)c1ccc(C(=O)O)cc1",
  对苯二甲酸: "O=C(O)c1ccc(C(=O)O)cc1",
  "ethyl acetate": "CCOC(C)=O",
  乙酸乙酯: "CCOC(C)=O",
  "acetic acid": "CC(=O)O",
  乙酸: "CC(=O)O",
  pyridine: "c1ccncc1",
  吡啶: "c1ccncc1",
  triphenylphosphine: "c1ccc(P(c2ccccc2)c2ccccc2)cc1",
  三苯基膦: "c1ccc(P(c2ccccc2)c2ccccc2)cc1",
  "triethyl phosphate": "CCOP(=O)(OCC)OCC",
  磷酸三乙酯: "CCOP(=O)(OCC)OCC",
  "phenylboronic acid": "OB(O)c1ccccc1",
  苯硼酸: "OB(O)c1ccccc1",
  tetramethylsilane: "C[Si](C)(C)C",
  tms: "C[Si](C)(C)C",
  四甲基硅烷: "C[Si](C)(C)C",
  fluorobenzene: "Fc1ccccc1",
  氟苯: "Fc1ccccc1",
};

const ATOMIC_MASS: Record<string, number> = {
  H: 1.008,
  B: 10.81,
  C: 12.011,
  N: 14.007,
  O: 15.999,
  F: 18.998,
  Na: 22.99,
  Si: 28.085,
  P: 30.974,
  S: 32.06,
  Cl: 35.45,
  K: 39.098,
  Br: 79.904,
  I: 126.904,
};

const VALENCE: Record<string, number> = {
  B: 3,
  C: 4,
  N: 3,
  O: 2,
  F: 1,
  Si: 4,
  P: 3,
  S: 2,
  Cl: 1,
  Br: 1,
  I: 1,
};

export function resolveMoleculeNameOrSmiles(raw: string): string {
  const clean = raw.trim();
  if (!clean) return "";
  return COMMON_MOLECULE_SMILES[clean.toLowerCase()] ?? clean;
}

function hillFormula(counts: Record<string, number>): string {
  const keys = Object.keys(counts).filter((k) => counts[k] > 0);
  const ordered: string[] = [];
  if (counts.C) {
    ordered.push("C");
    if (counts.H) ordered.push("H");
    keys
      .filter((k) => k !== "C" && k !== "H")
      .sort()
      .forEach((k) => ordered.push(k));
  } else {
    keys.sort().forEach((k) => ordered.push(k));
  }
  return ordered
    .map((el) => `${el}${counts[el] > 1 ? counts[el] : ""}`)
    .join("");
}

function estimateMass(counts: Record<string, number>): number {
  let mass = 0;
  for (const [el, count] of Object.entries(counts)) {
    mass += (ATOMIC_MASS[el] ?? 12.0) * count;
  }
  return Number(mass.toFixed(3));
}

export function parseMolblockV2000(molblock: string): {
  counts: Record<string, number>;
  atomCount: number;
  heavyAtoms: number;
  xyz: string;
} | null {
  const lines = molblock.replace(/\r\n/g, "\n").split("\n");
  if (lines.length < 5) return null;
  const countsLine = lines[3] || "";
  const atomNum = parseInt(countsLine.slice(0, 3).trim(), 10);
  const bondNum = parseInt(countsLine.slice(3, 6).trim(), 10);
  if (!Number.isFinite(atomNum) || atomNum <= 0 || atomNum > 2000) return null;
  const atoms: { el: string; x: number; y: number; z: number }[] = [];
  const bondOrderSum = new Array<number>(atomNum).fill(0);
  const counts: Record<string, number> = {};

  for (let i = 0; i < atomNum; i++) {
    const line = lines[4 + i] || "";
    const parts = line.trim().split(/\s+/);
    const x = Number(parts[0]);
    const y = Number(parts[1]);
    const z = Number(parts[2]);
    const el = (parts[3] || "C").replace(/[^A-Za-z]/g, "");
    if (!Number.isFinite(x) || !Number.isFinite(y) || !el) return null;
    atoms.push({ el, x, y, z: Number.isFinite(z) ? z : 0 });
    counts[el] = (counts[el] || 0) + 1;
  }

  let hasExplicitH = Boolean(counts.H);
  if (Number.isFinite(bondNum) && bondNum > 0) {
    for (let i = 0; i < bondNum; i++) {
      const line = lines[4 + atomNum + i] || "";
      const a1 = parseInt(line.slice(0, 3).trim(), 10) - 1;
      const a2 = parseInt(line.slice(3, 6).trim(), 10) - 1;
      const orderRaw = parseInt(line.slice(6, 9).trim(), 10);
      const order = orderRaw === 4 ? 1.5 : Math.min(Math.max(orderRaw || 1, 1), 3);
      if (a1 >= 0 && a1 < atomNum) bondOrderSum[a1] += order;
      if (a2 >= 0 && a2 < atomNum) bondOrderSum[a2] += order;
    }
  }

  let implicitH = 0;
  if (!hasExplicitH) {
    atoms.forEach((atom, idx) => {
      const target = VALENCE[atom.el];
      if (target !== undefined) {
        const needed = Math.max(0, Math.round(target - bondOrderSum[idx]));
        implicitH += needed;
      }
    });
    if (implicitH > 0) counts.H = (counts.H || 0) + implicitH;
  }

  const xyzLines = [
    String(atoms.length),
    "Generated from molecular structure",
    ...atoms.map(
      (a) => `${a.el} ${a.x.toFixed(4)} ${a.y.toFixed(4)} ${a.z.toFixed(4)}`,
    ),
  ];

  return {
    counts,
    atomCount: atoms.length + (hasExplicitH ? 0 : implicitH),
    heavyAtoms: atoms.filter((a) => a.el !== "H").length,
    xyz: xyzLines.join("\n"),
  };
}

export function buildMoleculeFromKetcher({
  smiles,
  molblock,
  svg,
}: {
  smiles: string;
  molblock: string;
  svg: string;
}): Molecule {
  const parsed = parseMolblockV2000(molblock);
  const counts = parsed?.counts ?? {};
  const formula = parsed ? hillFormula(counts) : smiles.slice(0, 18);
  const molecular_weight = parsed ? estimateMass(counts) : 0;
  const atom_count = parsed?.atomCount ?? smiles.replace(/[^A-Za-z]/g, "").length;
  const elements = Object.keys(counts);

  return {
    id: `mol_${crypto.randomUUID().slice(0, 12)}`,
    smiles: smiles.trim(),
    formula: formula || smiles.trim(),
    molecular_weight,
    atom_count,
    inchi_key: "",
    molblock,
    xyz: parsed?.xyz ?? "",
    applicability: {
      model_eligible: true,
      reasons: [],
      elements,
    },
    svg:
      svg ||
      `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 180 100"><rect width="180" height="100" fill="#fbfcf8"/><text x="90" y="54" text-anchor="middle" font-family="monospace" font-size="13" fill="#355b42">${escapeXml(smiles.slice(0, 22))}</text></svg>`,
  };
}

export function parseXyzMolecule(content: string, filename: string): Molecule {
  const lines = content
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((line) => line.trim())
    .filter((line, idx) => idx < 2 || line.length > 0);
  const declared = parseInt(lines[0] || "", 10);
  const atomLines = Number.isFinite(declared) ? lines.slice(2, 2 + declared) : lines;
  const counts: Record<string, number> = {};
  const coords: { el: string; x: number; y: number; z: number }[] = [];
  for (const line of atomLines) {
    const parts = line.split(/\s+/);
    if (parts.length < 4) continue;
    const el = parts[0].replace(/[^A-Za-z]/g, "");
    const x = Number(parts[1]);
    const y = Number(parts[2]);
    const z = Number(parts[3]);
    if (!el || !Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z))
      continue;
    coords.push({ el, x, y, z });
    counts[el] = (counts[el] || 0) + 1;
  }
  if (!coords.length) {
    throw new Error("未在 XYZ 文件中解析到有效原子坐标");
  }
  const formula = hillFormula(counts) || filename;
  const xyz = [
    String(coords.length),
    filename,
    ...coords.map(
      (a) => `${a.el} ${a.x.toFixed(4)} ${a.y.toFixed(4)} ${a.z.toFixed(4)}`,
    ),
  ].join("\n");

  // Simple projected 2D preview SVG for thumbnail
  const xs = coords.map((a) => a.x);
  const ys = coords.map((a) => a.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const span = Math.max(maxX - minX, maxY - minY, 1);
  const circles = coords
    .map((a) => {
      const cx = 24 + ((a.x - minX) / span) * 132;
      const cy = 20 + ((a.y - minY) / span) * 80;
      const fill =
        a.el === "O"
          ? "#c25447"
          : a.el === "N"
            ? "#446c9c"
            : a.el === "H"
              ? "#a6b5a2"
              : "#46755d";
      const r = a.el === "H" ? 3.2 : 5.4;
      return `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${r}" fill="${fill}" opacity="0.88"/>`;
    })
    .join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 180 120"><rect width="180" height="120" fill="#fbfcf8"/>${circles}</svg>`;

  return {
    id: `mol_${crypto.randomUUID().slice(0, 12)}`,
    smiles: "",
    formula,
    molecular_weight: estimateMass(counts),
    atom_count: coords.length,
    inchi_key: "",
    molblock: "",
    xyz,
    applicability: {
      model_eligible: true,
      reasons: [],
      elements: Object.keys(counts),
    },
    svg,
  };
}

export function parseSpectrumFile(
  content: string,
  name: string,
  modality: Modality,
  metadata?: SpectrumMetadata,
): Spectrum {
  const trimmed = content.trim();
  if (!trimmed) throw new Error("光谱文件为空");

  const lines = trimmed
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#") && !line.startsWith("//"));

  const xRaw: number[] = [];
  const yRaw: number[] = [];
  const hsqcPairs: [number, number][] = [];

  for (const line of lines) {
    const tokens = line
      .replace(/，/g, ",")
      .split(/[\s,;\t]+/)
      .filter(Boolean);
    const nums = tokens.map(Number);
    if (!nums.length || nums.some((n) => !Number.isFinite(n))) continue;
    if (modality === "hsqc" && nums.length >= 2) {
      hsqcPairs.push([nums[0], nums[1]]);
      xRaw.push(nums[1]);
      yRaw.push(nums[0]);
    } else if (nums.length >= 2) {
      xRaw.push(nums[0]);
      yRaw.push(nums[1]);
    } else {
      yRaw.push(nums[0]);
    }
  }

  if (!yRaw.length) {
    throw new Error("未在文件中解析到有效数值列，请确认 CSV / TXT 格式");
  }

  const isNmr =
    modality === "nmr_1h" || modality === "nmr_13c" || modality === "hsqc";
  const axisMode = metadata?.axis_mode ?? (xRaw.length ? "explicit" : "model_grid");
  const axisUnit: Spectrum["axis_unit"] = isNmr
    ? "ppm"
    : metadata?.axis_unit ?? (axisMode === "model_grid" ? "cm^-1" : "cm^-1");
  const intensityUnit = metadata?.intensity_unit || (isNmr ? "相对强度" : "a.u.");
  const domain = metadata?.domain ?? "experimental";

  let wavenumber: number[];
  let intensity: number[];
  const steps: string[] = [];

  if (modality === "nmr_1h" || modality === "nmr_13c") {
    if (xRaw.length === yRaw.length && xRaw.length > 0) {
      wavenumber = xRaw;
      intensity = yRaw;
      steps.push(`解析 ${wavenumber.length} 个两列 NMR 峰位与强度`);
    } else {
      wavenumber = yRaw;
      intensity = yRaw.map(() => 1);
      steps.push(`解析 ${wavenumber.length} 个 NMR 化学位移峰 (ppm)`);
    }
  } else if (modality === "hsqc") {
    wavenumber = xRaw;
    intensity = yRaw;
    steps.push(`解析 ${hsqcPairs.length} 组 (¹³C, ¹H) HSQC 交叉峰`);
  } else if (axisMode === "model_grid" || xRaw.length === 0) {
    const n = yRaw.length;
    wavenumber = Array.from(
      { length: n },
      (_, i) => 400 + (3600 * i) / Math.max(n - 1, 1),
    );
    intensity = yRaw;
    steps.push(`按 400–4000 cm⁻¹ 均匀网格映射 ${n} 个采样点`);
  } else {
    wavenumber = xRaw;
    intensity = yRaw;
    steps.push(`解析 ${wavenumber.length} 个两列 (${axisUnit}) 谱图采样点`);
  }

  const minX = Math.min(...wavenumber);
  const maxX = Math.max(...wavenumber);
  const reasons: string[] = [];
  let modelEligible = true;

  if (!isNmr) {
    if (axisUnit !== "cm^-1") {
      modelEligible = false;
      reasons.push("模型输入要求横轴单位为 cm⁻¹");
    }
    if (maxX - minX < 500) {
      modelEligible = false;
      reasons.push(`当前波数范围 (${minX.toFixed(0)}–${maxX.toFixed(0)} cm⁻¹) 较窄，仅供局部参考`);
    }
  }

  return {
    id: `spec_${crypto.randomUUID().slice(0, 12)}`,
    name,
    modality,
    axis_unit: axisUnit,
    intensity_unit: intensityUnit,
    domain,
    axis_mode: axisMode,
    wavenumber,
    intensity,
    ...(hsqcPairs.length ? { hsqc_pairs: hsqcPairs } : {}),
    raw: {
      wavenumber: xRaw.length ? xRaw : null,
      intensity: yRaw,
      axis_unit: axisUnit || "unknown",
      intensity_unit: intensityUnit,
    },
    quality: {
      model_eligible: modelEligible,
      reasons,
    },
    processing: { steps },
    provenance: { source: name },
  };
}

export function summarizeAttachmentsForPrompt(attachments: Attachment[]): string {
  if (!attachments.length) return "";
  const lines: string[] = [];
  for (const att of attachments) {
    if (att.kind === "molecule") {
      const smi = att.smiles || att.molecule?.smiles;
      const formula = att.formula || att.molecule?.formula;
      if (smi) {
        lines.push(
          `[附带分子结构] ${formula ? `分子式: ${formula}, ` : ""}SMILES: ${smi}`,
        );
      } else if (att.molecule?.xyz) {
        const xyzPreview = att.molecule.xyz.split("\n").slice(0, 42).join("\n");
        lines.push(
          `[附带分子 XYZ 坐标] 文件: ${att.name}, 分子式: ${formula || "未知"}, 原子数: ${att.molecule.atom_count}\n${xyzPreview}`,
        );
      }
    } else if (att.kind === "spectrum" && att.spectrum) {
      const sp = att.spectrum;
      if (sp.modality === "hsqc" && sp.hsqc_pairs?.length) {
        const sample = sp.hsqc_pairs
          .slice(0, 40)
          .map(([c, h]) => `[${c.toFixed(2)}, ${h.toFixed(3)}]`)
          .join(", ");
        lines.push(
          `[附带 2D HSQC 峰表] 文件: ${sp.name}, 共 ${sp.hsqc_pairs.length} 组 (13C, 1H) ppm: [${sample}]`,
        );
      } else if (sp.modality === "nmr_1h" || sp.modality === "nmr_13c") {
        const nuc = sp.modality === "nmr_1h" ? "1H" : "13C";
        const peaks = sp.wavenumber
          .slice(0, 80)
          .map((p) => Number(p.toFixed(3)));
        lines.push(
          `[附带 ${nuc} NMR 峰表] 文件: ${sp.name}, peaks_ppm: ${JSON.stringify(peaks)}`,
        );
      } else {
        // Summarize top local maxima for IR/Raman so prompt stays concise
        const peaks: { x: number; y: number }[] = [];
        for (let i = 1; i < sp.intensity.length - 1; i++) {
          if (
            sp.intensity[i] > sp.intensity[i - 1] &&
            sp.intensity[i] >= sp.intensity[i + 1]
          ) {
            peaks.push({ x: sp.wavenumber[i], y: sp.intensity[i] });
          }
        }
        peaks.sort((a, b) => b.y - a.y);
        const top = peaks
          .slice(0, 12)
          .map((p) => `${p.x.toFixed(1)} ${sp.axis_unit || "cm^-1"}`)
          .join(", ");
        lines.push(
          `[附带 ${sp.modality.toUpperCase()} 光谱] 文件: ${sp.name}, ${sp.wavenumber.length} 点 (${Math.min(...sp.wavenumber).toFixed(0)}–${Math.max(...sp.wavenumber).toFixed(0)} ${sp.axis_unit || "cm^-1"}), 主要强峰: ${top || "见曲线"}`,
        );
      }
    }
  }
  return lines.join("\n");
}

function escapeXml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
