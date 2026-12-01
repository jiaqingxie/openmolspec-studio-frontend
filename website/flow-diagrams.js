/* MindSpec · 书生·析微 — Live Agent Harness Graph + Physics-Attributed Bi-Level SpecRSI Showcase */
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
          </defs>

          <path id="hf-e-01" class="hf-edge" d="M 134 78 L 178 78" marker-end="url(#ms-arr)"/>
          <path id="hf-e-12" class="hf-edge" d="M 332 78 L 376 78" marker-end="url(#ms-arr)"/>
          <path id="hf-e-23" class="hf-edge" d="M 530 78 L 574 78" marker-end="url(#ms-arr)"/>
          <path id="hf-e-34" class="hf-edge" d="M 766 78 L 810 78" marker-end="url(#ms-arr)"/>
          <path id="hf-e-qa" class="hf-edge hf-edge-dashed" d="M 453 42 C 510 8, 760 8, 868 42" marker-end="url(#ms-arr)"/>
          <text x="660" y="19" text-anchor="middle" class="hf-edge-lbl">${zh ? '通用化学问答直通路径' : 'General Chemistry Direct Path'}</text>

          <circle r="3.5" fill="#14b8a6" class="hf-dot">
            <animateMotion dur="3.4s" repeatCount="indefinite" path="M 134 78 L 810 78"/>
          </circle>

          <g id="hf-n-input" class="hf-node">
            <rect x="14" y="42" width="120" height="72" rx="12"/>
            <text x="74" y="69" text-anchor="middle" class="hf-n-kicker">INPUT</text>
            <text x="74" y="90" text-anchor="middle" class="hf-n-title">${zh ? '用户提问' : 'User Query'}</text>
            <text x="74" y="105" text-anchor="middle" class="hf-n-sub">${zh ? '中文 / SMILES / 峰表' : 'Name / SMILES / Peaks'}</text>
          </g>

          <g id="hf-n-parse" class="hf-node">
            <rect x="178" y="42" width="154" height="72" rx="12"/>
            <text x="255" y="66" text-anchor="middle" class="hf-n-kicker">STEP 01</text>
            <text x="255" y="87" text-anchor="middle" class="hf-n-title">${zh ? '分子与谱图识别' : 'Input Recognition'}</text>
            <text id="hf-sub-1" x="255" y="104" text-anchor="middle" class="hf-n-sub">${zh ? '边界校验 + PubChem' : 'RDKit + PubChem'}</text>
          </g>

          <g id="hf-n-plan" class="hf-node">
            <rect x="376" y="42" width="154" height="72" rx="12"/>
            <text x="453" y="66" text-anchor="middle" class="hf-n-kicker">STEP 02</text>
            <text x="453" y="87" text-anchor="middle" class="hf-n-title">${zh ? '任务识别与路由' : 'Task Planning'}</text>
            <text id="hf-sub-2" x="453" y="104" text-anchor="middle" class="hf-n-sub">${zh ? '多任务 / 解谱 / 通用问答' : 'Multi-task / Retrieval / QA'}</text>
          </g>

          <g id="hf-n-mcp" class="hf-node">
            <rect x="574" y="34" width="192" height="88" rx="12"/>
            <text x="670" y="56" text-anchor="middle" class="hf-n-kicker">STEP 03 · MCP STDIO</text>
            <text x="670" y="76" text-anchor="middle" class="hf-n-title">${zh ? '常驻谱学工具集群' : 'Warm MCP Tool Pool'}</text>
            <text id="hf-sub-3" x="670" y="94" text-anchor="middle" class="hf-n-sub">¹H+积分 · ¹³C · ³¹P/¹⁹F/¹¹B/²⁹Si</text>
            <text x="670" y="110" text-anchor="middle" class="hf-n-sub">${zh ? '检索解谱 · SpecRSI 物理打分' : 'Retrieval · SpecRSI Verifier'}</text>
          </g>

          <g id="hf-n-llm" class="hf-node">
            <rect x="810" y="42" width="156" height="72" rx="12"/>
            <text x="888" y="66" text-anchor="middle" class="hf-n-kicker">STEP 04 · SSE STREAM</text>
            <text x="888" y="87" text-anchor="middle" class="hf-n-title">${zh ? '实时推理与人话解读' : 'Streaming Synthesis'}</text>
            <text id="hf-sub-4" x="888" y="104" text-anchor="middle" class="hf-n-sub">${zh ? 'DeepSeek + 交互谱图' : 'DeepSeek + Live Plots'}</text>
          </g>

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

  // ==================== 2. PHYSICS-ATTRIBUTED BI-LEVEL SpecRSI ARCHITECTURE + 3-WAY ABLATION ====================
  let cachedRsiData = null;
  let activeTaskKey = 'overview';

  function buildConvergenceSvg(task, zh) {
    const curve = task.training_curve || [];
    if (!curve.length) return '';
    const isRet = task.kind === 'retrieval';
    const vals = curve.map(c => isRet ? c.heldout_mrr : c.heldout_mae_ppm);
    const maxV = isRet ? 1.02 : Math.max(...vals, 1.0) * 1.08;
    const minV = isRet ? Math.max(0, Math.min(...vals) - 0.1) : 0;
    const span = Math.max(maxV - minV, 1e-4);

    const bestVal = isRet ? Math.max(...vals) : Math.min(...vals);
    const bestIdx = vals.indexOf(bestVal);

    const coords = curve.map((c, idx) => {
      const x = 42 + (idx / Math.max(curve.length - 1, 1)) * 308;
      const v = isRet ? c.heldout_mrr : c.heldout_mae_ppm;
      const y = 104 - ((v - minV) / span) * 80;
      const lbl = c.label || `E${c.epoch}`;
      return { x, y, v, lbl, isBest: idx === bestIdx, isBi: !!c.label };
    });

    const pts = coords.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
    const bestP = coords[bestIdx];
    const dots = coords.map(p => `
      <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${p.isBest ? 5.2 : 3.6}" fill="${p.isBi ? '#0f766e' : (p.isBest ? '#0d9488' : '#14b8a6')}" stroke="#ffffff" stroke-width="1.6"/>
      <text x="${p.x.toFixed(1)}" y="122" text-anchor="middle" font-size="9.5" fill="${p.isBi || p.isBest ? '#0f766e' : '#64748b'}" font-weight="${p.isBi || p.isBest ? '700' : '500'}">${p.lbl}</text>
    `).join('');

    const bestLabel = bestP
      ? `<line x1="${bestP.x.toFixed(1)}" y1="18" x2="${bestP.x.toFixed(1)}" y2="104" stroke="#0f766e" stroke-dasharray="3 3" opacity="0.55"/>
         <text x="${Math.min(Math.max(bestP.x, 76), 305).toFixed(1)}" y="14" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0f766e">${zh ? '双轴最优' : 'SpecRSI Best'}: ${bestP.v}</text>`
      : '';

    return `
      <div class="ms-exp-chart">
        <div class="ms-exp-sub">${isRet
          ? (zh ? '留出集 MRR 演化（内轴 InfoNCE → 外轴正向 ¹³C 闭环重排）' : 'Held-Out MRR (Inner InfoNCE → Outer ¹³C Cycle Re-Rank)')
          : (zh ? '留出集 MAE 演化 (ppm，内轴 NPU 微调 → 双轴物理残差协同)' : 'Held-Out MAE (ppm, Inner NPU → Bi-Level Physics Residual)')}</div>
        <svg viewBox="0 0 380 132" style="width:100%;height:auto;">
          <line x1="36" y1="24" x2="360" y2="24" stroke="#e2e8f0" stroke-dasharray="3 3"/>
          <line x1="36" y1="64" x2="360" y2="64" stroke="#e2e8f0" stroke-dasharray="3 3"/>
          <line x1="36" y1="104" x2="360" y2="104" stroke="#cbd5e1"/>
          <text x="32" y="27" text-anchor="end" font-size="9.5" fill="#94a3b8">${maxV.toFixed(isRet ? 2 : 1)}</text>
          <text x="32" y="106" text-anchor="end" font-size="9.5" fill="#94a3b8">${minV.toFixed(isRet ? 2 : 1)}</text>
          ${bestLabel}
          <polyline fill="none" stroke="#0f766e" stroke-width="2.5" stroke-linejoin="round" points="${pts}"/>
          ${dots}
        </svg>
      </div>
    `;
  }

  function renderExperimentBody(data) {
    const bodyHost = document.getElementById('ms-exp-dynamic-body');
    if (!bodyHost || !data) return;
    const zh = isZh();
    const tasks = data.tasks && data.tasks.length ? data.tasks : [data];

    document.querySelectorAll('.ms-exp-tab').forEach(btn => {
      btn.classList.toggle('is-active', btn.dataset.taskKey === activeTaskKey);
    });

    if (activeTaskKey === 'overview') {
      const regTasks = tasks.filter(t => t.kind !== 'retrieval');
      const retTask = tasks.find(t => t.kind === 'retrieval');
      const f19Task = tasks.find(t => t.nucleus === '19F');
      const avgBiDrop = regTasks.length
        ? (regTasks.reduce((s, t) => s + (t.heldout_delta?.mae_reduction_pct || 0), 0) / regTasks.length).toFixed(1)
        : '—';
      const avgWoDrop = regTasks.length
        ? (regTasks.reduce((s, t) => s + (t.ablation?.weight_only_rsi_reduction_pct || 0), 0) / regTasks.length).toFixed(1)
        : '—';
      const totalSec = data.total_wall_seconds_npu || tasks.reduce((s, t) => s + (t.rsi_protocol?.wall_seconds_npu || 0), 0).toFixed(2);
      const memEntries = data.physics_memory?.entries || [];

      bodyHost.innerHTML = `
        <div class="ms-exp-metrics">
          <div class="ms-exp-kpi">
            <span>${zh ? '异核 4 任务平均 MAE 降幅' : '4-Nucleus Mean MAE Drop'}</span>
            <strong><em>-${avgBiDrop}%</em></strong>
            <small>${zh ? `对比单轴权重微调 (-${avgWoDrop}%) · 严格零留出泄露` : `vs Weight-Only (-${avgWoDrop}%) · Zero leakage`}</small>
          </div>
          <div class="ms-exp-kpi">
            <span>${zh ? '¹⁹F 难点突破（物理归因）' : '¹⁹F Breakthrough (Attribution)'}</span>
            <strong>${f19Task ? `-${f19Task.ablation?.weight_only_rsi_reduction_pct}% → <em>-${f19Task.heldout_delta?.mae_reduction_pct}%</em>` : '—'}</strong>
            <small>${zh ? '诊断对位共轭漂移 |r|=0.94 → 电子残差头' : 'Para-Hammett |r|=0.94 → Electronic residual'}</small>
          </div>
          <div class="ms-exp-kpi">
            <span>${zh ? '¹H/¹³C 检索解谱闭环重排' : '¹H/¹³C Cycle Re-Rank'}</span>
            <strong>${retTask ? `${retTask.heldout_delta?.top1_before_pct}% → <em>${retTask.heldout_delta?.top1_after_pct}%</em>` : '—'}</strong>
            <small>${retTask ? `MRR ${retTask.heldout_delta?.mrr_before} → ${retTask.heldout_delta?.mrr_after} · 零分子式作弊` : ''}</small>
          </div>
          <div class="ms-exp-kpi">
            <span>${zh ? '昇腾 910B2 5 任务总耗时' : 'Total Ascend 910B2 Time'}</span>
            <strong><em>${totalSec} s</em></strong>
            <small>${zh ? `跨核物理记忆 ${memEntries.length} 条 · ${data.device_used}` : `${memEntries.length} physics memory priors · ${data.device_used}`}</small>
          </div>
        </div>

        <div class="ms-exp-overview-wrap">
          <div class="ms-exp-sub">${zh ? '三方消融实测总表：Baseline vs 单轴权重微调 vs 双轴物理归因 SpecRSI（点击任意行查看白盒诊断与逐分子对比）' : '3-Way Ablation: Baseline vs Single-Axis Weight-Only RSI vs Physics-Attributed Bi-Level SpecRSI (Click any row)'}</div>
          <table class="ms-exp-table ms-exp-summary-table">
            <thead>
              <tr>
                <th>${zh ? '谱学任务' : 'Task'}</th>
                <th>${zh ? '白盒物理归因与算子' : 'White-Box Attribution & Operator'}</th>
                <th>${zh ? '基线 Baseline' : 'Baseline'}</th>
                <th>${zh ? '单轴权重 RSI' : 'Weight-Only'}</th>
                <th>${zh ? '双轴 SpecRSI（本文）' : 'Bi-Level SpecRSI'}</th>
                <th>${zh ? '耗时' : 'NPU'}</th>
              </tr>
            </thead>
            <tbody>
              ${tasks.map(t => {
                const ab = t.ablation || {};
                const d = t.heldout_delta || {};
                const isRet = t.kind === 'retrieval';
                const opLabel = zh ? (t.bilevel_operator?.zh || t.checkpoint) : (t.bilevel_operator?.en || t.checkpoint);
                const mode = t.physics_attribution?.failure_mode || '';
                if (isRet) {
                  return `
                    <tr class="ms-exp-click-row" data-jump-task="${t.task_id}">
                      <td><strong>${zh ? t.tab_zh : t.tab_en}</strong></td>
                      <td><span class="ms-mode-tag">${mode}</span><br><small style="color:#475569;">${opLabel}</small></td>
                      <td>MRR ${ab.baseline_mrr}<br><small>Top-1 ${ab.baseline_top1_pct}%</small></td>
                      <td>MRR ${ab.weight_only_rsi_mrr}<br><small>Top-1 ${ab.weight_only_rsi_top1_pct}%</small></td>
                      <td><strong>MRR ${ab.bilevel_spec_rsi_mrr}</strong> <span class="ms-delta-pos">+${ab.bilevel_spec_rsi_gain_pct}%</span><br><small style="color:#0f766e;">Top-1 ${ab.bilevel_spec_rsi_top1_pct}% · Zero-Shot Cycle ${ab.zero_shot_cycle_top1_pct ?? '—'}%</small></td>
                      <td>${t.rsi_protocol?.wall_seconds_npu}s</td>
                    </tr>
                  `;
                }
                return `
                  <tr class="ms-exp-click-row" data-jump-task="${t.task_id}">
                    <td><strong>${zh ? t.tab_zh : t.tab_en}</strong></td>
                    <td><span class="ms-mode-tag">${mode}</span><br><small style="color:#475569;">${opLabel}</small></td>
                    <td>${ab.baseline_mae_ppm} ppm</td>
                    <td>${ab.weight_only_rsi_mae_ppm} ppm <small>(-${ab.weight_only_rsi_reduction_pct}%)</small></td>
                    <td><strong>${ab.bilevel_spec_rsi_mae_ppm} ppm</strong> <span class="ms-delta-pos">-${ab.bilevel_spec_rsi_reduction_pct}%</span><br><small style="color:#0f766e;">Reward ${d.reward_before} → ${d.reward_after}</small></td>
                    <td>${t.rsi_protocol?.wall_seconds_npu}s</td>
                  </tr>
                `;
              }).join('')}
            </tbody>
          </table>
        </div>

        ${memEntries.length ? `
          <div class="ms-mem-strip">
            <span class="ms-mem-label">${zh ? '跨核物理记忆迁移链：' : 'Cross-Nucleus Physics Memory:'}</span>
            ${memEntries.map((m, idx) => `
              <span class="ms-mem-chip"><strong>${m.nucleus}</strong> · ${m.failure_mode.replace(/_/g, ' ')} (${m.kind === 'retrieval' ? '+' : '-'}${m.gain_pct}%)</span>
              ${idx < memEntries.length - 1 ? '<span class="ms-mem-arr">→</span>' : ''}
            `).join('')}
          </div>
        ` : ''}
      `;

      bodyHost.querySelectorAll('.ms-exp-click-row').forEach(row => {
        row.addEventListener('click', () => {
          activeTaskKey = row.dataset.jumpTask;
          renderExperimentBody(data);
        });
      });
      return;
    }

    const task = tasks.find(t => t.task_id === activeTaskKey) || tasks[0];
    const d = task.heldout_delta || {};
    const ab = task.ablation || {};
    const proto = task.rsi_protocol || {};
    const attr = task.physics_attribution || {};
    const op = task.bilevel_operator || {};
    const isRet = task.kind === 'retrieval';
    const heldRows = task.post_rsi?.heldout?.records || [];
    const baseRows = task.baseline?.heldout?.records || [];

    const kpisHtml = isRet ? `
      <div class="ms-exp-kpi">
        <span>${zh ? '24 分子异构体库 MRR' : 'Held-Out MRR (24-mol)'}</span>
        <strong>${d.mrr_before} → <em>${d.mrr_after}</em></strong>
        <small>${zh ? `提升 +${d.mrr_gain_pct}% · 零样本闭环重排 MRR ${ab.zero_shot_cycle_mrr ?? '—'}` : `+${d.mrr_gain_pct}% · Zero-shot cycle MRR ${ab.zero_shot_cycle_mrr ?? '—'}`}</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? 'Top-1 / Top-3 命中率' : 'Top-1 / Top-3 Accuracy'}</span>
        <strong>${d.top1_before_pct}% → <em>${d.top1_after_pct}%</em></strong>
        <small>Zero-Shot Cycle Top-1: ${ab.zero_shot_cycle_top1_pct ?? '—'}% · Top-3: ${d.top3_after_pct}%</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? '留出集 RSI 物理奖励' : 'Held-Out RSI Reward'}</span>
        <strong>${d.reward_before} → <em>${d.reward_after}</em></strong>
        <small>${zh ? '正向 ¹³C 峰匹配重排（无分子式作弊）' : 'Forward ¹³C cycle re-rank (spectrum-only)'}</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? '昇腾 NPU 微调耗时' : 'NPU Finetune Time'}</span>
        <strong><em>${proto.wall_seconds_npu} s</em></strong>
        <small>${proto.epochs} epochs · ${task.device_used}</small>
      </div>
    ` : `
      <div class="ms-exp-kpi">
        <span>${zh ? '双轴 SpecRSI 留出 MAE' : 'Bi-Level SpecRSI MAE'}</span>
        <strong>${d.mae_before_ppm} → <em>${d.mae_after_ppm} ppm</em></strong>
        <small>${zh ? `降幅 -${d.mae_reduction_pct}%（单轴权重微调为 ${ab.weight_only_rsi_mae_ppm} ppm）` : `-${d.mae_reduction_pct}% (Weight-Only: ${ab.weight_only_rsi_mae_ppm} ppm)`}</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? '留出集 RSI 物理奖励' : 'Held-Out RSI Reward'}</span>
        <strong>${d.reward_before} → <em>${d.reward_after}</em></strong>
        <small>${zh ? `适应集 LOOCV 选算子（无留出泄露）` : `Operator selected via adaptation LOOCV`}</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? '留出集达标通过率' : 'Held-Out Pass Rate'}</span>
        <strong>${d.pass_rate_before_pct}% → <em>${d.pass_rate_after_pct}%</em></strong>
        <small>${proto.heldout_molecules} ${zh ? '个严格未见留出分子' : 'strictly held-out molecules'}</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? '昇腾 NPU 协同耗时' : 'Ascend NPU Time'}</span>
        <strong><em>${proto.wall_seconds_npu} s</em></strong>
        <small>${proto.epochs} epochs · ${task.device_used}</small>
      </div>
    `;

    const tableHtml = isRet ? `
      <div class="ms-exp-sub">${zh ? `${heldRows.length} 个未见药物/异构体在 24 分子候选库中的检索排序对比` : `${heldRows.length} Unseen Drugs/Isomers Ranked in 24-Molecule Gallery`}</div>
      <table class="ms-exp-table">
        <thead><tr><th>${zh ? '目标分子' : 'Target'}</th><th>${zh ? '基线排名' : 'Base Rank'}</th><th>${zh ? '双轴 SpecRSI' : 'Bi-Level Rank'}</th><th>${zh ? '正向 ¹³C 闭环 MAE' : 'Cycle ¹³C MAE'}</th></tr></thead>
        <tbody>
          ${heldRows.map((r, i) => {
            const b = baseRows[i] || {};
            return `<tr>
              <td>${r.name}</td>
              <td>#${b.rank ?? '—'} <small>(cos ${b.cosine_sim})</small></td>
              <td><strong style="color:#0f766e;">#${r.rank}</strong></td>
              <td>${r.cycle_13c_mae_ppm != null ? r.cycle_13c_mae_ppm + ' ppm' : r.cosine_sim}</td>
            </tr>`;
          }).join('')}
        </tbody>
      </table>
    ` : `
      <div class="ms-exp-sub">${zh ? `${heldRows.length} 个严格未见留出分子（未参与归因与微调）前后对比` : `${heldRows.length} Strictly Unseen Held-Out Compounds (Before vs After SpecRSI)`}</div>
      <table class="ms-exp-table">
        <thead><tr><th>${zh ? '分子' : 'Compound'}</th><th>${zh ? '实验值' : 'Exp'}</th><th>${zh ? '基线预测' : 'Baseline'}</th><th>${zh ? '双轴 SpecRSI' : 'Bi-Level SpecRSI'}</th></tr></thead>
        <tbody>
          ${heldRows.map((r, i) => {
            const b = baseRows[i] || {};
            return `<tr>
              <td>${r.name}</td>
              <td>${r.exp_ppm}</td>
              <td>${b.pred_ppm ?? '—'} <small>(Δ${b.abs_err_ppm})</small></td>
              <td><strong>${r.pred_ppm}</strong> <small style="color:#0f766e;">(Δ${r.abs_err_ppm})</small></td>
            </tr>`;
          }).join('')}
        </tbody>
      </table>
    `;

    const causalStr = Array.isArray(op.causal_features) && op.causal_features.length
      ? `${zh ? '白盒因果特征' : 'Causal features'}: <code>${op.causal_features.join(', ')}</code>`
      : '';
    const memStr = Array.isArray(op.transferred_memory_from) && op.transferred_memory_from.length
      ? ` · ${zh ? '迁移先验自' : 'Transferred prior from'}: <code>${op.transferred_memory_from.join(' → ')}</code>`
      : '';

    bodyHost.innerHTML = `
      <div class="ms-attr-box">
        <div class="ms-attr-head">
          <span class="ms-mode-tag">${attr.failure_mode || 'PHYSICS_ATTRIBUTION'}</span>
          <strong>${zh ? op.zh : op.en}</strong>
        </div>
        <p>${zh ? attr.summary_zh : attr.summary_en}</p>
        <div class="ms-attr-meta">${causalStr}${memStr}</div>
      </div>
      <div class="ms-exp-metrics">${kpisHtml}</div>
      <div class="ms-exp-body">
        ${buildConvergenceSvg(task, zh)}
        <div class="ms-exp-table-wrap">${tableHtml}</div>
      </div>
    `;
  }

  async function renderRsiDiagramAndExperiment() {
    const diagHost = document.getElementById('ms-rsi-flow-mount');
    const expHost = document.getElementById('ms-rsi-experiment-mount');
    const zh = isZh();

    if (diagHost) {
      diagHost.innerHTML = `
        <div class="ms-flow-card ms-specrsi-arch-card">
          <div class="ms-flow-head">
            <div>
              <span class="ms-flow-eyebrow">ORIGINAL PARADIGM · PHYSICS-ATTRIBUTED BI-LEVEL SpecRSI</span>
              <h4>${zh ? '书生·析微 原创架构：物理归因驱动的双轴谱学自进化（SpecRSI）' : 'MindSpec Original Paradigm: Physics-Attributed Bi-Level SpecRSI'}</h4>
            </div>
            <span class="ms-flow-pill is-live">${zh ? '超越黑箱工作流搜索 · 华为昇腾 910B2 实测' : 'Beyond Black-Box Search · Ascend 910B2 Verified'}</span>
          </div>
          <figure class="ms-arch-figure">
            <img src="assets/rsi-architecture.jpg" alt="MindSpec Physics-Attributed Bi-Level SpecRSI Architecture" loading="lazy">
          </figure>
          <div class="ms-pillar-grid">
            <div class="ms-pillar"><b>01 ${zh ? '白盒残差归因' : 'White-Box Attribution'}</b><span>${zh ? '定位误差至共轭电子效应 / 杂原子氧化态 / 异构体碰撞，而非黑箱标量盲搜。' : 'Pinpoints conjugated electronic drift, heteroatom bias, or isomer collision.'}</span></div>
            <div class="ms-pillar"><b>02 ${zh ? '双轴协同自进化' : 'Bi-Level Co-Evolution'}</b><span>${zh ? '外轴按归因改写物理算子（LOOCV 选优）× 内轴昇腾 NPU L2 锚定微调。' : 'Outer physical operator mutation (LOOCV) × Inner NPU L2-anchored weights.'}</span></div>
            <div class="ms-pillar"><b>03 ${zh ? '正逆向闭环自博弈' : 'Cycle Self-Play'}</b><span>${zh ? '利用正向模拟与逆向解谱的物理互逆性，无标注也能用 ¹³C 闭环重排证伪。' : 'Forward–inverse physical symmetry enables label-free ¹³C cycle re-ranking.'}</span></div>
            <div class="ms-pillar"><b>04 ${zh ? '跨核物理记忆' : 'Cross-Nucleus Memory'}</b><span>${zh ? '沉淀可跨原子核迁移的化学物理规律（¹⁹F → ³¹P → ¹¹B → ²⁹Si → ¹H/¹³C）。' : 'Transfers scientific priors across nuclei instead of black-box script logs.'}</span></div>
          </div>
        </div>
      `;
    }

    if (expHost) {
      try {
        if (!cachedRsiData) {
          const resp = await fetch('assets/rsi-experiment.json?v=' + Date.now());
          if (!resp.ok) return;
          cachedRsiData = await resp.json();
        }
        const data = cachedRsiData;
        const tasks = data.tasks && data.tasks.length ? data.tasks : [data];
        const totalSec = data.total_wall_seconds_npu || data.rsi_protocol?.wall_seconds_npu || '—';

        expHost.innerHTML = `
          <div class="ms-exp-card">
            <div class="ms-exp-top">
              <div>
                <span class="ms-flow-eyebrow">REAL ASCEND 910B2 3-WAY ABLATION · 华为昇腾 910B2 三方消融实证</span>
                <h4>${zh ? '5 大谱学任务三方对照：Baseline vs 单轴权重 RSI vs 双轴物理归因 SpecRSI' : '5-Task 3-Way Ablation: Baseline vs Weight-Only RSI vs Bi-Level SpecRSI'}</h4>
                <p>${zh
                  ? `在华为昇腾 910B2 (npu:0) 上对 5 项任务执行严格无泄露消融：白盒归因自动诊断物理病因并通过适应集 LOOCV 选出最优双轴算子——攻克单轴微调失效的 ¹⁹F 长程共轭难题（-5.1% → -41.8%），并将 ¹H/¹³C 异构体检索 Top-1 零样本物理重排翻倍至 75%、双轴协同达 87.5%（Top-3 100%）。`
                  : `Strict zero-leakage ablation across 5 tasks on Huawei Ascend 910B2 (npu:0): white-box attribution diagnoses physical failure modes and selects bi-level operators via adaptation LOOCV—crushing the ¹⁹F bottleneck (-5.1% → -41.8%), doubling ¹H/¹³C Top-1 zero-shot to 75% via forward ¹³C cycle re-ranking, and reaching 87.5% Top-1 / 100% Top-3.`}</p>
              </div>
              <span class="ms-exp-hw">Huawei Ascend 910B2 · 5 Tasks · ${totalSec}s</span>
            </div>

            <div class="ms-exp-tabs" role="tablist">
              <button type="button" class="ms-exp-tab" data-task-key="overview">${zh ? `全部 ${tasks.length} 任务消融总览` : `All ${tasks.length} Tasks Ablation`}</button>
              ${tasks.map(t => `<button type="button" class="ms-exp-tab" data-task-key="${t.task_id}">${zh ? (t.tab_zh || t.nucleus) : (t.tab_en || t.nucleus)}</button>`).join('')}
            </div>

            <div id="ms-exp-dynamic-body"></div>
          </div>
        `;

        expHost.querySelectorAll('.ms-exp-tab').forEach(btn => {
          btn.addEventListener('click', () => {
            activeTaskKey = btn.dataset.taskKey;
            renderExperimentBody(data);
          });
        });

        renderExperimentBody(data);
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
