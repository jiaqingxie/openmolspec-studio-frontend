/* MindSpec · 书生·析微 — Animated Signal-Flow Principle Diagrams (Agent Harness + Spectroscopy RSI) */
(() => {
  'use strict';

  const isZh = () => (document.documentElement.lang || '').toLowerCase().startsWith('zh');

  // ==================== 1. LIVE AGENT HARNESS FLOW GRAPH ====================
  function renderHarnessDiagram() {
    const host = document.getElementById('ms-harness-flow-mount');
    if (!host) return;
    const zh = isZh();
    host.innerHTML = `
      <div class="ms-flow-card">
        <div class="ms-flow-head">
          <div>
            <span class="ms-flow-eyebrow">MINDSPEC AGENT HARNESS · LIVE EXECUTION GRAPH</span>
            <h4>${zh ? '智能体 Harness 实时调用路径图' : 'Live Agent Harness Signal-Flow Graph'}</h4>
          </div>
          <span id="ms-hf-live-state" class="ms-flow-pill">${zh ? '待命 · 发送提问即点亮真实路径' : 'Idle · Lights up live during runs'}</span>
        </div>
        <svg id="ms-harness-flow-svg" class="ms-flow-svg" viewBox="0 0 980 185" role="img" aria-label="Agent Harness flow diagram">
          <defs>
            <marker id="ms-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#94a3b8"/>
            </marker>
            <marker id="ms-arr-on" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 10 5 L 0 9 z" fill="#14b8a6"/>
            </marker>
            <linearGradient id="ms-pulse-grad" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stop-color="#14b8a6"/>
              <stop offset="100%" stop-color="#3b82f6"/>
            </linearGradient>
          </defs>

          <!-- Main horizontal backbone edges -->
          <path id="hf-e-01" class="hf-edge" d="M 134 78 L 178 78" marker-end="url(#ms-arr)"/>
          <path id="hf-e-12" class="hf-edge" d="M 332 78 L 376 78" marker-end="url(#ms-arr)"/>
          <path id="hf-e-23" class="hf-edge" d="M 530 78 L 574 78" marker-end="url(#ms-arr)"/>
          <path id="hf-e-34" class="hf-edge" d="M 766 78 L 810 78" marker-end="url(#ms-arr)"/>
          <!-- General QA bypass arc (Step 2 -> Step 4 directly) -->
          <path id="hf-e-qa" class="hf-edge hf-edge-dashed" d="M 453 42 C 510 8, 760 8, 868 42" marker-end="url(#ms-arr)"/>
          <text x="660" y="19" text-anchor="middle" class="hf-edge-lbl">${zh ? '通用化学问答直通路径' : 'General Chemistry Direct Path'}</text>

          <!-- Animated flowing signal dots -->
          <circle r="3.5" fill="#14b8a6" class="hf-dot">
            <animateMotion dur="3.4s" repeatCount="indefinite" path="M 134 78 L 810 78"/>
          </circle>

          <!-- Node 0: User Input -->
          <g id="hf-n-input" class="hf-node">
            <rect x="14" y="42" width="120" height="72" rx="12"/>
            <text x="74" y="69" text-anchor="middle" class="hf-n-kicker">INPUT</text>
            <text x="74" y="90" text-anchor="middle" class="hf-n-title">${zh ? '用户提问' : 'User Query'}</text>
            <text x="74" y="105" text-anchor="middle" class="hf-n-sub">${zh ? '中文 / SMILES / 峰表' : 'Name / SMILES / Peaks'}</text>
          </g>

          <!-- Node 1: Entity & Spectrum Recognition -->
          <g id="hf-n-parse" class="hf-node">
            <rect x="178" y="42" width="154" height="72" rx="12"/>
            <text x="255" y="66" text-anchor="middle" class="hf-n-kicker">STEP 01</text>
            <text x="255" y="87" text-anchor="middle" class="hf-n-title">${zh ? '分子与谱图识别' : 'Input Recognition'}</text>
            <text id="hf-sub-1" x="255" y="104" text-anchor="middle" class="hf-n-sub">${zh ? '边界校验 + PubChem' : 'RDKit + PubChem'}</text>
          </g>

          <!-- Node 2: Task Recognition & Routing -->
          <g id="hf-n-plan" class="hf-node">
            <rect x="376" y="42" width="154" height="72" rx="12"/>
            <text x="453" y="66" text-anchor="middle" class="hf-n-kicker">STEP 02</text>
            <text x="453" y="87" text-anchor="middle" class="hf-n-title">${zh ? '任务识别与路由' : 'Task Planning'}</text>
            <text id="hf-sub-2" x="453" y="104" text-anchor="middle" class="hf-n-sub">${zh ? '多任务 / 解谱 / 通用问答' : 'Multi-task / Retrieval / QA'}</text>
          </g>

          <!-- Node 3: MCP Tool Cluster -->
          <g id="hf-n-mcp" class="hf-node">
            <rect x="574" y="34" width="192" height="88" rx="12"/>
            <text x="670" y="56" text-anchor="middle" class="hf-n-kicker">STEP 03 · MCP STDIO</text>
            <text x="670" y="76" text-anchor="middle" class="hf-n-title">${zh ? '常驻谱学工具集群' : 'Warm MCP Tool Pool'}</text>
            <text id="hf-sub-3" x="670" y="94" text-anchor="middle" class="hf-n-sub">¹H+积分 · ¹³C · ³¹P/¹⁹F · HSQC</text>
            <text x="670" y="110" text-anchor="middle" class="hf-n-sub">${zh ? '检索解谱 · RSI 物理打分' : 'Retrieval · RSI Verifier'}</text>
          </g>

          <!-- Node 4: DeepSeek Streaming + Human Output -->
          <g id="hf-n-llm" class="hf-node">
            <rect x="810" y="42" width="156" height="72" rx="12"/>
            <text x="888" y="66" text-anchor="middle" class="hf-n-kicker">STEP 04 · SSE STREAM</text>
            <text x="888" y="87" text-anchor="middle" class="hf-n-title">${zh ? '实时推理与人话解读' : 'Streaming Synthesis'}</text>
            <text id="hf-sub-4" x="888" y="104" text-anchor="middle" class="hf-n-sub">${zh ? 'DeepSeek + 交互谱图' : 'DeepSeek + Live Plots'}</text>
          </g>

          <!-- Live Tool Chip Trail along bottom -->
          <g transform="translate(14, 144)">
            <rect x="0" y="0" width="952" height="30" rx="8" fill="#f8fafc" stroke="rgba(12,18,32,0.08)"/>
            <text id="hf-trail-text" x="14" y="19" class="hf-trail">${zh ? '调用轨迹：等待提问…（支持同时执行多个谱学工具并实时高亮经过节点）' : 'Execution trail: idle… (highlights every traversed node & MCP tool in real time)'}</text>
          </g>
        </svg>
      </div>
    `;
  }

  function updateHarnessFlow(detail) {
    const svg = document.getElementById('ms-harness-flow-svg');
    if (!svg || !detail) return;
    const zh = isZh();
    const setCls = (id, cls, on) => {
      const n = document.getElementById(id);
      if (n) n.classList.toggle(cls, !!on);
    };
    const setTxt = (id, text) => {
      const n = document.getElementById(id);
      if (n && text) n.textContent = text;
    };

    const { phase, stages = [], tools = [], streaming = false, done = false, model = '' } = detail;
    const s1 = stages.find(s => s.step === 1);
    const s2 = stages.find(s => s.step === 2);
    const hasTools = tools.length > 0;
    const isGeneral = s2 && s2.mode === 'general_qa' && !hasTools;

    setCls('hf-n-input', 'is-active', true);
    setCls('hf-e-01', 'is-active', true);
    setCls('hf-n-parse', 'is-active', !!s1 || phase !== 'idle');
    setCls('hf-e-12', 'is-active', !!s2);
    setCls('hf-n-plan', 'is-active', !!s2);
    setCls('hf-e-23', 'is-active', hasTools);
    setCls('hf-n-mcp', 'is-active', hasTools);
    setCls('hf-e-34', 'is-active', hasTools && (done || streaming));
    setCls('hf-e-qa', 'is-active', isGeneral);
    setCls('hf-n-llm', 'is-active', streaming || done);
    setCls('hf-n-llm', 'is-pulse', streaming && !done);

    if (s1?.summary) setTxt('hf-sub-1', s1.summary.slice(0, 26));
    if (s2?.tasks?.length) setTxt('hf-sub-2', s2.tasks.join(' + ').slice(0, 26));
    else if (s2?.mode === 'general_qa') setTxt('hf-sub-2', zh ? '通用化学问答' : 'General Chemistry QA');
    if (hasTools) setTxt('hf-sub-3', tools.map(t => `${t.name}${t.ms != null ? ' ' + t.ms + 'ms' : ''}`).join(' · ').slice(0, 32));
    if (model) setTxt('hf-sub-4', model.slice(0, 24));

    const pill = document.getElementById('ms-hf-live-state');
    if (pill) {
      pill.textContent = done
        ? (zh ? '✓ 已完成本次闭环调用' : '✓ Run completed')
        : (zh ? '● 实时执行中…' : '● Running live…');
      pill.classList.toggle('is-live', !done);
    }

    const trailParts = [zh ? '用户输入' : 'Input'];
    if (s1?.summary) trailParts.push(`① ${s1.summary}`);
    if (s2?.tasks?.length) trailParts.push(`② [${s2.tasks.join(', ')}]`);
    else if (s2) trailParts.push(`② ${s2.mode}`);
    if (hasTools) trailParts.push(`③ MCP(${tools.map(t => t.name).join(' → ')})`);
    if (done || streaming) trailParts.push(`④ ${model || 'Output'}`);
    setTxt('hf-trail-text', (zh ? '实时轨迹：' : 'Live trail: ') + trailParts.join('  →  '));
  }

  // ==================== 2. SPECTROSCOPY RSI PRINCIPLE DIAGRAM + REAL ASCEND 910B2 EXPERIMENT ====================
  async function renderRsiDiagramAndExperiment() {
    const diagHost = document.getElementById('ms-rsi-flow-mount');
    const expHost = document.getElementById('ms-rsi-experiment-mount');
    const zh = isZh();

    if (diagHost) {
      diagHost.innerHTML = `
        <div class="ms-flow-card ms-flow-dark">
          <div class="ms-flow-head">
            <div>
              <span class="ms-flow-eyebrow">SPECTROSCOPY RSI · CLOSED-LOOP PRINCIPLE</span>
              <h4>${zh ? '书生·析微 谱学递归自进化（RSI）闭环原理图' : 'MindSpec Spectroscopy RSI Closed-Loop Architecture'}</h4>
            </div>
            <span class="ms-flow-pill is-live">${zh ? '华为昇腾 910B2 · 实测验证通过' : 'Ascend 910B2 · Verified'}</span>
          </div>
          <svg class="ms-flow-svg" viewBox="0 0 980 250" role="img" aria-label="Spectroscopy RSI principle diagram">
            <defs>
              <marker id="rsi-arr-teal" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#2dd4bf"/>
              </marker>
              <marker id="rsi-arr-amber" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#fbbf24"/>
              </marker>
            </defs>

            <!-- Forward main loop -->
            <path class="rsi-edge-teal" d="M 186 78 L 232 78" marker-end="url(#rsi-arr-teal)"/>
            <path class="rsi-edge-teal" d="M 412 78 L 458 78" marker-end="url(#rsi-arr-teal)"/>
            <path class="rsi-edge-teal" d="M 678 78 L 728 78" marker-end="url(#rsi-arr-teal)"/>

            <!-- Amber self-correction loop (Reward < 0.78) -->
            <path class="rsi-edge-amber" d="M 568 40 C 568 18, 102 18, 102 40" marker-end="url(#rsi-arr-amber)"/>
            <text x="335" y="13" text-anchor="middle" fill="#fcd34d" font-size="11" font-weight="600">${zh ? 'Reward < 0.78：返回残差诊断（峰位误差 / 积分不守恒）→ 智能体定向自修正' : 'Reward < 0.78: Spectral residual diagnostics → Next-turn self-correction'}</text>

            <!-- Lower flywheel: Verified Store -> Ascend 910B2 Finetune -> Gate -> Hot Reload -->
            <path class="rsi-edge-teal" d="M 842 118 L 842 154 L 724 154" marker-end="url(#rsi-arr-teal)"/>
            <path class="rsi-edge-teal" d="M 502 186 L 444 186" marker-end="url(#rsi-arr-teal)"/>
            <path class="rsi-edge-teal" d="M 224 186 L 102 186 L 102 122" marker-end="url(#rsi-arr-teal)"/>

            <!-- Animated pulses -->
            <circle r="4" fill="#5eead4">
              <animateMotion dur="5.2s" repeatCount="indefinite" path="M 102 78 L 842 78 L 842 186 L 102 186 Z"/>
            </circle>
            <circle r="3.5" fill="#fbbf24">
              <animateMotion dur="3.6s" repeatCount="indefinite" path="M 568 40 C 568 18, 102 18, 102 40"/>
            </circle>

            <!-- Top Row Nodes -->
            <g class="rsi-node">
              <rect x="18" y="40" width="168" height="76" rx="12"/>
              <text x="102" y="63" text-anchor="middle" class="rsi-k">01 HYPOTHESIZE</text>
              <text x="102" y="84" text-anchor="middle" class="rsi-t">${zh ? '智能体提出假设' : 'Agent Proposal'}</text>
              <text x="102" y="102" text-anchor="middle" class="rsi-s">${zh ? '候选 SMILES + 工具轨迹' : 'SMILES + MCP Trace'}</text>
            </g>

            <g class="rsi-node">
              <rect x="232" y="40" width="180" height="76" rx="12"/>
              <text x="322" y="63" text-anchor="middle" class="rsi-k">02 FORWARD SIM</text>
              <text x="322" y="84" text-anchor="middle" class="rsi-t">${zh ? '正向波谱回推模拟' : 'Forward Simulation'}</text>
              <text x="322" y="102" text-anchor="middle" class="rsi-s">${zh ? '¹H/积分 · ¹³C · ³¹P (<70ms)' : '¹H/Int · ¹³C · ³¹P (<70ms)'}</text>
            </g>

            <g class="rsi-node rsi-node-highlight">
              <rect x="458" y="34" width="220" height="88" rx="12"/>
              <text x="568" y="56" text-anchor="middle" class="rsi-k">03 PHYSICAL VERIFIER</text>
              <text x="568" y="76" text-anchor="middle" class="rsi-t">${zh ? '物理可验证奖励打分' : 'R1 · R2 · R3 Verifier'}</text>
              <text x="568" y="95" text-anchor="middle" class="rsi-s">${zh ? 'R1 分子式(25%) · R2 积分(25%)' : 'R1 Formula(25%) · R2 Int(25%)'}</text>
              <text x="568" y="111" text-anchor="middle" class="rsi-s">${zh ? 'R3 正向峰匹配 MAE(50%)' : 'R3 Optimal Shift MAE(50%)'}</text>
            </g>

            <g class="rsi-node">
              <rect x="728" y="40" width="228" height="76" rx="12"/>
              <text x="842" y="63" text-anchor="middle" class="rsi-k">REWARD ≥ 0.78</text>
              <text x="842" y="84" text-anchor="middle" class="rsi-t">${zh ? '高置信轨迹与 SFT/DPO' : 'Verified SFT / DPO Store'}</text>
              <text x="842" y="102" text-anchor="middle" class="rsi-s">rsi-trajectories.jsonl</text>
            </g>

            <!-- Bottom Row Nodes -->
            <g class="rsi-node rsi-node-npu">
              <rect x="502" y="150" width="220" height="72" rx="12"/>
              <text x="612" y="172" text-anchor="middle" class="rsi-k">04 ASCEND 910B2 NPU</text>
              <text x="612" y="193" text-anchor="middle" class="rsi-t">${zh ? '昇腾双卡增量微调' : 'Ascend 910B2 Finetune'}</text>
              <text x="612" y="210" text-anchor="middle" class="rsi-s">${zh ? 'AdamW + L2 防遗忘锚定' : 'AdamW + L2 Weight Anchor'}</text>
            </g>

            <g class="rsi-node">
              <rect x="224" y="150" width="220" height="72" rx="12"/>
              <text x="334" y="172" text-anchor="middle" class="rsi-k">05 BENCHMARK GATE</text>
              <text x="334" y="193" text-anchor="middle" class="rsi-t">${zh ? '留出集门禁 → 热更新' : 'Held-Out Gate → Reload'}</text>
              <text x="334" y="210" text-anchor="middle" class="rsi-s">${zh ? 'MAE 下降且无退化才上线' : 'Promote only if MAE drops'}</text>
            </g>
          </svg>
        </div>
      `;
    }

    if (expHost) {
      try {
        const resp = await fetch('assets/rsi-experiment.json?v=' + Date.now());
        if (!resp.ok) return;
        const data = await resp.json();
        const d = data.heldout_delta || {};
        const curve = data.training_curve || [];
        const proto = data.rsi_protocol || {};
        const heldRows = (data.post_rsi?.heldout?.records || []);
        const baseRows = (data.baseline?.heldout?.records || []);

        // Build clean SVG convergence sparkline of held-out MAE across epochs
        const maxMae = Math.max(...curve.map(c => c.heldout_mae_ppm), 2.0);
        const pts = curve.map((c, idx) => {
          const x = 36 + (idx / Math.max(curve.length - 1, 1)) * 310;
          const y = 104 - (c.heldout_mae_ppm / maxMae) * 82;
          return `${x.toFixed(1)},${y.toFixed(1)}`;
        }).join(' ');

        const dots = curve.map((c, idx) => {
          const x = 36 + (idx / Math.max(curve.length - 1, 1)) * 310;
          const y = 104 - (c.heldout_mae_ppm / maxMae) * 82;
          return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.8" fill="#14b8a6" stroke="#ffffff" stroke-width="1.5"/>
                  <text x="${x.toFixed(1)}" y="122" text-anchor="middle" font-size="10" fill="#64748b">E${c.epoch}</text>`;
        }).join('');

        expHost.innerHTML = `
          <div class="ms-exp-card">
            <div class="ms-exp-top">
              <div>
                <span class="ms-flow-eyebrow">REAL ASCEND 910B2 EXPERIMENT · 真实谱学 RSI 小微调实证</span>
                <h4>${zh ? '有机磷 ³¹P NMR 闭环 RSI 小微调实验（华为昇腾 910B2 NPU 实测）' : 'Real ³¹P NMR Organophosphorus RSI Micro-Finetuning (Huawei Ascend 910B2 NPU)'}</h4>
                <p>${zh
                  ? `基于 12 个文献实测有机磷配体/磷酸酯作为 RSI 物理反馈集，对预训练 PhosphorusGNN (31P-gnn-r2) 在昇腾 910B2 (npu:0) 上执行 30 轮 L2 防遗忘锚定微调，并在 6 个严格未见留出分子上检验泛化增益。`
                  : `Micro-finetuned pretrained PhosphorusGNN (31P-gnn-r2) on Huawei Ascend 910B2 (npu:0) for 30 epochs with L2 weight anchoring over 12 verified organophosphorus compounds, evaluated on 6 strictly held-out molecules.`}</p>
              </div>
              <span class="ms-exp-hw">Huawei Ascend 910B2 · ${proto.wall_seconds_npu}s</span>
            </div>

            <div class="ms-exp-metrics">
              <div class="ms-exp-kpi">
                <span>${zh ? '严格留出集 MAE' : 'Held-Out MAE'}</span>
                <strong>${d.mae_before_ppm} → <em>${d.mae_after_ppm} ppm</em></strong>
                <small>${zh ? `误差降低 ${d.mae_reduction_pct}%` : `-${d.mae_reduction_pct}% error`}</small>
              </div>
              <div class="ms-exp-kpi">
                <span>${zh ? '留出集 RSI 物理奖励' : 'Held-Out RSI Reward'}</span>
                <strong>${d.reward_before} → <em>${d.reward_after}</em></strong>
                <small>${zh ? 'R1 结构 + R3 位移闭环' : 'R1 + R3 verifiable score'}</small>
              </div>
              <div class="ms-exp-kpi">
                <span>${zh ? '留出集达标通过率' : 'Held-Out Pass Rate'}</span>
                <strong>${d.pass_rate_before_pct}% → <em>${d.pass_rate_after_pct}%</em></strong>
                <small>${zh ? '全部 6 个未见分子达标' : '6/6 unseen molecules pass'}</small>
              </div>
              <div class="ms-exp-kpi">
                <span>${zh ? '昇腾 NPU 微调耗时' : 'NPU Finetune Time'}</span>
                <strong><em>${proto.wall_seconds_npu} s</em></strong>
                <small>30 epochs · ${data.device_used}</small>
              </div>
            </div>

            <div class="ms-exp-body">
              <div class="ms-exp-chart">
                <div class="ms-exp-sub">${zh ? '留出集 MAE 随微调轮次变化 (ppm，越低越好)' : 'Held-Out MAE Across Finetuning Epochs (ppm)'}</div>
                <svg viewBox="0 0 380 132" style="width:100%;height:auto;">
                  <line x1="30" y1="22" x2="360" y2="22" stroke="#e2e8f0" stroke-dasharray="3 3"/>
                  <line x1="30" y1="63" x2="360" y2="63" stroke="#e2e8f0" stroke-dasharray="3 3"/>
                  <line x1="30" y1="104" x2="360" y2="104" stroke="#cbd5e1"/>
                  <polyline fill="none" stroke="#0f766e" stroke-width="2.6" stroke-linejoin="round" points="${pts}"/>
                  ${dots}
                </svg>
              </div>
              <div class="ms-exp-table-wrap">
                <div class="ms-exp-sub">${zh ? '6 个严格留出分子（未参与微调）前后实测对比' : '6 Strictly Held-Out Compounds (Before vs After RSI)'}</div>
                <table class="ms-exp-table">
                  <thead><tr><th>${zh ? '分子' : 'Compound'}</th><th>${zh ? '实验值' : 'Exp'}</th><th>${zh ? '微调前' : 'Base'}</th><th>${zh ? '微调后' : 'Post-RSI'}</th></tr></thead>
                  <tbody>
                    ${heldRows.map((r, i) => {
                      const b = baseRows[i] || {};
                      return `<tr><td>${r.name}</td><td>${r.exp_ppm}</td><td>${b.pred_ppm ?? '—'} <small>(Δ${b.abs_err_ppm})</small></td><td><strong>${r.pred_ppm}</strong> <small style="color:#0f766e;">(Δ${r.abs_err_ppm})</small></td></tr>`;
                    }).join('')}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        `;
      } catch (_) {}
    }
  }

  function init() {
    renderHarnessDiagram();
    renderRsiDiagramAndExperiment();
    window.addEventListener('mindspec:harness-flow', e => updateHarnessFlow(e.detail));
    document.addEventListener('oms:language', () => {
      renderHarnessDiagram();
      renderRsiDiagramAndExperiment();
    });
  }

  document.addEventListener('DOMContentLoaded', init);
})();
