/* MindSpec · 书生·析微 — Live Multi-Turn Agent Harness Chat Studio */
(() => {
  'use strict';

  const section = document.getElementById('agent-demo');
  if (!section) return;
  const wrap = section.querySelector('.portal-wrap') || section;
  const showcase = document.getElementById('harness-showcase');

  const zh = () => document.documentElement.lang.toLowerCase().startsWith('zh');
  const t = (en, cn) => (zh() ? cn : en);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };

  // Load ephemeral BYOK settings from sessionStorage (cleared when browser tab closes; NEVER written to server DB)
  const STORE_KEY = 'mindspec_agent_provider_v1';
  function loadProvider() {
    try {
      return JSON.parse(sessionStorage.getItem(STORE_KEY) || '{}');
    } catch {
      return {};
    }
  }
  function saveProvider(obj) {
    try {
      sessionStorage.setItem(STORE_KEY, JSON.stringify(obj));
    } catch {}
  }

  let history = [];
  let previousRunId = null;
  let busy = false;
  let serverStatus = window.mindspecPortal?.statusData || null;
  const defaultBase = () => serverStatus?.default_base_url || 'https://discovery-api.intern-ai.org.cn/v1';
  const defaultModel = () => serverStatus?.default_model || 'Sage-A1.5';

  // Build Chat Studio shell
  const shell = el('div', 'ms-chat-shell');
  shell.id = 'mindspec-agent-chat';

  // Header
  const header = el('div', 'ms-chat-header');
  const titleGroup = el('div', 'ms-chat-title-group');
  const titleEl = el('h3');
  const subEl = el('p');
  titleGroup.append(titleEl, subEl);

  const actions = el('div', 'ms-chat-header-actions');
  const statusBadge = el('span', 'ms-chat-badge');
  const statusDot = el('i');
  const statusText = el('span');
  statusBadge.append(statusDot, statusText);
  const apiToggle = el('button', 'ms-chat-hdr-btn');
  apiToggle.type = 'button';
  const clearBtn = el('button', 'ms-chat-hdr-btn');
  clearBtn.type = 'button';
  actions.append(statusBadge, apiToggle, clearBtn);
  header.append(titleGroup, actions);

  // Collapsible API Settings Drawer
  const drawer = el('div', 'ms-api-drawer');
  drawer.hidden = true;
  const grid = el('div', 'ms-api-grid');
  const saved = loadProvider() || {};
  let providerEdited = Boolean(saved.base_url || saved.model || saved.api_key);
  grid.addEventListener('input', () => { providerEdited = true; });

  const baseLabel = el('label');
  const baseSpan = el('span');
  const baseInput = el('input');
  baseInput.type = 'url';
  baseInput.placeholder = defaultBase();
  baseInput.value = saved.base_url || defaultBase();
  baseLabel.append(baseSpan, baseInput);

  const modelLabel = el('label');
  const modelSpan = el('span');
  const modelInput = el('input');
  modelInput.type = 'text';
  modelInput.placeholder = defaultModel();
  modelInput.value = saved.model || defaultModel();
  modelLabel.append(modelSpan, modelInput);

  const keyLabel = el('label');
  const keySpan = el('span');
  const keyInput = el('input');
  keyInput.type = 'password';
  keyInput.autocomplete = 'off';
  keyInput.placeholder = 'sk-...';
  keyInput.value = saved.api_key || '';
  keyLabel.append(keySpan, keyInput);

  grid.append(baseLabel, modelLabel, keyLabel);
  const drawerFoot = el('div', 'ms-api-drawer-foot');
  const drawerNote = el('span');
  const saveBtn = el('button', 'ms-chip');
  saveBtn.type = 'button';
  drawerFoot.append(drawerNote, saveBtn);
  drawer.append(grid, drawerFoot);

  apiToggle.onclick = () => {
    drawer.hidden = !drawer.hidden;
  };
  const readProvider = () => ({
    base_url: baseInput.value.trim() || defaultBase(),
    model: modelInput.value.trim() || defaultModel(),
    api_key: keyInput.value.trim(),
  });
  const persistSettings = () => {
    providerEdited = true;
    const prov = readProvider();
    baseInput.value = prov.base_url;
    modelInput.value = prov.model;
    saveProvider(prov);
    updateBadge();
    saveBtn.textContent = t('Saved ✓', '已保存 ✓');
    setTimeout(() => localize(), 1400);
  };
  saveBtn.onclick = persistSettings;

  // Message Feed
  const feed = el('div', 'ms-chat-feed');
  feed.setAttribute('aria-live', 'polite');

  // Quick-Start Prompt Chips
  const quickPrompts = [
    {
      en: 'Predict ¹H NMR + integrals of aspirin',
      zh: '预测阿司匹林的 ¹H NMR 氢谱和积分',
      promptEn: 'Predict the 1H NMR chemical shifts and proton integrals of aspirin in CDCl3.',
      promptZh: '预测阿司匹林在 CDCl3 中的 1H NMR 化学位移和质子积分。',
    },
    {
      en: 'Predict ¹³C NMR of ethanol (CCO)',
      zh: '预测乙醇 (CCO) 的 ¹³C 碳谱',
      promptEn: 'Predict the 13C NMR spectrum of ethanol (CCO).',
      promptZh: '预测乙醇 (CCO) 的 13C NMR 碳谱。',
    },
    {
      en: 'Predict HSQC of butanenitrile',
      zh: '预测丁腈的 HSQC 交叉峰',
      promptEn: 'Predict the 1H-13C HSQC cross-peaks of butanenitrile (CCCC#N) in CDCl3.',
      promptZh: '预测丁腈 (CCCC#N) 在 CDCl3 中的 1H-13C HSQC 交叉峰。',
    },
    {
      en: 'Assign quercetin 14 ¹³C peaks',
      zh: '指认槲皮素 14 个实测碳峰',
      promptEn: 'Assign the 14 measured 13C peaks of quercetin in CD3OD: {"smiles":"O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12","nucleus":"13C","solvent":"CD3OD","peaks_ppm":[94.5,98.2,103,115,115.6,121.9,124.5,135.7,145,147.8,156.1,160.7,163.9,176.8]}',
      promptZh: '请指认槲皮素在 CD3OD 中的 14 个实测碳峰：{"smiles":"O=c1c(O)c(-c2ccc(O)c(O)c2)oc2cc(O)cc(O)c12","nucleus":"13C","solvent":"CD3OD","peaks_ppm":[94.5,98.2,103,115,115.6,121.9,124.5,135.7,145,147.8,156.1,160.7,163.9,176.8]}',
    },
  ];
  const promptRow = el('div', 'ms-chat-prompts');
  const promptBtns = quickPrompts.map(item => {
    const b = el('button', 'ms-chip');
    b.type = 'button';
    b.onclick = () => {
      if (busy) return;
      input.value = zh() ? item.promptZh : item.promptEn;
      sendMessage();
    };
    promptRow.append(b);
    return { btn: b, item };
  });

  // Composer
  const composer = el('div', 'ms-chat-composer');
  const input = el('textarea');
  input.id = 'ms-chat-input';
  input.rows = 2;
  const sendBtn = el('button', 'ms-chat-send ms-send-btn');
  sendBtn.id = 'ms-chat-send';
  sendBtn.type = 'button';
  composer.append(input, sendBtn);

  shell.append(header, drawer, feed, promptRow, composer);
  if (showcase && showcase.parentNode === wrap) {
    wrap.insertBefore(shell, showcase);
  } else {
    wrap.prepend(shell);
  }

  function renderMarkdownLite(text) {
    const frag = document.createDocumentFragment();
    const lines = String(text || '').split(/\r?\n/);
    let list = null;
    const inline = line => {
      const span = document.createElement('span');
      const parts = line.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
      for (const part of parts) {
        if (part.startsWith('**') && part.endsWith('**')) {
          span.append(el('strong', '', part.slice(2, -2)));
        } else if (part.startsWith('`') && part.endsWith('`')) {
          span.append(el('code', '', part.slice(1, -1)));
        } else if (part) {
          span.append(document.createTextNode(part));
        }
      }
      return span;
    };
    for (const raw of lines) {
      const line = raw.trim();
      if (!line) {
        list = null;
        continue;
      }
      if (line.startsWith('- ') || line.startsWith('* ')) {
        if (!list) {
          list = document.createElement('ul');
          frag.append(list);
        }
        const li = document.createElement('li');
        li.append(inline(line.slice(2)));
        list.append(li);
      } else {
        list = null;
        const p = document.createElement('p');
        p.append(inline(line));
        frag.append(p);
      }
    }
    return frag;
  }

  function appendMessage(role, content) {
    const box = el('div', `ms-msg ms-msg-${role}`);
    const roleLbl = el('div', 'ms-msg-role', role === 'user' ? t('You', '你') : t('MindSpec Agent Harness', '书生·析微 智能体'));
    const bubble = el('div', 'ms-msg-bubble');
    const harnessBox = el('div', 'ms-harness-bar');
    harnessBox.hidden = true;
    const reasonBox = el('details', 'ms-reasoning-box');
    reasonBox.hidden = true;
    const reasonSum = el('summary', '', t('Model reasoning', '模型思考过程'));
    const reasonPre = el('div', 'ms-reasoning-body');
    reasonBox.append(reasonSum, reasonPre);
    const toolsBox = el('div', 'ms-msg-tools');
    const bodyBox = el('div', 'ms-msg-body');
    const visualBox = el('div', 'ms-msg-visual');
    visualBox.hidden = true;
    const metaBox = el('div', 'ms-msg-meta');
    if (content) bodyBox.append(renderMarkdownLite(content));
    if (role === 'assistant') {
      bubble.append(harnessBox, reasonBox, toolsBox, bodyBox, visualBox, metaBox);
    } else {
      bubble.append(bodyBox);
    }
    box.append(roleLbl, bubble);
    feed.append(box);
    feed.scrollTop = feed.scrollHeight;
    return { box, harnessBox, reasonBox, reasonPre, toolsBox, bodyBox, visualBox, metaBox };
  }

  function seedWelcome() {
    feed.replaceChildren();
    appendMessage(
      'assistant',
      t(
        'Welcome to **MindSpec Agent Harness**. Ask me to predict **¹H NMR (with integrals)**, **¹³C / ³¹P / ¹⁹F / ¹¹B / ²⁹Si NMR**, **2D HSQC**, or **peak-to-atom assignments** — I will invoke the live MCP spectroscopy tools and render interactive spectra directly here.\n- Works immediately in **Direct Harness** mode, or click **API Settings** above to connect your own TokenPlan / OpenAI-compatible API key for multi-step LLM reasoning.',
        '欢迎使用 **书生·析微（MindSpec）智能体对话工作台**。你可以直接让我预测 **¹H 氢谱（含积分与裂分）**、**¹³C / ³¹P / ¹⁹F / ¹¹B / ²⁹Si 核磁**、**2D HSQC** 或进行 **实测峰位指认**，系统会实时调用 MCP 谱学工具并在此直接绘制交互谱图。\n- 开箱支持 **MindSpec 直连工具模式**；点击右上角 **API 设置** 填入你的 端砚 TokenPlan / OpenAI 兼容 API Key，即可启用完整多步大模型智能体规划。'
      )
    );
  }

  function updateBadge() {
    const portal = window.mindspecPortal;
    const connected = Boolean(portal?.connected);
    const hasByok = Boolean(keyInput.value.trim());
    const hasServerLlm = Boolean(serverStatus?.server_llm_configured);
    if (!connected) {
      statusText.textContent = t('Connecting service…', '正在连接服务…');
      statusDot.style.background = '#f59e0b';
      return;
    }
    if (serverStatus?.agent_available === false) {
      statusText.textContent = t('Agent offline · Tools available', '智能体离线，谱学工具可用');
      statusDot.style.background = '#f59e0b';
      return;
    }
    statusDot.style.background = '#5ce6d0';
    if (hasByok) {
      statusText.textContent = t(`BYOK LLM · ${modelInput.value.trim() || 'custom'}`, `自定义 API · ${modelInput.value.trim() || '已配置'}`);
    } else if (hasServerLlm) {
      statusText.textContent = t(`Live LLM · ${serverStatus.model}`, `大模型在线 · ${serverStatus.model}`);
    } else {
      statusText.textContent = t('Direct Harness Online (Click API Settings for LLM)', '直连工具在线（可配 API 开启大模型）');
    }
  }

  function localize() {
    titleEl.textContent = t('Live Agent Harness Chat', 'MindSpec 智能体实时对话');
    subEl.textContent = t(
      'Multi-turn spectroscopy assistant wired to live MCP tools, warm inference workers, and optional BYOK LLM API.',
      '多轮谱学对话窗口，直连 MCP 工具链与常驻推理引擎，支持自带 端砚 TokenPlan / OpenAI API Key。'
    );
    apiToggle.textContent = t('⚙ API Settings', '⚙ API 设置');
    clearBtn.textContent = t('Clear', '清空对话');
    baseSpan.textContent = t('API Base URL', 'API 接口地址 (Base URL)');
    modelSpan.textContent = t('Model ID', '模型名称 (Model)');
    keySpan.textContent = t('API Key (browser session only)', 'API Key（仅存当前浏览器会话）');
    drawerNote.textContent = t(
      'Your API key is kept strictly in browser sessionStorage and is never stored in server databases or traces.',
      '你的 API Key 仅保存在本地浏览器会话中，服务端绝不落盘或写入日志。'
    );
    saveBtn.textContent = t('Save API Settings', '保存设置');
    input.placeholder = t(
      'Ask MindSpec Harness… e.g. "Predict 1H NMR + integrals of aspirin" or paste SMILES / peaks (Enter to send)',
      '向书生·析微提问… 例如“预测阿司匹林的 1H 氢谱和积分”或直接粘贴 SMILES / 实测峰表（回车发送）'
    );
    sendBtn.textContent = busy ? t('Running…', '运行中…') : t('Send ↗', '发送 ↗');
    promptBtns.forEach(({ btn, item }) => {
      btn.disabled = busy;
      btn.textContent = zh() ? item.zh : item.en;
    });
    updateBadge();
  }

  async function sendMessage() {
    if (busy) return;
    const text = input.value.trim();
    if (!text) return;
    const portal = window.mindspecPortal;
    if (!portal) {
      appendMessage('assistant', t('Model service is not configured yet.', '模型服务尚未配置，请稍后重试。'));
      return;
    }
    busy = true;
    sendBtn.disabled = true;
    clearBtn.disabled = true;
    input.value = '';
    localize();

    appendMessage('user', text);
    const reply = appendMessage('assistant', '');
    reply.bodyBox.textContent = t('Submitting to MindSpec Agent Harness…', '正在提交至 MindSpec 智能体…');
    const started = performance.now();

    const payload = {
      kind: 'agent',
      prompt: text,
      history: history.slice(-8),
      ...(previousRunId ? { previous_run_id: previousRunId } : {}),
    };
    if (keyInput.value.trim()) {
      payload.provider = readProvider();
    }

    let id, job;
    try {
      const submitted = await portal.request('/api/runs', payload);
      id = submitted.id;
      const renderStages = (events, liveStream, status) => {
        const done = status === 'completed' || status === 'failed';
        const stages = (events || []).filter(e => e.type === 'harness_stage').map(e => e.data || {});
        const toolsStarted = (events || []).filter(e => e.type === 'tool_start').length;
        const toolsDone = (events || []).filter(e => e.type === 'tool_end').length;
        if (!stages.length && !toolsStarted && !liveStream) return;
        reply.harnessBox.hidden = false;
        reply.harnessBox.replaceChildren();
        for (const st of stages) {
          const item = el('div', 'ms-h-step is-done');
          item.append(
            el('span', 'ms-h-tag', `0${st.step} ${st.title || st.key}`),
            el('span', 'ms-h-val', st.summary || '')
          );
          reply.harnessBox.append(item);
        }
        if (toolsStarted > 0) {
          const item = el('div', 'ms-h-step ' + (done || toolsDone >= toolsStarted ? 'is-done' : 'is-running'));
          item.append(
            el('span', 'ms-h-tag', t('03 MCP Tools', '03 MCP 工具')),
            el('span', 'ms-h-val', `${toolsDone}/${toolsStarted} ${toolsDone >= toolsStarted ? t('done', '已完成') : done ? t('finished · errors', '已结束 · 有失败') : t('running…', '运行中…')}`)
          );
          reply.harnessBox.append(item);
        }
        if (liveStream && (liveStream.streaming || liveStream.content || liveStream.reasoning)) {
          const item = el('div', 'ms-h-step ' + (done ? 'is-done' : 'is-running'));
          item.append(
            el('span', 'ms-h-tag', t('04 LLM Stream', '04 模型实时输出')),
            el('span', 'ms-h-val', done ? (liveStream.model || 'Done') : `${liveStream.model || 'LLM'} ${zh() ? '流式生成中…' : 'streaming…'}`)
          );
          reply.harnessBox.append(item);
        }
      };

      let pollErrors = 0;
      for (let tick = 0; ; tick++) {
        try {
          job = await portal.request('/api/runs/' + id + '?poll=' + Date.now());
          pollErrors = 0;
        } catch (error) {
          const retryable = portal.retryable?.(error) ?? ['TimeoutError', 'AbortError', 'TypeError', 'SyntaxError'].includes(error.name);
          if (!retryable || ++pollErrors > 6) throw new Error(`${error.message} · ${id}`);
          reply.bodyBox.textContent = t('Reconnecting to this run…', '正在重新连接此任务…');
          await new Promise(resolve => setTimeout(resolve, Math.min(1000 * 2 ** pollErrors, 8000)));
          continue;
        }
        const evs = job.events || [];
        if (evs.length) {
          portal.renderEvents(evs.filter(e => e.type !== 'harness_stage'), reply.toolsBox, job.status);
        }
        const live = job.live_stream || null;
        renderStages(evs, live, job.status);
        window.dispatchEvent(new CustomEvent('mindspec:harness-flow', {
          detail: {
            phase: job.status,
            stages: evs.filter(e => e.type === 'harness_stage').map(e => e.data || {}),
            tools: evs.filter(e => e.type === 'tool_end').map(e => ({ name: e.data?.name || 'tool', ms: e.data?.elapsed_seconds != null ? Math.round(e.data.elapsed_seconds * 1000) : null })),
            streaming: Boolean(live?.streaming),
            done: job.status === 'completed' || job.status === 'failed',
            model: job.result?.model || live?.model || '',
          }
        }));

        if (live?.reasoning) {
          reply.reasonBox.hidden = false;
          reply.reasonBox.open = job.status !== 'completed';
          reply.reasonPre.textContent = live.reasoning;
        }

        const elapsed = ((performance.now() - started) / 1000).toFixed(1);
        if (job.status === 'completed' || (job.status === 'failed' && job.result?.answer)) {
          reply.reasonBox.hidden = !job.result?.reasoning;
          reply.reasonBox.open = false;
          reply.reasonPre.textContent = job.result?.reasoning || '';
          reply.bodyBox.classList.remove('is-streaming');
          reply.bodyBox.replaceChildren(renderMarkdownLite(job.result?.answer || t('Done.', '已完成。')));
          const multiResults = Array.isArray(job.result?.results) && job.result.results.length
            ? job.result.results
            : (job.result?.result ? [job.result.result] : []);
          if (multiResults.length) {
            reply.visualBox.hidden = false;
            reply.visualBox.replaceChildren();
            for (const one of multiResults) {
              if (!one) continue;
              const panel = document.createElement('div');
              panel.style.marginBottom = multiResults.length > 1 ? '18px' : '0';
              portal.renderResult(one, panel);
              reply.visualBox.append(panel);
            }
          }
          const modelName = job.result?.model || 'MindSpec Harness';
          const status = job.status === 'failed' ? t('Unfinished tasks · ', '有任务未完成 · ') : '';
          reply.metaBox.textContent = `${status}${modelName} · ${elapsed} s · ${job.result?.transport || 'MCP'}`;
          if (job.status === 'failed' && multiResults.length) {
            const save = el('button', 'button-secondary', t('Download partial results and trace', '下载已有结果与调用记录'));
            save.type = 'button';
            save.onclick = () => portal.downloadRun(job);
            reply.metaBox.append(' ', save);
          }
          if (job.result?.tasks?.length || job.result?.clarification_kind || job.result?.has_spectra === true || job.status === 'failed') previousRunId = id;
          history.push({ role: 'user', content: text }, { role: 'assistant', content: job.result?.answer || '' });
          feed.scrollTop = feed.scrollHeight;
          break;
        }
        if (job.status === 'failed') {
          previousRunId = id;
          throw new Error(job.error || 'Agent run failed');
        }
        if (live?.content) {
          reply.bodyBox.classList.add('is-streaming');
          reply.bodyBox.replaceChildren(renderMarkdownLite(live.content));
          feed.scrollTop = feed.scrollHeight;
        } else if (live?.reasoning) {
          reply.bodyBox.textContent = t(`${live.model || "LLM"} reasoning… ${elapsed} s`, `${live.model || "模型"} 正在思考… ${elapsed} s`);
        } else {
          reply.bodyBox.textContent = t(`Running MindSpec Harness… ${elapsed} s`, `正在运行 书生·析微 Harness… ${elapsed} s`);
        }
        await new Promise(r => setTimeout(r, tick < 30 ? 160 : tick < 100 ? 320 : 1000));
      }
    } catch (err) {
      reply.bodyBox.classList.remove('is-streaming');
      const reason = !id && !portal.connected
        ? t('Could not connect to the model service. Try again when it reconnects.', '暂时无法连接模型服务，请在恢复连接后重试。')
        : !id && portal.statusData?.agent_available === false
          ? t('The agent is offline. The spectroscopy tools are available.', '智能体离线，仍可使用谱学工具。')
          : err.message || String(err);
      reply.bodyBox.replaceChildren(el('p', 'error-text', reason));
      reply.reasonBox.hidden = true;
      if (!id && !input.value) input.value = text;
      if (!job || !['completed', 'failed'].includes(job.status)) {
        reply.harnessBox.hidden = true;
        reply.toolsBox.replaceChildren();
        window.dispatchEvent(new CustomEvent('mindspec:harness-flow', {
          detail: { phase: id ? 'disconnected' : 'unconfirmed', done: true }
        }));
        if (id) {
          const link = el('a', 'tool-note', t('Check this run without resubmitting', '查看原任务，无需重复提交'));
          link.href = '#run-' + id;
          link.target = '_blank';
          link.rel = 'noopener';
          reply.metaBox.append(link);
        }
      }
    } finally {
      busy = false;
      sendBtn.disabled = false;
      clearBtn.disabled = false;
      localize();
      feed.scrollTop = feed.scrollHeight;
    }
  }

  sendBtn.onclick = sendMessage;
  clearBtn.onclick = () => {
    if (busy) return;
    history = [];
    previousRunId = null;
    seedWelcome();
    window.dispatchEvent(new CustomEvent('mindspec:harness-flow', { detail: { phase: 'idle' } }));
  };
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      sendMessage();
    }
  });

  window.addEventListener('mindspec:status', e => {
    serverStatus = e.detail?.status || null;
    if (!providerEdited) {
      baseInput.value = baseInput.placeholder = defaultBase();
      modelInput.value = modelInput.placeholder = defaultModel();
    }
    updateBadge();
  });

  window.mindspecOpenChatWith = promptText => {
    input.value = promptText;
    shell.scrollIntoView({ behavior: 'smooth', block: 'start' });
    input.focus();
  };

  seedWelcome();
  localize();
  new MutationObserver(localize).observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
})();
