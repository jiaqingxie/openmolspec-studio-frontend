"use client";

import { Component } from "react";
import {
  ArrowUpRightIcon,
  CheckCircleIcon,
  DownloadSimpleIcon,
  FlaskIcon,
  WarningCircleIcon,
} from "@phosphor-icons/react";
import { downloadJson, resultSpectra, formatToolName } from "@/lib/science";
import { SpectrumChart } from "./spectrum-chart";

interface PeakRow {
  shift_ppm: number;
  integral?: number;
  integral_label?: string;
  atom_count?: number;
  multiplicity?: string;
  atom_indices?: number[];
}

interface EnvRow {
  atom_indices: number[];
  prediction_ppm: number;
}

interface AssignmentRow {
  observed_ppm: number;
  predicted_ppm: number;
  absolute_error_ppm: number;
  atom_indices: number[];
}

interface HsqcPredicted {
  carbon_atom_index: number;
  ppm: [number, number];
}

interface HsqcAssignment {
  peak_index: number;
  carbon_atom_index: number;
  measured_ppm: [number, number];
  predicted_ppm: [number, number];
}

function NmrSvgPlot({
  positions,
  integrals,
  multiplicities,
  label,
  unit = "ppm",
  reverse = true,
  is1H = false,
}: {
  positions: number[];
  integrals?: number[];
  multiplicities?: string[];
  label: string;
  unit?: string;
  reverse?: boolean;
  is1H?: boolean;
}) {
  const finite = positions.filter((v) => Number.isFinite(v));
  if (!finite.length) return null;

  const hasIntegrals =
    is1H &&
    Array.isArray(integrals) &&
    integrals.length === positions.length &&
    integrals.some((v) => v > 0);

  let lo = Math.min(...finite);
  let hi = Math.max(...finite);
  const margin = Math.max((hi - lo) * 0.09, unit === "ppm" ? 0.8 : 15);
  lo -= margin;
  hi += margin;
  if (unit === "ppm") {
    lo = Math.min(lo, 0);
    hi = Math.max(hi, label.includes("13C") || label.includes("¹³C") ? 210 : 11);
  }
  const baseY = hasIntegrals ? 198 : 172;
  const peakH = hasIntegrals ? 120 : 124;
  const x = (v: number) =>
    48 + ((reverse ? hi - v : v - lo) / Math.max(hi - lo, 1e-6)) * 572;
  const weights =
    integrals && integrals.length === positions.length
      ? integrals
      : positions.map(() => 1);
  const maxW = Math.max(...weights, 1e-6);

  const ticks = Array.from({ length: 6 }, (_, i) => lo + ((hi - lo) * i) / 5);

  let curvePath = "";
  let fillPath = "";
  let integralPath = "";
  const totalH = hasIntegrals
    ? weights.reduce((acc, v) => acc + (Number.isFinite(v) ? v : 0), 0)
    : 0;

  if (hasIntegrals) {
    const nGrid = 360;
    const gamma = (hi - lo) * 0.0055;
    const pts: [number, number][] = [];
    const cum: [number, number][] = [];
    let acc = 0;
    for (let gi = 0; gi <= nGrid; gi++) {
      const ppm = reverse
        ? hi - ((hi - lo) * gi) / nGrid
        : lo + ((hi - lo) * gi) / nGrid;
      let yv = 0;
      for (let i = 0; i < positions.length; i++) {
        const d = ppm - positions[i];
        yv += weights[i] * ((gamma * gamma) / (d * d + gamma * gamma));
      }
      pts.push([ppm, yv]);
      acc += yv;
      cum.push([ppm, acc]);
    }
    const maxY = Math.max(...pts.map((p) => p[1]), 1e-6);
    const maxCum = Math.max(acc, 1e-6);
    curvePath = pts
      .map(
        ([ppm, yv], i) =>
          `${i ? "L" : "M"}${x(ppm).toFixed(1)},${(baseY - 2 - (yv / maxY) * peakH).toFixed(1)}`,
      )
      .join(" ");
    fillPath = `${curvePath} L${x(pts[pts.length - 1][0]).toFixed(1)},${baseY - 1} L${x(pts[0][0]).toFixed(1)},${baseY - 1} Z`;
    const intTop = 34;
    const intBot = baseY - 12;
    integralPath = cum
      .map(
        ([ppm, c], i) =>
          `${i ? "L" : "M"}${x(ppm).toFixed(1)},${(intBot - (c / maxCum) * (intBot - intTop)).toFixed(1)}`,
      )
      .join(" ");
  }

  return (
    <div className="ms-result-plot-wrap">
      <svg
        viewBox={`0 0 640 ${hasIntegrals ? 236 : 210}`}
        className="ms-result-svg"
        role="img"
        aria-label={label}
      >
        {ticks.map((v, idx) => {
          const px = x(v);
          return (
            <g key={idx}>
              <line
                x1={px}
                x2={px}
                y1={28}
                y2={baseY}
                stroke="#e8eee2"
                strokeDasharray="2 3"
              />
              <line x1={px} x2={px} y1={baseY} y2={baseY + 5} stroke="#9eb098" />
              <text
                x={px}
                y={baseY + 18}
                textAnchor="middle"
                fill="#6c7f67"
                fontSize={10.5}
              >
                {Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1)}
              </text>
            </g>
          );
        })}
        <line
          x1={48}
          y1={baseY}
          x2={620}
          y2={baseY}
          stroke="#98ac92"
          strokeWidth={1.2}
        />
        {hasIntegrals ? (
          <>
            <path d={fillPath} fill="rgba(80, 126, 94, 0.13)" />
            <path
              d={curvePath}
              fill="none"
              stroke="#46755d"
              strokeWidth={1.6}
            />
            <path
              d={integralPath}
              fill="none"
              stroke="#c48135"
              strokeWidth={1.75}
              strokeDasharray="5 2.5"
              opacity={0.9}
            />
            {positions.map((p, idx) => {
              const px = x(p);
              const py = baseY - 2 - (weights[idx] / maxW) * peakH * 0.9;
              const mult = multiplicities?.[idx]
                ? ` (${multiplicities[idx]})`
                : "";
              return (
                <g key={idx}>
                  <line
                    x1={px}
                    x2={px}
                    y1={baseY - 1}
                    y2={py}
                    stroke="#345c47"
                    strokeWidth={1.1}
                    opacity={0.45}
                  />
                  <text
                    x={px}
                    y={Math.max(40, py - 5)}
                    textAnchor="middle"
                    fill="#9e6322"
                    fontSize={10}
                    fontWeight={600}
                  >
                    {`${weights[idx]}H${mult}`}
                  </text>
                </g>
              );
            })}
            <text
              x={618}
              y={19}
              textAnchor="end"
              fill="#9e6322"
              fontSize={10.5}
              fontWeight={600}
            >
              {`∫ 积分曲线 · 总计 ${totalH}H`}
            </text>
          </>
        ) : (
          positions.map((p, idx) => {
            const px = x(p);
            const h = (weights[idx] / maxW) * peakH;
            return (
              <line
                key={idx}
                x1={px}
                x2={px}
                y1={baseY - 1}
                y2={baseY - 1 - h}
                stroke="#46755d"
                strokeWidth={unit === "m/z" ? 1.8 : 2}
              />
            );
          })
        )}
        <text
          x={50}
          y={19}
          fill="#355240"
          fontSize={11.5}
          fontWeight={600}
        >
          {label}
        </text>
        <text
          x={620}
          y={baseY + 32}
          textAnchor="end"
          fill="#7a8c74"
          fontSize={10.5}
        >
          {unit}
        </text>
      </svg>
    </div>
  );
}

function HsqcSvgPlot({
  measured,
  predicted,
}: {
  measured: [number, number][];
  predicted: HsqcPredicted[];
}) {
  const all = [...measured, ...predicted.map((p) => p.ppm)];
  if (!all.length) return null;
  const carbons = all.map((p) => p[0]);
  const hydrogens = all.map((p) => p[1]);
  const cMax = Math.ceil(Math.max(...carbons) + 2);
  const cMin = Math.floor(Math.min(...carbons) - 2);
  const hMax = Math.ceil((Math.max(...hydrogens) + 0.15) * 10) / 10;
  const hMin = Math.floor((Math.min(...hydrogens) - 0.15) * 10) / 10;
  const x = (h: number) => 64 + (512 * (hMax - h)) / Math.max(hMax - hMin, 0.1);
  const y = (c: number) => 24 + (196 * (c - cMin)) / Math.max(cMax - cMin, 1);

  return (
    <div className="ms-result-plot-wrap">
      <svg
        viewBox="0 0 620 264"
        className="ms-result-svg"
        role="img"
        aria-label="2D HSQC cross-peaks"
      >
        {[0, 1, 2, 3, 4].map((i) => {
          const h = hMax - ((hMax - hMin) * i) / 4;
          const c = cMax - ((cMax - cMin) * i) / 4;
          return (
            <g key={i}>
              <line
                x1={x(h)}
                x2={x(h)}
                y1={24}
                y2={220}
                stroke="#e6ede1"
              />
              <line
                x1={64}
                x2={576}
                y1={y(c)}
                y2={y(c)}
                stroke="#e6ede1"
              />
              <text
                x={x(h)}
                y={238}
                textAnchor="middle"
                fill="#6c7f67"
                fontSize={10.5}
              >
                {h.toFixed(2)}
              </text>
              <text
                x={54}
                y={y(c) + 4}
                textAnchor="end"
                fill="#6c7f67"
                fontSize={10.5}
              >
                {c.toFixed(1)}
              </text>
            </g>
          );
        })}
        <text
          x={320}
          y={256}
          textAnchor="middle"
          fill="#556b53"
          fontSize={11}
        >
          ¹H 化学位移 / ppm
        </text>
        <text
          x={16}
          y={122}
          transform="rotate(-90 16 122)"
          textAnchor="middle"
          fill="#556b53"
          fontSize={11}
        >
          ¹³C 化学位移 / ppm
        </text>
        {measured.map(([c, h], i) => (
          <circle key={`m-${i}`} cx={x(h)} cy={y(c)} r={4} fill="#46755d" />
        ))}
        {predicted.map((pt, i) => (
          <circle
            key={`p-${i}`}
            cx={x(pt.ppm[1])}
            cy={y(pt.ppm[0])}
            r={5.8}
            fill="none"
            stroke="#c46b35"
            strokeWidth={1.9}
          />
        ))}
      </svg>
    </div>
  );
}

interface ResultProps {
  task?: string;
  result: Record<string, unknown>;
  onOpenMolecule: (smiles: string) => void;
}

function Unplottable({ result }: Pick<ResultProps, "result">) {
  return (
    <section className="ms-result-card" data-format="raw">
      <strong>此结果缺少绘图所需的数据</strong>
      <p>可下载原始数据核对。其他计算结果仍可查看。</p>
      <button type="button" className="text-button"
        onClick={() => downloadJson(result, "mindspec-raw-result.json")}>
        <DownloadSimpleIcon size={14} /> 下载 JSON
      </button>
    </section>
  );
}

// A single malformed worker response must not break the other cards or the saved conversation.
export class MindSpecResultCard extends Component<ResultProps> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidUpdate(previous: ResultProps) {
    if (this.state.failed && previous.result !== this.props.result) this.setState({ failed:false });
  }
  render() {
    return this.state.failed ? <Unplottable result={this.props.result} /> : <ResultContent {...this.props} />;
  }
}

function pair(value: unknown) {
  return Array.isArray(value) && value.length === 2 && value.every(Number.isFinite);
}

function ResultContent({task, result, onOpenMolecule}: ResultProps) {
  const value =
    result.result && typeof result.result === "object"
      ? (result.result as Record<string, unknown>)
      : result;

  // 1. RSI Physical Closed-Loop Verification
  if (typeof value.reward === "number" && value.sub_rewards) {
    const subs = value.sub_rewards as Record<string, number>;
    const passed = Boolean(value.passed);
    const diags = Array.isArray(value.diagnostics)
      ? value.diagnostics.map(String)
      : [];
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            {passed ? (
              <CheckCircleIcon size={17} color="#46755d" weight="fill" />
            ) : (
              <WarningCircleIcon size={17} color="#b86b2b" weight="fill" />
            )}
            <strong>RSI 物理闭环验证</strong>
            <span className={`ms-badge ${passed ? "pass" : "warn"}`}>
              Reward {value.reward.toFixed(3)} · {passed ? "PASS" : "REFINE"}
            </span>
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson(value, "mindspec-rsi-verify.json")}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        <div className="ms-rsi-bars">
          {[
            ["R1 分子式/有效结构", subs.R1_formula ?? 0],
            ["R2 ¹H 质子积分守恒", subs.R2_integral ?? 0],
            ["R3 正向模拟 MAE", subs.R3_spectral ?? 0],
          ].map(([label, score]) => {
            const pct = Math.round(Number(score) * 100);
            return (
              <div className="ms-rsi-row" key={String(label)}>
                <span>{label}</span>
                <div className="ms-rsi-track">
                  <div className="ms-rsi-fill" style={{ width: `${pct}%` }} />
                </div>
                <small>{pct}%</small>
              </div>
            );
          })}
        </div>
        {diags.length > 0 && (
          <ul className="ms-diag-list">
            {diags.map((d, i) => (
              <li key={i}>{d}</li>
            ))}
          </ul>
        )}
      </section>
    );
  }

  // 2. 1H / 13C Peak Spectrum (with integrals & multiplicities)
  const records = Array.isArray(value.records)
    ? (value.records as Record<string, unknown>[])
    : null;
  const firstRec = records?.[0];

  // The NMRGym output contains unassigned shifts. Never combine it with atom IDs or integrals from the main model.
  if (firstRec?.nucleus === "1H" && value.nmrgym && typeof value.nmrgym === "object") {
    const list = value.nmrgym as Record<string, unknown>;
    const shifts = list.prediction_ppm;
    if (!Array.isArray(shifts) || !shifts.length || shifts.some(v => !Number.isFinite(v))) {
      return <Unplottable result={result} />;
    }
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>¹H NMR · NMRGym 未指认峰表</strong>
            <span className="ms-badge">{shifts.length} 个预测峰位 · 保留重复峰</span>
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson({ ...list, smiles: firstRec.smiles, unit: "ppm" }, "mindspec-nmrgym-1H.json")}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        <NmrSvgPlot positions={shifts} label="¹H NMR · NMRGym 预测峰位" unit="ppm" reverse />
        <div className="ms-table-scroll">
          <table className="ms-data-table">
            <thead><tr><th>序号</th><th>预测 δ (ppm)</th></tr></thead>
            <tbody>
              {shifts.map((v, idx) => (
                <tr key={idx}><td>{idx + 1}</td><td><strong>{v.toFixed(3)}</strong></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    );
  }

  if (firstRec && Array.isArray(firstRec.peaks)) {
    const peaks = firstRec.peaks as PeakRow[];
    if (peaks.some(p => !Number.isFinite(p?.shift_ppm) || (p.atom_indices != null && !Array.isArray(p.atom_indices)))) {
      return <Unplottable result={result} />;
    }
    const nuc = String(firstRec.nucleus || task?.split(".").at(-1) || "");
    if (nuc !== "1H" && nuc !== "13C") return <Unplottable result={result} />;
    const is1H = nuc === "1H";
    const shifts = peaks.map((p) => Number(p.shift_ppm));
    const integrals = peaks.map((p) =>
      Number(p.integral ?? p.atom_count ?? p.atom_indices?.length ?? 1),
    );
    const mults = peaks.map((p) => p.multiplicity || "");
    const total =
      typeof firstRec.total_protons === "number"
        ? firstRec.total_protons
        : integrals.reduce((a, b) => a + b, 0);

    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>
              {is1H ? "¹H NMR 氢谱与质子积分" : "¹³C NMR 碳谱化学位移"}
            </strong>
            <span className="ms-badge">
              {is1H
                ? `总计 ${total}H · ${peaks.length} 组信号`
                : `${peaks.length} 组碳信号`}
            </span>
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson(value, `mindspec-nmr-${nuc}.json`)}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        <NmrSvgPlot
          positions={shifts}
          integrals={integrals}
          multiplicities={mults}
          label={is1H ? "¹H NMR · 洛伦兹展宽 + 积分曲线" : "¹³C NMR · 化学位移"}
          unit="ppm"
          reverse
          is1H={is1H}
        />
        <div className="ms-table-scroll">
          <table className="ms-data-table">
            <thead>
              <tr>
                <th>预测 δ (ppm)</th>
                <th>{is1H ? "质子积分" : "等价碳数"}</th>
                <th>{is1H ? "裂分" : "类型"}</th>
                <th>原子编号 (0-based)</th>
              </tr>
            </thead>
            <tbody>
              {peaks.slice(0, 24).map((p, idx) => (
                <tr key={idx}>
                  <td>
                    <strong>{Number(p.shift_ppm).toFixed(is1H ? 3 : 2)}</strong>
                  </td>
                  <td>
                    {is1H
                      ? p.integral_label || `${integrals[idx]}H`
                      : integrals[idx]}
                  </td>
                  <td>{p.multiplicity || "—"}</td>
                  <td>
                    <code>{(p.atom_indices || []).join(", ")}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    );
  }

  // 3. Heteronuclear solution shifts (19F, 31P, 11B, 29Si)
  if (firstRec && Array.isArray(firstRec.environments)) {
    const envs = firstRec.environments as EnvRow[];
    if (envs.some(e => !Number.isFinite(e?.prediction_ppm) || !Array.isArray(e.atom_indices))) {
      return <Unplottable result={result} />;
    }
    const nuc = String(firstRec.nucleus || "NMR");
    const solvent = String(firstRec.solvent || "未指定溶剂");
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>{nuc} 溶液化学位移预测</strong>
            <span className="ms-badge">{solvent}</span>
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson(value, `mindspec-nmr-${nuc}.json`)}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        <NmrSvgPlot
          positions={envs.map((e) => Number(e.prediction_ppm))}
          label={`${nuc} NMR`}
          unit="ppm"
          reverse
        />
        <div className="ms-table-scroll">
          <table className="ms-data-table">
            <thead>
              <tr>
                <th>预测 δ (ppm)</th>
                <th>等价原子编号 (0-based)</th>
              </tr>
            </thead>
            <tbody>
              {envs.map((e, i) => (
                <tr key={i}>
                  <td>
                    <strong>{Number(e.prediction_ppm).toFixed(3)}</strong>
                  </td>
                  <td>
                    <code>{e.atom_indices.join(", ")}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    );
  }

  // 4. 2D HSQC
  if (Array.isArray(value.hsqc_predicted)) {
    const measured = Array.isArray(value.hsqc_measured)
      ? (value.hsqc_measured as [number, number][])
      : [];
    const predicted = value.hsqc_predicted as HsqcPredicted[];
    const assignments = Array.isArray(value.hsqc_assignments)
      ? (value.hsqc_assignments as HsqcAssignment[])
      : [];
    if (measured.some(p => !pair(p)) || predicted.some(p => !pair(p?.ppm)) ||
        assignments.some(p => !pair(p?.measured_ppm) || !pair(p?.predicted_ppm))) {
      return <Unplottable result={result} />;
    }
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>
              {measured.length ? "2D HSQC 实测峰位指认" : "2D HSQC 交叉峰预测"}
            </strong>
            <span className="ms-badge">
              {predicted.length} 组 C–H 交叉峰
            </span>
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson(value, "mindspec-hsqc.json")}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        <HsqcSvgPlot measured={measured} predicted={predicted} />
        <div className="ms-table-scroll">
          {assignments.length > 0 ? (
            <table className="ms-data-table">
              <thead>
                <tr>
                  <th>峰号</th>
                  <th>C 原子编号</th>
                  <th>实测 ¹³C / ¹H (ppm)</th>
                  <th>预测 ¹³C / ¹H (ppm)</th>
                </tr>
              </thead>
              <tbody>
                {assignments.map((row, idx) => (
                  <tr key={idx}>
                    <td>#{row.peak_index + 1}</td>
                    <td>
                      <code>C{row.carbon_atom_index}</code>
                    </td>
                    <td>
                      {row.measured_ppm[0].toFixed(2)} /{" "}
                      {row.measured_ppm[1].toFixed(3)}
                    </td>
                    <td>
                      {row.predicted_ppm[0].toFixed(2)} /{" "}
                      {row.predicted_ppm[1].toFixed(3)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="ms-data-table">
              <thead>
                <tr>
                  <th>C 原子编号 (0-based)</th>
                  <th>预测 ¹³C (ppm)</th>
                  <th>预测 ¹H (ppm)</th>
                </tr>
              </thead>
              <tbody>
                {predicted.map((pt, idx) => (
                  <tr key={idx}>
                    <td>
                      <code>C{pt.carbon_atom_index}</code>
                    </td>
                    <td>{pt.ppm[0].toFixed(2)}</td>
                    <td>{pt.ppm[1].toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>
    );
  }

  // 5. Peak-to-Atom Assignment
  const assignObj =
    value.assignment && typeof value.assignment === "object"
      ? (value.assignment as Record<string, unknown>)
      : value;
  if (Array.isArray(assignObj.assignments)) {
    const rows = assignObj.assignments as AssignmentRow[];
    if (rows.some(r => !Number.isFinite(r?.observed_ppm) || !Number.isFinite(r.predicted_ppm) ||
        !Number.isFinite(r.absolute_error_ppm) || !Array.isArray(r.atom_indices))) {
      return <Unplottable result={result} />;
    }
    const symbol = assignObj.nucleus ?? assignObj.symbol ?? value.nucleus;
    const nucleus = symbol === "1H" || symbol === "H" ? "¹H" :
      symbol === "13C" || symbol === "C" ? "¹³C" : "";
    const missing = Array.isArray(assignObj.unmatched_peak_indices)
      ? assignObj.unmatched_peak_indices.filter(i => Number.isInteger(i) && i >= 0)
      : [];
    const unmatchedPpm = Array.isArray(assignObj.unmatched_ppm) &&
      assignObj.unmatched_ppm.length === missing.length &&
      assignObj.unmatched_ppm.every(Number.isFinite) ? assignObj.unmatched_ppm : [];
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>{nucleus && nucleus + " "}峰位原子指认</strong>
            <span className={missing.length ? "ms-badge warn" : "ms-badge"}>
              已匹配 {rows.length}/{rows.length + missing.length}
            </span>
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson(value, `mindspec-assignment${nucleus ? "-" + nucleus : ""}.json`)}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        {missing.length > 0 && (
          <p className="ms-assignment-note">
            未匹配 {missing.length} 个峰，{unmatchedPpm.length
              ? `位移为 ${unmatchedPpm.join("、")} ppm`
              : `对应输入峰表的第 ${missing.map(i => i + 1).join("、")} 项`}。
          </p>
        )}
        <div className="ms-table-scroll">
          <table className="ms-data-table">
            <thead>
              <tr>
                <th>输入 δ (ppm)</th>
                <th>预测 δ (ppm)</th>
                <th>误差 |Δδ|</th>
                <th>归属原子编号</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, idx) => (
                <tr key={idx}>
                  <td>
                    <strong>{Number(r.observed_ppm).toFixed(3)}</strong>
                  </td>
                  <td>{Number(r.predicted_ppm).toFixed(3)}</td>
                  <td>{Number(r.absolute_error_ppm).toFixed(3)} ppm</td>
                  <td>
                    <code>{(r.atom_indices || []).join(", ")}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    );
  }

  // 6. Continuous IR & Raman (reuses Luyifei's Recharts zoomable SpectrumChart!)
  const spectra = resultSpectra(value);
  if (spectra.length > 0) {
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>理论振动光谱预测（IR / Raman）</strong>
            {value.coordinate_method === "XYZ · uploaded conformer" &&
              <span className="ms-badge">上传的 XYZ 构象</span>}
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson(value, "mindspec-ir-raman.json")}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        <div className="ms-spectra-stack">
          {spectra.map((sp) => (
            <SpectrumChart key={sp.id} spectrum={sp} />
          ))}
        </div>
      </section>
    );
  }

  // 7. MS/MS Forward Prediction (GLACIER / ICEBERG)
  if (Array.isArray(value.predicted_peaks)) {
    const peaks = value.predicted_peaks as [number, number][];
    if (peaks.some(p => !pair(p))) return <Unplottable result={result} />;
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>
              {String(value.model || "MS/MS").toUpperCase()} 串联质谱预测
            </strong>
            <span className="ms-badge">
              {[
                value.instrument,
                value.adduct,
                value.collision_energy != null
                  ? `${value.collision_energy} eV`
                  : null,
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson(value, "mindspec-msms.json")}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        <NmrSvgPlot
          positions={peaks.map((p) => Number(p[0]))}
          integrals={peaks.map((p) => Number(p[1]))}
          label="MS/MS 预测碎片谱"
          unit="m/z"
          reverse={false}
        />
      </section>
    );
  }

  // 8. HOMO-LUMO gap
  if (typeof value.gap_ev === "number") {
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>HOMO–LUMO 能隙预测</strong>
          </div>
        </div>
        <div className="gap-result">
          <span>HOMO–LUMO Gap</span>
          <p>
            {value.gap_ev.toFixed(4)} <small>eV</small>
          </p>
        </div>
      </section>
    );
  }

  // 9. Cross-solvent transfer
  if (typeof value.predicted_target_ppm === "number") {
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>跨溶剂化学位移迁移</strong>
            <span className="ms-badge">
              {[value.nucleus, value.source_solvent, "→", value.target_solvent]
                .filter(Boolean)
                .join(" ")}
            </span>
          </div>
        </div>
        <div className="gap-result">
          <span>目标溶剂估计位移</span>
          <p>
            {value.predicted_target_ppm.toFixed(3)} <small>ppm</small>
          </p>
          {typeof value.predicted_delta_ppm === "number" && (
            <span>
              位移偏移量 Δδ = {value.predicted_delta_ppm >= 0 ? "+" : ""}
              {value.predicted_delta_ppm.toFixed(3)} ppm
            </span>
          )}
        </div>
      </section>
    );
  }

  // 10. Candidate structures (retrieval / generation / reranking)
  const ranked = [value.top_k, value.rankings, firstRec?.rankings, firstRec?.top_k]
    .find(rows => Array.isArray(rows) && rows.some(item => item?.smiles || item?.canonical_smiles ||
      item?.reference_smiles || Number.isInteger(item?.candidate_index)));
  const candidates = ranked || [value.candidates, firstRec?.candidates].find(rows => Array.isArray(rows) && rows.length);
  if (Array.isArray(candidates) && candidates.length > 0) {
    return (
      <section className="ms-result-card">
        <div className="ms-result-head">
          <div className="ms-result-title">
            <FlaskIcon size={16} />
            <strong>{task?.endsWith(".m2s") ? "候选参考谱图" : "候选分子结构"}</strong>
            <span className="ms-badge">{candidates.length > 10 ? "前 10 / " : ""}{candidates.length} 项</span>
          </div>
          <button
            type="button"
            className="text-button"
            onClick={() => downloadJson(value, "mindspec-candidates.json")}
          >
            <DownloadSimpleIcon size={14} /> JSON
          </button>
        </div>
        <div className="candidate-list">
          {candidates.slice(0, 10).map((raw, i) => {
            const item = raw && typeof raw === "object" ? raw : {};
            const structure = typeof raw === "string" ? raw : item.smiles ?? item.canonical_smiles ?? item.reference_smiles;
            const smi = typeof structure === "string" ? structure.trim() : "";
            const label = smi || (Number.isInteger(item.candidate_index) ? "候选 " + (item.candidate_index + 1) : "缺少结构");
            const score =
              typeof item.similarity === "number"
                ? `相似度 ${item.similarity.toFixed(4)}`
                : typeof item.score === "number"
                  ? `评分 ${item.score.toFixed(4)}`
                  : "";
            return (
              <div className="candidate" key={i}>
                <span className="candidate-rank">
                  {String(item.rank ?? i + 1).padStart(2, "0")}
                </span>
                <div>
                  <code>{label}</code>
                  {item.valid === false && <span>未通过结构校验</span>}
                  {score && <span>{score}</span>}
                </div>
                {smi && item.valid !== false && (
                  <button
                    type="button"
                    className="icon-button"
                    title="在分子编辑器中打开"
                    aria-label={`在分子编辑器中打开候选 ${i + 1}`}
                    onClick={() => onOpenMolecule(smi)}
                  >
                    <ArrowUpRightIcon size={17} />
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </section>
    );
  }

  const label = task || String(result.task || value.task || "");
  const preview = JSON.stringify(value, null, 2);
  return (
    <section className="ms-result-card">
      <div className="ms-result-head">
        <div className="ms-result-title">
          <FlaskIcon size={16} />
          <strong>{label ? formatToolName(label) : "工具结果"}</strong>
        </div>
        <button type="button" className="text-button"
          onClick={() => downloadJson(result, "mindspec-result.json")}>
          <DownloadSimpleIcon size={14} /> JSON
        </button>
      </div>
      <details className="tool-data">
        <summary>{preview.length > 4000 ? "查看部分数据，完整结果请下载 JSON" : "查看结果数据"}</summary>
        <pre style={{ maxHeight: 320, overflow: "auto" }}>{preview.slice(0, 4000)}</pre>
      </details>
    </section>
  );
}
