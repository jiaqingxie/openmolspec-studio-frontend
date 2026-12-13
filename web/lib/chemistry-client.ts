import type {
  Attachment,
  Modality,
  Molecule,
  Spectrum,
  SpectrumMetadata,
  SpectrumInputs,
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
  artemisinin: "C[C@@H]1CC[C@H]2[C@H](C(=O)O[C@H]3[C@@]24[C@H]1CC[C@](O3)(OO4)C)C",
  青蒿素: "C[C@@H]1CC[C@H]2[C@H](C(=O)O[C@H]3[C@@]24[C@H]1CC[C@](O3)(OO4)C)C",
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

// RDKit GetPeriodicTable().GetAtomicWeight, in atomic number order.
const ELEMENTS = ("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn " +
  "Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd " +
  "Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf " +
  "Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og").split(" ");
const WEIGHTS = [
  1.008,4.003,6.941,9.012,10.812,12.011,14.007,15.999,18.998,20.18,22.99,24.305,26.982,28.086,30.974,
  32.067,35.453,39.948,39.098,40.078,44.956,47.867,50.944,51.996,54.938,55.845,58.933,58.693,63.546,65.39,
  69.723,72.61,74.922,78.96,79.904,83.8,85.468,87.62,88.906,91.224,92.906,95.94,98,101.07,102.906,106.42,
  107.868,112.412,114.818,118.711,121.76,127.6,126.904,131.29,132.905,137.328,138.906,140.116,140.908,
  144.24,145,150.36,151.964,157.25,158.925,162.5,164.93,167.26,168.934,173.04,174.967,178.49,180.948,
  183.84,186.207,190.23,192.217,195.078,196.967,200.59,204.383,207.2,208.98,209,210,222,223,226,227,
  232.038,231.036,238.029,237,244,243,247,247,251,252,257,258,259,262,267,268,269,270,269,278,281,281,
  285,284,289,288,293,292,294,
];
const ATOMIC_MASS = Object.fromEntries(ELEMENTS.map((el, i) => [el, WEIGHTS[i]]));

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
  const lines = content.trim().split(/\r\n?|\n/);
  const declared = /^\d+$/.test(lines[0].trim()) ? Number(lines[0]) : undefined;
  const offset = declared === undefined ? 0 : 2;
  const atomLines = lines.slice(offset);
  if (declared !== undefined && declared !== atomLines.length) {
    throw new Error("XYZ 声明的原子数与坐标行数不符。请保留第二行注释，每次上传一个构象。");
  }
  if (atomLines.length > 2000) throw new Error("XYZ 预览最多支持 2000 个原子。");
  const counts: Record<string, number> = {};
  const coords: { el: string; x: number; y: number; z: number }[] = [];
  for (const [index, line] of atomLines.entries()) {
    const [symbol, ...values] = line.trim().replace(/−/g, "-").split(/\s+/);
    const el = symbol.slice(0,1).toUpperCase() + symbol.slice(1).toLowerCase();
    if (!Object.hasOwn(ATOMIC_MASS, el) || values.length !== 3 ||
        values.some(v => !DECIMAL.test(v) || !Number.isFinite(Number(v)) || Math.abs(Number(v)) > 10000)) {
      throw new Error('XYZ 第 ' + (index + offset + 1) + ' 行需要元素符号和三个有效坐标（Å）。');
    }
    const [x, y, z] = values.map(Number);
    coords.push({ el, x, y, z });
    counts[el] = (counts[el] || 0) + 1;
  }
  if (!coords.length) {
    throw new Error("未在 XYZ 文件中解析到有效原子坐标");
  }
  const formula = hillFormula(counts) || filename;
  const xyz = [
    String(coords.length),
    "MindSpec XYZ",
    ...coords.map(
      (a) => [a.el, a.x, a.y, a.z].join(" "),
    ),
  ].join("\n");
  const reasons: string[] = [];
  if (coords.length < 2 || coords.length > 80) reasons.push("振动光谱模型需要 2 至 80 个原子。");
  if (counts.Og) reasons.push("当前振动光谱模型不支持 Og。");
  if (!reasons.length && coords.some((a, i) => coords.slice(0, i).some(b =>
    Math.hypot(a.x-b.x, a.y-b.y, a.z-b.z) < 0.3))) {
    reasons.push("存在距离小于 0.3 Å 的原子，请检查坐标和单位。");
  }
  if (!reasons.length && !coords.some((a, i) => coords.slice(0, i).some(b =>
    Math.hypot(a.x-b.x, a.y-b.y, a.z-b.z) < 5))) {
    reasons.push("没有距离小于 5 Å 的原子对，请检查坐标和单位。");
  }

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
      model_eligible: reasons.length === 0,
      reasons,
      elements: Object.keys(counts),
    },
    svg,
  };
}

const DECIMAL = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i;

export function parseSpectrumFile(
  content: string,
  name: string,
  modality: Modality,
  metadata?: SpectrumMetadata,
): Spectrum {
  const isNmr = modality === "nmr_1h" || modality === "nmr_13c" || modality === "hsqc";
  const axisMode = isNmr ? "explicit" : metadata?.axis_mode ?? "explicit";
  const axisUnit = isNmr ? "ppm" : metadata?.axis_unit ?? "cm^-1";
  const intensityUnit = metadata?.intensity_unit || (isNmr ? "相对强度" : "a.u.");
  const x: number[] = [];
  const y: number[] = [];
  const pairs: [number, number][] = [];
  let width = 0;
  let headerWidth = 0;
  for (const [index, raw] of content.split(/\r\n?|\n/).entries()) {
    const line = raw.trim().replace(/−/g, "-");
    if (!line || line.startsWith("#") || line.startsWith("//")) continue;
    const delimited = /[，,;；\t]/.test(raw);
    const cells = (delimited ? raw.replace(/−/g, "-").split(/[，,;；\t]/) : line.split(/\s+/))
      .map((v) => v.trim().replace(/^"([^"]*)"$/, "$1").trim());
    const row = index + 1;
    if (!x.length && !headerWidth && cells.every((v) => v && !DECIMAL.test(v) && !/^[+-]?(nan|inf(inity)?)$/i.test(v)) &&
        /ppm|shift|intensity|wavenumber|波数|强度|位移|^([xych]|¹³C|¹H|13C|1H)\b/i.test(line)) {
      if (modality === "hsqc" && /^(?:1H|¹H|H\b|氢)/i.test(cells[0]))
        throw new Error("HSQC 列顺序应为 ¹³C ppm、¹H ppm，请调整后导入。");
      if (isNmr && /^(?:intensity|强度|积分)/i.test(cells[0]))
        throw new Error("NMR 第一列应为化学位移 (ppm)。");
      if ((modality === "nmr_1h" && /^(?:13C|¹³C|碳)/i.test(cells[0])) ||
          (modality === "nmr_13c" && /^(?:1H|¹H|氢)/i.test(cells[0])))
        throw new Error("峰表表头与所选核种不一致，请确认氢谱或碳谱。");
      if (!isNmr && axisMode === "explicit" && /^(?:intensity|强度|吸光度|%T)/i.test(cells[0]))
        throw new Error("第一列应为横轴数值，第二列为强度。");
      if (!isNmr && /%\s*t\b|t\s*%/i.test(line) && !/^(?:%\s*T|T\s*%)$/i.test(intensityUnit))
        throw new Error("表头标注了透过率，请在强度单位填写 %T。");
      headerWidth = delimited ? cells.length : 1;
      continue;
    }
    if (cells.some((v) => !DECIMAL.test(v) || !Number.isFinite(Number(v))))
      throw new Error(`第 ${row} 行有空列或无效数值，请检查后导入。`);
    if (modality === "hsqc" && cells.length !== 2)
      throw new Error(`第 ${row} 行应有两列 HSQC 数值（¹³C ppm、¹H ppm）。`);
    if (!isNmr && cells.length !== (axisMode === "model_grid" ? 1 : 2))
      throw new Error(`第 ${row} 行与所选横轴格式不符，请选择两列波数与强度或一列 1024 点强度。`);
    if (cells.length > 2 || (width && cells.length !== width) || (headerWidth > 1 && cells.length !== headerWidth))
      throw new Error(`第 ${row} 行列数不符，每行请统一使用一列位移或两列位移与强度。`);
    width = cells.length;
    const [a, b] = cells.map(Number);
    if (isNmr && (Math.abs(a) > 10000 || (modality === "hsqc" && Math.abs(b) > 10000)))
      throw new Error(`第 ${row} 行位移超出支持范围（±10000 ppm）。`);
    if (isNmr && x.length >= 256) throw new Error("每张峰表最多支持 256 行，请检查输入。");
    if (modality === "hsqc") {
      pairs.push([a, b]);
      x.push(b);
      y.push(a);
    } else if (axisMode === "model_grid") {
      x.push(400 + (3600 * x.length) / 1023);
      y.push(a);
    } else {
      x.push(a);
      y.push(b ?? 1);
    }
  }
  if (!x.length) throw new Error("没有读到数值，请确认 CSV / TXT 格式。");
  if (axisMode === "model_grid" && x.length !== 1024)
    throw new Error(`模型网格需要 1024 个强度值，当前有 ${x.length} 个。`);
  const reasons: string[] = [];
  if (!isNmr) {
    if (axisUnit !== "cm^-1") reasons.push("模型需要 cm⁻¹ 波数轴。");
    if (x.reduce((a, b) => Math.min(a, b)) > 400 || x.reduce((a, b) => Math.max(a, b)) < 4000)
      reasons.push("模型输入需要覆盖 400–4000 cm⁻¹。");
    if (new Set(x).size !== x.length) reasons.push("请先合并重复波数。");
    if (y.every((v) => v === y[0])) reasons.push("强度不能全部相同。");
  }
  const description = pairs.length ? "组 HSQC 交叉峰 (¹³C, ¹H)" : isNmr ? "个 NMR 峰 (ppm)" : "个光谱采样点";
  return {
    id: `spec_${crypto.randomUUID().slice(0, 12)}`,
    name, modality, axis_unit: axisUnit, intensity_unit: intensityUnit,
    domain: metadata?.domain ?? "experimental", axis_mode: axisMode,
    wavenumber: x, intensity: y,
    ...(pairs.length ? { hsqc_pairs: pairs } : {}),
    raw: { wavenumber: axisMode === "model_grid" ? null : x, intensity: y,
      axis_unit: axisUnit, intensity_unit: intensityUnit },
    quality: { model_eligible: !reasons.length, reasons },
    processing: { steps: [`解析 ${x.length} ${description}`] },
    provenance: { source: name },
  };
}

// Keep the preview on its original axis. Only the inference vector uses the model grid.
function vibrationalGrid(sp: Spectrum): number[] {
  const xs = sp.wavenumber;
  const ys = sp.intensity;
  const order = xs.map((_, i) => i).sort((a,b) => xs[a] - xs[b]);
  if (xs.length < 2 || ys.length !== xs.length || sp.axis_unit !== "cm^-1" ||
      xs[order[0]] > 400 || xs[order.at(-1)!] < 4000 ||
      order.some((i,j) => !Number.isFinite(xs[i]) || (j && xs[i] === xs[order[j-1]])))
    throw new Error("请提供覆盖 400–4000 cm⁻¹ 的有效波数轴。");
  const transmission = /^(%\s*T|T\s*%|透过率\s*[(（]?%[)）]?|%\s*transmittance)$/i.test(sp.intensity_unit?.trim() ?? "");
  if (transmission && (sp.modality !== "ir" || ys.some(v => v <= 0 || v > 100)))
    throw new Error("%T 仅支持大于 0 且不超过 100 的红外透过率。");
  const signal = transmission ? ys.map(v => -Math.log10(v / 100)) : ys;
  let right = 1;
  const grid = Array.from({length: 1024}, (_, i) => {
    const x = 400 + (3600 * i) / 1023;
    while (right < order.length - 1 && xs[order[right]] < x) right++;
    const a = order[right - 1], b = order[right];
    const weight = (x - xs[a]) / (xs[b] - xs[a]);
    return signal[a] * (1 - weight) + signal[b] * weight;
  });
  const min = Math.min(...grid), span = Math.max(...grid) - min;
  if (!Number.isFinite(span) || span <= 0) throw new Error("模型网格上没有有效的强度变化。");
  return grid.map(v => (v - min) / span);
}

export function spectrumInputs(attachments: Attachment[]): SpectrumInputs | undefined {
  const spectra: SpectrumInputs = {};
  for (const att of attachments) {
    if (att.kind !== "spectrum") continue;
    const sp = att.spectrum;
    if (!sp) throw new Error("找不到谱图数据，请重新导入。");
    const key = ({nmr_1h:"nmr_h", nmr_13c:"nmr_c", hsqc:"hsqc_peaks", ir:"ir", raman:"raman"} as const)[sp.modality];
    if (spectra[key]) throw new Error("同一谱种有多份文件，请按样品分开发送。");
    if (sp.quality?.model_eligible === false) throw new Error(sp.quality.reasons.join(" ") || "该谱图仅供预览。");
    const values = key === "hsqc_peaks" ? sp.hsqc_pairs :
      key === "ir" || key === "raman" ? vibrationalGrid(sp) : sp.wavenumber;
    if (!values?.length) throw new Error("谱图缺少有效数据，请重新导入。");
    spectra[key] = {domain:sp.domain ?? "unknown", values};
  }
  return Object.keys(spectra).length ? spectra : undefined;
}

export function xyzInput(attachments: Attachment[]): string | undefined {
  const structures = attachments.filter(a => a.kind === "molecule");
  const files = structures.filter(a => !a.smiles && !a.molecule?.smiles);
  if (!files.length) return undefined;
  if (structures.length > 1) throw new Error("一次只计算一个 XYZ 构象，请将其他分子分开发送。");
  if (attachments.some(a => a.kind === "spectrum")) throw new Error("请将 XYZ 构象和实测谱图分开发送。");
  const molecule = files[0].molecule;
  if (!molecule?.xyz) throw new Error("未找到完整 XYZ 坐标，请重新上传。");
  if (molecule.applicability?.model_eligible === false)
    throw new Error(molecule.applicability.reasons.join(" "));
  return molecule.xyz;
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
      }
    } else if (att.kind === "spectrum" && att.spectrum) {
      const sp = att.spectrum;
      const label = {nmr_1h:"1H NMR", nmr_13c:"13C NMR", hsqc:"HSQC", ir:"IR", raman:"Raman"}[sp.modality];
      const values = sp.modality === "hsqc" ? sp.hsqc_pairs :
        sp.modality.startsWith("nmr_") ? sp.wavenumber : undefined;
      lines.push(values ? `[${label}] ${JSON.stringify(values)} ppm` : `[${label}] ${sp.wavenumber.length} 个采样点`);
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
