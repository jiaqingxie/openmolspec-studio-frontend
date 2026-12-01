(() => {
  const PRESETS = [
    {
      key: "aspirin_pass",
      zh: "阿司匹林 · ¹H+¹³C 闭环",
      en: "Aspirin · ¹H+¹³C Match",
      smiles: "CC(=O)Oc1ccccc1C(=O)O",
      formula: "C9H8O4",
      protons: "8",
      peaks1h: "2.30, 7.17, 7.26, 7.33, 7.97, 12.83",
      peaks13c: "21.0, 122.2, 123.9, 126.2, 132.5, 134.9, 151.3, 169.8, 170.2",
    },
    {
      key: "terephthalic_pass",
      zh: "对苯二甲酸 · ¹³C/¹H 核验",
      en: "Terephthalic Acid · ¹³C/¹H",
      smiles: "O=C(O)c1ccc(C(=O)O)cc1",
      formula: "C8H6O4",
      protons: "6",
      peaks1h: "8.05, 13.28",
      peaks13c: "129.5, 134.5, 166.7",
    },
    {
      key: "ibuprofen_pass",
      zh: "布洛芬 · 氢谱核验",
      en: "Ibuprofen · ¹H Check",
      smiles: "CC(C)Cc1ccc(cc1)C(C)C(=O)O",
      formula: "C13H18O2",
      protons: "18",
      peaks1h: "0.90, 1.50, 1.85, 2.45, 3.71, 7.10, 7.22, 11.4",
      peaks13c: "",
    },
    {
      key: "mismatch_demo",
      zh: "错配对照（乙醇 vs 阿司匹林谱）",
      en: "Mismatch Control (Ethanol vs Aspirin)",
      smiles: "CCO",
      formula: "C9H8O4",
      protons: "8",
      peaks1h: "2.30, 7.17, 7.26, 7.33, 7.97, 12.83",
      peaks13c: "122.2, 132.5, 169.8",
    },
  ];

  function isZh() {
    return (document.documentElement.lang || "").toLowerCase().startsWith("zh");
  }

  async function resolveApiBase() {
    try {
      const resp = await fetch("assets/service-config.json?v=" + Date.now(), { cache: "no-store" });
      if (resp.ok) {
        const cfg = await resp.json();
        return (cfg.api_base || cfg.service_url || "").replace(/\/+$/, "");
      }
    } catch (_) {}
    return "";
  }

  function renderResult(outEl, data) {
    const zh = isZh();
    const reward = typeof data.reward === "number" ? data.reward : 0;
    const passed = !!data.passed;
    const subs = data.sub_rewards || {};
    const r1 = Math.round((subs.R1_formula || 0) * 100);
    const r2 = Math.round((subs.R2_integral || 0) * 100);
    const r3 = Math.round((subs.R3_spectral || 0) * 100);
    const diags = Array.isArray(data.diagnostics) ? data.diagnostics : [];

    outEl.innerHTML = `
      <div class="rsi-score-head">
        <div>
          <div style="font-size:11px;color:#94a3b8;text-transform:uppercase;letter-spacing:.08em;">${zh ? "综合可验证奖励 (Reward)" : "Composite Verifiable Reward"}</div>
          <div class="rsi-score-val">${reward.toFixed(3)}</div>
        </div>
        <span class="${passed ? "rsi-badge-pass" : "rsi-badge-fail"}">
          ${passed ? (zh ? "PASS · 写入高置信轨迹" : "PASS · VERIFIED TRACE") : (zh ? "REFINE · 触发智能体修正" : "REFINE · NEEDS CORRECTION")}
        </span>
      </div>
      <div class="rsi-bars">
        <div class="rsi-bar-row"><span>R1 ${zh ? "分子式/结构" : "Formula"}</span><div class="rsi-bar-track"><div class="rsi-bar-fill" style="width:${r1}%"></div></div><span>${r1}%</span></div>
        <div class="rsi-bar-row"><span>R2 ${zh ? "¹H 积分守恒" : "¹H Integral"}</span><div class="rsi-bar-track"><div class="rsi-bar-fill" style="width:${r2}%"></div></div><span>${r2}%</span></div>
        <div class="rsi-bar-row"><span>R3 ${zh ? "正向模拟 MAE" : "Forward MAE"}</span><div class="rsi-bar-track"><div class="rsi-bar-fill" style="width:${r3}%"></div></div><span>${r3}%</span></div>
      </div>
      <ul class="rsi-diag-list">${diags.map((d) => `<li>${String(d).replace(/</g, "&lt;")}</li>`).join("")}</ul>
    `;
  }

  async function init() {
    const root = document.getElementById("rsi-live-widget");
    if (!root) return;
    const apiBase = await resolveApiBase();

    const zh = isZh();
    root.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;">
        <h3 style="margin:0;font-size:18px;font-weight:700;color:#0f172a;">${zh ? "在线体验 RSI 物理闭环验证器" : "Live RSI Closed-Loop Verifier"}</h3>
        <span style="font:600 11px/1 ui-monospace,monospace;color:#0d9488;background:#f0fdfa;border:1px solid #99f6e4;padding:5px 10px;border-radius:999px;">nmr.verify.closed_loop</span>
      </div>
      <div class="ms-quick-chips" id="rsi-preset-chips"></div>
      <div class="rsi-field">
        <label for="rsi-smiles">${zh ? "候选分子（SMILES 或中英文名称）" : "Candidate Structure (SMILES or Name)"}</label>
        <input id="rsi-smiles" type="text" value="${PRESETS[0].smiles}" placeholder="e.g. CC(=O)Oc1ccccc1C(=O)O">
      </div>
      <div class="rsi-form-row">
        <div class="rsi-field">
          <label for="rsi-formula">${zh ? "目标分子式（可选）" : "Target Formula (optional)"}</label>
          <input id="rsi-formula" type="text" value="${PRESETS[0].formula}" placeholder="C9H8O4">
        </div>
        <div class="rsi-field">
          <label for="rsi-protons">${zh ? "目标 ¹H 总积分（质子数）" : "Target ¹H Total Protons"}</label>
          <input id="rsi-protons" type="number" value="${PRESETS[0].protons}" placeholder="8">
        </div>
      </div>
      <div class="rsi-field">
        <label for="rsi-peaks1h">${zh ? "实测 ¹H 化学位移峰列表 (ppm)" : "Measured ¹H Shifts (ppm)"}</label>
        <input id="rsi-peaks1h" type="text" value="${PRESETS[0].peaks1h}" placeholder="2.30, 7.17, 7.26, 7.33, 7.97, 12.83">
      </div>
      <div class="rsi-field">
        <label for="rsi-peaks13c">${zh ? "实测 ¹³C 化学位移峰列表 (ppm，可选)" : "Measured ¹³C Shifts (ppm, optional)"}</label>
        <input id="rsi-peaks13c" type="text" value="${PRESETS[0].peaks13c}" placeholder="21.0, 122.2, 132.5, 169.8">
      </div>
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
        <button id="rsi-run-btn" type="button" class="button-primary">${zh ? "运行 RSI 闭环打分" : "Run Closed-Loop Verification"}</button>
        <span id="rsi-run-meta" style="font-size:12px;color:#64748b;"></span>
      </div>
      <div id="rsi-output" class="rsi-output">
        <div style="font-size:13px;color:#94a3b8;">${zh ? "点击上方按钮或切换预设样本，实时调用后端正向 ¹H / ¹³C 模型完成物理闭环评分。" : "Click verify or choose a preset to score structure, ¹H integrals, and round-trip ¹H/¹³C MAE live."}</div>
      </div>
    `;

    const chipsEl = document.getElementById("rsi-preset-chips");
    const smilesEl = document.getElementById("rsi-smiles");
    const formulaEl = document.getElementById("rsi-formula");
    const protonsEl = document.getElementById("rsi-protons");
    const peaksEl = document.getElementById("rsi-peaks1h");
    const peaks13cEl = document.getElementById("rsi-peaks13c");
    const btnEl = document.getElementById("rsi-run-btn");
    const metaEl = document.getElementById("rsi-run-meta");
    const outEl = document.getElementById("rsi-output");

    PRESETS.forEach((p) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "ms-chip";
      b.textContent = isZh() ? p.zh : p.en;
      b.addEventListener("click", () => {
        smilesEl.value = p.smiles;
        formulaEl.value = p.formula;
        protonsEl.value = p.protons;
        peaksEl.value = p.peaks1h;
        peaks13cEl.value = p.peaks13c || "";
        runVerify();
      });
      chipsEl.appendChild(b);
    });

    async function refreshTelemetry() {
      if (!apiBase) return;
      try {
        const res = await fetch(apiBase + "/api/rsi/status");
        if (!res.ok) return;
        const st = await res.json();
        const cEl = document.getElementById("rsi-kpi-count");
        const mEl = document.getElementById("rsi-kpi-reward");
        const rEl = document.getElementById("rsi-kpi-runs");
        if (cEl) cEl.textContent = String(st.closed_loop_verifications ?? 0);
        if (mEl) mEl.textContent = st.mean_reward != null ? Number(st.mean_reward).toFixed(3) : "—";
        if (rEl) rEl.textContent = String(st.online_runs_completed ?? 0);
      } catch (_) {}
    }

    async function runVerify() {
      if (!apiBase) {
        metaEl.textContent = isZh() ? "未检测到在线服务地址" : "Service URL unavailable";
        return;
      }
      btnEl.disabled = true;
      metaEl.textContent = isZh() ? "正在执行物理与正向模拟验证…" : "Running physical & spectral verification…";
      const t0 = performance.now();
      try {
        const inputs = { smiles: smilesEl.value.trim() };
        if (formulaEl.value.trim()) inputs.target_formula = formulaEl.value.trim();
        if (protonsEl.value.trim()) inputs.target_protons = Number(protonsEl.value.trim());
        if (peaksEl.value.trim()) inputs.target_1h = peaksEl.value.trim();
        if (peaks13cEl && peaks13cEl.value.trim()) inputs.target_13c = peaks13cEl.value.trim();

        const subResp = await fetch(apiBase + "/api/runs", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: "tool", task: "nmr.verify.closed_loop", inputs }),
        });
        const sub = await subResp.json();
        if (!subResp.ok) throw new Error(sub.error || "Request rejected");

        for (let i = 0; i < 40; i++) {
          await new Promise((r) => setTimeout(r, i < 4 ? 200 : 350));
          const poll = await (await fetch(apiBase + "/api/runs/" + sub.id)).json();
          if (poll.status === "completed") {
            const ms = Math.round(performance.now() - t0);
            metaEl.textContent = (isZh() ? "闭环耗时 " : "Verified in ") + ms + " ms";
            renderResult(outEl, poll.result || {});
            refreshTelemetry();
            return;
          }
          if (poll.status === "failed") {
            throw new Error(poll.error || "Verification failed");
          }
        }
        throw new Error("Verification timed out");
      } catch (err) {
        metaEl.textContent = String(err.message || err);
      } finally {
        btnEl.disabled = false;
      }
    }

    btnEl.addEventListener("click", runVerify);
    refreshTelemetry();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
