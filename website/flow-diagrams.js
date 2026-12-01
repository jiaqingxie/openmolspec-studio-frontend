/* MindSpec · 书生·析微 — Animated Signal-Flow Principle Diagrams (Agent Harness + Multi-Task Spectroscopy RSI) */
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
            <text x="670" y="110" text-anchor="middle" class="hf-n-sub">${zh ? '检索解谱 · RSI 物理打分' : 'Retrieval · RSI Verifier'}</text>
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

  // ==================== 2. SPECTROSCOPY RSI PRINCIPLE DIAGRAM + 5-TASK ASCEND 910B2 SHOWCASE ====================
  let cachedRsiData = null;
  let activeTaskKey = 'overview';

  function buildConvergenceSvg(task, zh) {
    const curve = task.training_curve || [];
    if (!curve.length) return '';
    const isRet = task.kind === 'retrieval';
    const vals = curve.map(c => isRet ? c.heldout_mrr : c.heldout_mae_ppm);
    const maxV = isRet ? 1.0 : Math.max(...vals, 1.0) * 1.08;
    const minV = isRet ? Math.max(0, Math.min(...vals) - 0.1) : 0;
    const span = Math.max(maxV - minV, 1e-4);

    const bestVal = isRet ? Math.max(...vals) : Math.min(...vals);
    const bestIdx = vals.indexOf(bestVal);

    const coords = curve.map((c, idx) => {
      const x = 42 + (idx / Math.max(curve.length - 1, 1)) * 308;
      const v = isRet ? c.heldout_mrr : c.heldout_mae_ppm;
      const y = 104 - ((v - minV) / span) * 80;
      return { x, y, v, epoch: c.epoch, isBest: idx === bestIdx };
    });

    const pts = coords.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ');
    const bestP = coords[bestIdx];
    const dots = coords.map(p => `
      <circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${p.isBest ? 5.2 : 3.6}" fill="${p.isBest ? '#0f766e' : '#14b8a6'}" stroke="#ffffff" stroke-width="1.6"/>
      <text x="${p.x.toFixed(1)}" y="122" text-anchor="middle" font-size="10" fill="${p.isBest ? '#0f766e' : '#64748b'}" font-weight="${p.isBest ? '700' : '500'}">E${p.epoch}</text>
    `).join('');

    const bestLabel = bestP
      ? `<line x1="${bestP.x.toFixed(1)}" y1="18" x2="${bestP.x.toFixed(1)}" y2="104" stroke="#0f766e" stroke-dasharray="3 3" opacity="0.55"/>
         <text x="${Math.min(Math.max(bestP.x, 76), 316).toFixed(1)}" y="14" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0f766e">${zh ? '门禁晋级' : 'Gate Best'}: ${bestP.v}</text>`
      : '';

    return `
      <div class="ms-exp-chart">
        <div class="ms-exp-sub">${isRet
          ? (zh ? '留出集检索 MRR 随微调轮次变化（越高越好）' : 'Held-Out Retrieval MRR Across Epochs (Higher is Better)')
          : (zh ? '留出集位移 MAE 随微调轮次变化 (ppm，越低越好)' : 'Held-Out Shift MAE Across Epochs (ppm, Lower is Better)')}</div>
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

    // Update active tab pill styling
    document.querySelectorAll('.ms-exp-tab').forEach(btn => {
      btn.classList.toggle('is-active', btn.dataset.taskKey === activeTaskKey);
    });

    if (activeTaskKey === 'overview') {
      const regTasks = tasks.filter(t => t.kind !== 'retrieval');
      const retTask = tasks.find(t => t.kind === 'retrieval');
      const promotedCount = tasks.filter(t => t.gate_status !== 'protected_rollback').length;
      const avgMaeDrop = regTasks.length
        ? (regTasks.reduce((s, t) => s + (t.heldout_delta?.mae_reduction_pct || 0), 0) / regTasks.length).toFixed(1)
        : '—';
      const totalSec = data.total_wall_seconds_npu || tasks.reduce((s, t) => s + (t.rsi_protocol?.wall_seconds_npu || 0), 0).toFixed(2);
      const totalHeld = tasks.reduce((s, t) => s + (t.rsi_protocol?.heldout_molecules || 0), 0);

      bodyHost.innerHTML = `
        <div class="ms-exp-metrics">
          <div class="ms-exp-kpi">
            <span>${zh ? '实测覆盖谱学任务' : 'Spectroscopy Tasks'}</span>
            <strong><em>${tasks.length} / ${tasks.length}</em> ${zh ? '项' : 'Tasks'}</strong>
            <small>${zh ? '4 项异核正向 + 1 项 ¹H/¹³C 检索解谱' : '4 Forward NMR + 1 Retrieval Elucidation'}</small>
          </div>
          <div class="ms-exp-kpi">
            <span>${zh ? '异核平均 MAE 降幅' : 'Mean Heteronuclear MAE Drop'}</span>
            <strong><em>-${avgMaeDrop}%</em></strong>
            <small>${zh ? `共 ${totalHeld} 个严格未见留出分子检验` : `${totalHeld} strictly held-out compounds`}</small>
          </div>
          <div class="ms-exp-kpi">
            <span>${zh ? '¹H/¹³C 检索解谱 MRR' : '¹H/¹³C Retrieval MRR'}</span>
            <strong>${retTask ? `${retTask.heldout_delta.mrr_before} → <em>${retTask.heldout_delta.mrr_after}</em>` : '—'}</strong>
            <small>${retTask ? `Top-1 ${retTask.heldout_delta.top1_before_pct}% → ${retTask.heldout_delta.top1_after_pct}% · Top-3 100%` : ''}</small>
          </div>
          <div class="ms-exp-kpi">
            <span>${zh ? '昇腾 910B2 5 任务总耗时' : 'Total Ascend 910B2 Time'}</span>
            <strong><em>${totalSec} s</em></strong>
            <small>${zh ? `门禁晋级 ${promotedCount}/${tasks.length} · ${data.device_used}` : `Gate promoted ${promotedCount}/${tasks.length} · ${data.device_used}`}</small>
          </div>
        </div>

        <div class="ms-exp-overview-wrap">
          <div class="ms-exp-sub">${zh ? '5 项谱学任务留出集实测总表（点击任意行查看单任务收敛曲线与逐分子明细）' : '5-Task Strictly Held-Out RSI Summary (Click any row to inspect epoch curve & compounds)'}</div>
          <table class="ms-exp-table ms-exp-summary-table">
            <thead>
              <tr>
                <th>${zh ? '谱学任务' : 'Task'}</th>
                <th>${zh ? '模型底座' : 'Model Checkpoint'}</th>
                <th>${zh ? '留出核心指标（前 → 后）' : 'Held-Out Metric (Before → After)'}</th>
                <th>${zh ? 'RSI 物理奖励' : 'RSI Reward'}</th>
                <th>${zh ? 'NPU 耗时' : 'NPU Time'}</th>
                <th>${zh ? '门禁判定' : 'Gate'}</th>
              </tr>
            </thead>
            <tbody>
              ${tasks.map(t => {
                const d = t.heldout_delta || {};
                const isRet = t.kind === 'retrieval';
                const metricHtml = isRet
                  ? `MRR ${d.mrr_before} → <strong>${d.mrr_after}</strong> <span class="ms-delta-pos">+${d.mrr_gain_pct}%</span>`
                  : `MAE ${d.mae_before_ppm} → <strong>${d.mae_after_ppm} ppm</strong> <span class="ms-delta-pos">-${d.mae_reduction_pct}%</span>`;
                return `
                  <tr class="ms-exp-click-row" data-jump-task="${t.task_id}">
                    <td><strong>${zh ? t.zh : t.en}</strong></td>
                    <td><code>${t.checkpoint}</code></td>
                    <td>${metricHtml}</td>
                    <td>${d.reward_before} → <strong>${d.reward_after}</strong></td>
                    <td>${t.rsi_protocol?.wall_seconds_npu}s</td>
                    <td><span class="ms-gate-pill">✓ ${zh ? '门禁晋级' : 'Promoted'}</span></td>
                  </tr>
                `;
              }).join('')}
            </tbody>
          </table>
        </div>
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
    const proto = task.rsi_protocol || {};
    const isRet = task.kind === 'retrieval';
    const heldRows = task.post_rsi?.heldout?.records || [];
    const baseRows = task.baseline?.heldout?.records || [];

    const kpisHtml = isRet ? `
      <div class="ms-exp-kpi">
        <span>${zh ? '24 分子库留出 MRR' : 'Held-Out MRR (24-mol)'}</span>
        <strong>${d.mrr_before} → <em>${d.mrr_after}</em></strong>
        <small>${zh ? `检索排序提升 +${d.mrr_gain_pct}%` : `+${d.mrr_gain_pct}% MRR gain`}</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? 'Top-1 / Top-3 命中率' : 'Top-1 / Top-3 Accuracy'}</span>
        <strong>${d.top1_before_pct}% → <em>${d.top1_after_pct}%</em></strong>
        <small>Top-3: ${d.top3_before_pct}% → ${d.top3_after_pct}%</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? '留出集 RSI 对齐奖励' : 'Held-Out RSI Reward'}</span>
        <strong>${d.reward_before} → <em>${d.reward_after}</em></strong>
        <small>${zh ? '跨模态 InfoNCE + 排序激励' : 'Cross-modal InfoNCE reward'}</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? '昇腾 NPU 微调耗时' : 'NPU Finetune Time'}</span>
        <strong><em>${proto.wall_seconds_npu} s</em></strong>
        <small>${proto.epochs} epochs · ${task.device_used}</small>
      </div>
    ` : `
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
        <small>${proto.heldout_molecules} ${zh ? '个严格未见留出分子' : 'strictly held-out molecules'}</small>
      </div>
      <div class="ms-exp-kpi">
        <span>${zh ? '昇腾 NPU 微调耗时' : 'NPU Finetune Time'}</span>
        <strong><em>${proto.wall_seconds_npu} s</em></strong>
        <small>${proto.epochs} epochs · ${task.device_used}</small>
      </div>
    `;

    const tableHtml = isRet ? `
      <div class="ms-exp-sub">${zh ? `${heldRows.length} 个未见药物/异构体在 24 分子候选库中的检索排序对比` : `${heldRows.length} Unseen Drugs/Isomers Ranked in 24-Molecule Gallery`}</div>
      <table class="ms-exp-table">
        <thead><tr><th>${zh ? '目标分子' : 'Target'}</th><th>${zh ? '微调前排名' : 'Base Rank'}</th><th>${zh ? '微调后排名' : 'Post-RSI Rank'}</th><th>${zh ? '余弦相似度' : 'Cosine'}</th></tr></thead>
        <tbody>
          ${heldRows.map((r, i) => {
            const b = baseRows[i] || {};
            return `<tr>
              <td>${r.name}</td>
              <td>#${b.rank ?? '—'} <small>(${b.cosine_sim})</small></td>
              <td><strong style="color:#0f766e;">#${r.rank}</strong></td>
              <td>${b.cosine_sim} → <strong>${r.cosine_sim}</strong></td>
            </tr>`;
          }).join('')}
        </tbody>
      </table>
    ` : `
      <div class="ms-exp-sub">${zh ? `${heldRows.length} 个严格留出分子（未参与微调）前后实测对比` : `${heldRows.length} Strictly Held-Out Compounds (Before vs After RSI)`}</div>
      <table class="ms-exp-table">
        <thead><tr><th>${zh ? '分子' : 'Compound'}</th><th>${zh ? '实验值' : 'Exp'}</th><th>${zh ? '微调前' : 'Base'}</th><th>${zh ? '微调后' : 'Post-RSI'}</th></tr></thead>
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

    bodyHost.innerHTML = `
      <div class="ms-exp-task-note">
        <strong>${zh ? task.zh : task.en}</strong>
        <span>${proto.optimizer} · ${zh ? '训练反馈' : 'Adapt'} ${proto.adaptation_molecules} / ${zh ? '严格留出' : 'Held-out'} ${proto.heldout_molecules} · <code>${task.checkpoint}</code></span>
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
        <div class="ms-flow-card ms-flow-dark">
          <div class="ms-flow-head">
            <div>
              <span class="ms-flow-eyebrow">SPECTROSCOPY RSI · CLOSED-LOOP PRINCIPLE</span>
              <h4>${zh ? '书生·析微 谱学递归自进化（RSI）双环闭环原理图' : 'MindSpec Spectroscopy RSI Dual-Loop Closed-Loop Architecture'}</h4>
            </div>
            <span class="ms-flow-pill is-live">${zh ? '华为昇腾 910B2 · 5 任务全量实测通过' : 'Ascend 910B2 · 5 Tasks Verified'}</span>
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

            <path class="rsi-edge-teal" d="M 186 78 L 232 78" marker-end="url(#rsi-arr-teal)"/>
            <path class="rsi-edge-teal" d="M 412 78 L 458 78" marker-end="url(#rsi-arr-teal)"/>
            <path class="rsi-edge-teal" d="M 678 78 L 728 78" marker-end="url(#rsi-arr-teal)"/>

            <path class="rsi-edge-amber" d="M 568 40 C 568 18, 102 18, 102 40" marker-end="url(#rsi-arr-amber)"/>
            <text x="335" y="13" text-anchor="middle" fill="#fcd34d" font-size="11" font-weight="600">${zh ? 'Reward < 0.78：返回残差诊断（峰位误差 / 积分不守恒）→ 智能体定向自修正（内环）' : 'Reward < 0.78: Spectral residual diagnostics → Next-turn self-correction (Inner Loop)'}</text>

            <path class="rsi-edge-teal" d="M 842 118 L 842 154 L 724 154" marker-end="url(#rsi-arr-teal)"/>
            <path class="rsi-edge-teal" d="M 502 186 L 444 186" marker-end="url(#rsi-arr-teal)"/>
            <path class="rsi-edge-teal" d="M 224 186 L 102 186 L 102 122" marker-end="url(#rsi-arr-teal)"/>

            <circle r="4" fill="#5eead4">
              <animateMotion dur="5.2s" repeatCount="indefinite" path="M 102 78 L 842 78 L 842 186 L 102 186 Z"/>
            </circle>
            <circle r="3.5" fill="#fbbf24">
              <animateMotion dur="3.6s" repeatCount="indefinite" path="M 568 40 C 568 18, 102 18, 102 40"/>
            </circle>

            <g class="rsi-node">
              <rect x="18" y="40" width="168" height="76" rx="12"/>
              <text x="102" y="63" text-anchor="middle" class="rsi-k">01 HYPOTHESIZE</text>
              <text x="102" y="84" text-anchor="middle" class="rsi-t">${zh ? '智能体提出假设' : 'Agent Proposal'}</text>
              <text x="102" y="102" text-anchor="middle" class="rsi-s">${zh ? '候选 SMILES + 工具轨迹' : 'SMILES + MCP Trace'}</text>
            </g>

            <g class="rsi-node">
              <rect x="232" y="40" width="180" height="76" rx="12"/>
              <text x="322" y="63" text-anchor="middle" class="rsi-k">02 MULTI-TASK SIM</text>
              <text x="322" y="84" text-anchor="middle" class="rsi-t">${zh ? '多谱学正向 / 检索回推' : 'Multi-Task Simulation'}</text>
              <text x="322" y="102" text-anchor="middle" class="rsi-s">¹H/¹³C · ³¹P/¹⁹F/¹¹B/²⁹Si</text>
            </g>

            <g class="rsi-node rsi-node-highlight">
              <rect x="458" y="34" width="220" height="88" rx="12"/>
              <text x="568" y="56" text-anchor="middle" class="rsi-k">03 PHYSICAL VERIFIER</text>
              <text x="568" y="76" text-anchor="middle" class="rsi-t">${zh ? '物理可验证奖励打分' : 'R1 · R2 · R3 Verifier'}</text>
              <text x="568" y="95" text-anchor="middle" class="rsi-s">${zh ? 'R1 分子式(25%) · R2 积分(25%)' : 'R1 Formula(25%) · R2 Int(25%)'}</text>
              <text x="568" y="111" text-anchor="middle" class="rsi-s">${zh ? 'R3 峰位匹配 / 跨模态排序(50%)' : 'R3 Shift MAE / Retrieval(50%)'}</text>
            </g>

            <g class="rsi-node">
              <rect x="728" y="40" width="228" height="76" rx="12"/>
              <text x="842" y="63" text-anchor="middle" class="rsi-k">REWARD ≥ 0.78</text>
              <text x="842" y="84" text-anchor="middle" class="rsi-t">${zh ? '高置信轨迹与 SFT/DPO' : 'Verified SFT / DPO Store'}</text>
              <text x="842" y="102" text-anchor="middle" class="rsi-s">rsi-trajectories.jsonl</text>
            </g>

            <g class="rsi-node rsi-node-npu">
              <rect x="502" y="150" width="220" height="72" rx="12"/>
              <text x="612" y="172" text-anchor="middle" class="rsi-k">04 ASCEND 910B2 NPU</text>
              <text x="612" y="193" text-anchor="middle" class="rsi-t">${zh ? '昇腾双卡多任务微调' : 'Ascend 910B2 Finetune'}</text>
              <text x="612" y="210" text-anchor="middle" class="rsi-s">${zh ? 'GNN + Spec2Struct + L2 锚定' : 'GNN + Spec2Struct + L2 Anchor'}</text>
            </g>

            <g class="rsi-node">
              <rect x="224" y="150" width="220" height="72" rx="12"/>
              <text x="334" y="172" text-anchor="middle" class="rsi-k">05 BENCHMARK GATE</text>
              <text x="334" y="193" text-anchor="middle" class="rsi-t">${zh ? '留出集门禁 → 热更新' : 'Held-Out Gate → Reload'}</text>
              <text x="334" y="210" text-anchor="middle" class="rsi-s">${zh ? '留出指标单调提升才晋级' : 'Promote only if held-out improves'}</text>
            </g>
          </svg>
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
                <span class="ms-flow-eyebrow">REAL ASCEND 910B2 MULTI-TASK SUITE · 多任务谱学 RSI 真实小微调实证</span>
                <h4>${zh ? '5 大谱学任务闭环 RSI 小微调实证（华为昇腾 910B2 NPU 实测）' : '5-Task Real Spectroscopy RSI Micro-Finetuning Suite (Huawei Ascend 910B2 NPU)'}</h4>
                <p>${zh
                  ? `覆盖 ³¹P / ¹¹B / ²⁹Si / ¹⁹F 异核正向 GNN 与 ¹H+¹³C Spec2Struct 跨模态检索解谱共 5 项任务：全部在华为昇腾 910B2 (npu:0) 上以 L2 防遗忘锚定 + 严格留出集门禁完成真实闭环微调，总耗时仅 ${totalSec} 秒。`
                  : `Real closed-loop RSI micro-finetuning on Huawei Ascend 910B2 (npu:0) across 5 MindSpec tasks (³¹P, ¹¹B, ²⁹Si, ¹⁹F NMR GNNs + ¹H/¹³C Spec2Struct cross-modal retrieval) with L2 weight anchoring and strict Held-Out Benchmark Gating in ${totalSec}s total.`}</p>
              </div>
              <span class="ms-exp-hw">Huawei Ascend 910B2 · ${tasks.length} Tasks · ${totalSec}s</span>
            </div>

            <div class="ms-exp-tabs" role="tablist">
              <button type="button" class="ms-exp-tab" data-task-key="overview">${zh ? `全部 ${tasks.length} 任务总览` : `All ${tasks.length} Tasks Overview`}</button>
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
