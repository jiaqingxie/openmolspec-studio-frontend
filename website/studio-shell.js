(() => {
  const TAB_KEYS = ["workbench", "chat", "rsi"];

  function isZh() {
    return (document.documentElement.lang || "").toLowerCase().startsWith("zh");
  }

  function setStudioTab(tab, opts = {}) {
    if (!TAB_KEYS.includes(tab)) tab = "workbench";
    document.querySelectorAll("[data-studio-tab]").forEach((btn) => {
      const active = btn.getAttribute("data-studio-tab") === tab;
      btn.setAttribute("aria-selected", active ? "true" : "false");
      btn.classList.toggle("is-active", active);
    });
    document.querySelectorAll("[data-studio-panel]").forEach((panel) => {
      const active = panel.getAttribute("data-studio-panel") === tab;
      panel.hidden = !active;
      panel.classList.toggle("is-active", active);
    });
    if (opts.scroll) {
      const studio = document.getElementById("studio");
      if (studio) studio.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  function updateServiceBadge() {
    const badge = document.getElementById("ms-studio-badge");
    if (!badge) return;
    const live = window.mindspecPortal?.connected;
    const zh = isZh();
    if (!live) {
      badge.textContent = zh ? "正在连接模型服务…" : "Connecting model service…";
      return;
    }
    const tasks = window.mindspecPortal.statusData?.tools || [];
    const hasNmr = ["nmr.forward.1H", "nmr.forward.13C"].every(task => tasks.includes(task));
    badge.textContent = hasNmr
      ? (zh ? "¹H/¹³C 预测可用" : "¹H/¹³C prediction available")
      : (zh ? "模型服务已连接" : "Model service connected");
  }

  function renderStudioCopy() {
    const zh = isZh();
    const set = (sel, zhTxt, enTxt) => {
      const el = document.querySelector(sel);
      if (el) el.textContent = zh ? zhTxt : enTxt;
    };
    const setHtml = (sel, zhHtml, enHtml) => {
      const el = document.querySelector(sel);
      if (el) el.innerHTML = zh ? zhHtml : enHtml;
    };

    setHtml("#portal-title", "分子波谱，<br><em>洞微析理。</em>", "Molecular spectra,<br><em>decoded.</em>");
    set(
      ".hero-description",
      "面向有机化学与波谱解析的统一科学平台——输入 SMILES、中文分子名或实验峰表，毫秒级获得 ¹H 积分裂分、¹³C 碳谱、2D HSQC 指认与 RSI 物理闭环验证。",
      "A unified spectroscopy instrument for organic chemistry—enter a SMILES, name, or measured peaks for millisecond ¹H integrals, ¹³C shifts, 2D HSQC assignments, and RSI closed-loop verification."
    );
    set("#ms-cta-workbench", "打开谱学工作台 →", "Open Workbench →");
    set("#ms-cta-chat", "与智能体对话", "Ask AI Agent");
    set("#ms-proof-1", "实测核磁氢碳谱", "Experimental H/C spectra");
    set("#ms-proof-2", "¹³C 热池推理耗时", "Warm ¹³C inference");
    set("#ms-proof-3", "昇腾 910B2 原生适配", "Ascend 910B2 native");

    set("#ms-studio-title", "在线谱学平台", "Interactive Spectroscopy Studio");
    set("#ms-studio-sub", "工作台预测、自然语言智能体与 RSI 物理闭环验证，同一入口无缝切换。", "Structured workbench, live agent chat, and RSI physical verification in one instrument.");
    set('[data-studio-tab="workbench"] .tab-label', "谱学工作台", "Workbench");
    set('[data-studio-tab="chat"] .tab-label', "智能体对话", "Agent Chat");
    set('[data-studio-tab="rsi"] .tab-label', "RSI 物理闭环", "RSI Closed Loop");

    set("#ms-wb-step-1", "① 选择左侧谱学任务", "① Choose a task");
    set("#ms-wb-step-2", "② 输入 SMILES / 中文分子名 / 峰表", "② Enter SMILES, name, or peaks");
    set("#ms-wb-step-3", "③ 实时查看交互谱图与 ¹H 积分", "③ Inspect spectrum & ¹H integrals");
    updateServiceBadge();
    set("#ms-cases-summary", "展开查看 4 组完整多步 MCP 智能体录制案例", "View 4 recorded multi-step MCP Agent cases");

    set("#ms-guide-eyebrow", "CORE CAPABILITIES · 核心能力", "CORE CAPABILITIES");
    set("#ms-guide-title", "从日常解谱到持续进化的三步闭环", "Three stages from routine analysis to self-improvement");
    set("#ms-g1-t", "统一鲁棒输入", "Robust unified input");
    set("#ms-g1-p", "直接支持 SMILES、中英文常见分子名、文献氢碳谱峰表与统一 JSON，自动清洗标点并规范化结构。", "Accepts SMILES, EN/ZH molecule names, journal peak lists, and unified JSON with automatic normalization.");
    set("#ms-g2-t", "毫秒级热池 + 精确 ¹H 积分", "Millisecond warm pool & ¹H integrals");
    set("#ms-g2-p", "常驻内存模型池覆盖 ¹H（含精确质子积分与裂分）、¹³C（67ms）、³¹P/¹⁹F/¹¹B/²⁹Si 与 2D HSQC。", "Persistent warm workers predict ¹H (with exact integrals & multiplicity), ¹³C (67 ms), heteronuclei, and 2D HSQC.");
    set("#ms-g3-t", "RSI 物理闭环与昇腾 910B2", "Physical RSI & Ascend 910B2");
    set("#rsi-card-title", "四阶段物理可验证自进化飞轮", "4-Stage Verifiable Self-Improvement Flywheel");
    set("#rsi-lbl-1", "闭环验证次数", "Closed-Loop Runs");
    set("#rsi-lbl-2", "平均 Reward", "Mean Reward");
    set("#rsi-lbl-3", "累计在线调用", "Total Online Runs");
    set("#rsi-s1-t", "智能体提出假设", "Hypothesize via Agent Harness");
    set("#rsi-s1-p", "基于实验 NMR / MS / IR 提问生成候选 SMILES 与完整 MCP 工具调用轨迹。", "Proposes candidate SMILES & MCP tool traces from NMR / MS / IR queries.");
    set("#rsi-s2-t", "毫秒级正向波谱模拟", "Forward Spectral Round-Trip");
    set("#rsi-s2-p", "常驻热推理池在 70 ms 内完成 ¹H（含积分）与 ¹³C 化学位移回推模拟。", "Warm Worker Pool simulates ¹H (with integrals) & ¹³C shifts in < 70 ms.");
    set("#rsi-s3-t", "R1 · R2 · R3 物理验证器", "Physical Verifier (R1 · R2 · R3)");
    set("#rsi-s3-p", "联合核对分子式/不饱和度（25%）、¹H 质子积分守恒（25%）与最优峰匹配 MAE（50%）。", "Scores formula/IHD (25%), ¹H integral conservation (25%), and shift MAE (50%).");
    set("#rsi-s4-t", "华为昇腾 910B2 轻量化进化", "Ascend 910B2 NPU Evolution");
    set("#rsi-s4-p", "自动沉淀高置信 SFT 样本与 DPO 偏好对，驱动双卡昇腾 910B2 HCCL 增量微调。", "Exports verified SFT traces & DPO preference pairs for 2× Ascend 910B2 HCCL fine-tuning.");
    set("#ms-g3-p", "结合分子式、¹H 积分守恒与正向模拟 MAE 实时打分，自动沉淀高质量数据供华为昇腾 910B2 轻量化微调。", "Scores every hypothesis via formula, ¹H integral balance, and forward MAE—feeding lightweight Ascend 910B2 fine-tuning.");
  }

  function handleHashRouting() {
    const h = (window.location.hash || "").toLowerCase();
    if (h === "#agent-demo") {
      setStudioTab("chat", { scroll: true });
    } else if (h === "#rsi") {
      setStudioTab("rsi", { scroll: true });
    } else if (h === "#tool" || h === "#tool-hsqc" || h === "#tool-sucrose" || h === "#studio") {
      setStudioTab("workbench");
    }
  }

  function init() {
    document.querySelectorAll("[data-studio-tab]").forEach((btn) => {
      btn.addEventListener("click", () => setStudioTab(btn.getAttribute("data-studio-tab")));
    });

    const ctaWb = document.getElementById("ms-cta-workbench");
    if (ctaWb) ctaWb.addEventListener("click", (e) => { e.preventDefault(); setStudioTab("workbench", { scroll: true }); });
    const ctaChat = document.getElementById("ms-cta-chat");
    if (ctaChat) ctaChat.addEventListener("click", (e) => { e.preventDefault(); setStudioTab("chat", { scroll: true }); });

    document.querySelectorAll('a[href="#tool"], a[href="#tool-hsqc"], a[href="#tool-sucrose"], a[href="#agent-demo"], a[href="#rsi"]').forEach((a) => {
      a.addEventListener("click", (e) => {
        const href = a.getAttribute("href");
        e.preventDefault();
        if (href === "#rsi") setStudioTab("rsi", { scroll: true });
        else if (href === "#agent-demo") setStudioTab("chat", { scroll: true });
        else setStudioTab("workbench", { scroll: true });
        history.replaceState(null, "", href);
      });
    });

    renderStudioCopy();
    window.addEventListener("mindspec:status", updateServiceBadge);
    document.addEventListener("oms:language", renderStudioCopy);
    new MutationObserver(renderStudioCopy).observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

    setStudioTab("workbench");
    handleHashRouting();
    window.addEventListener("hashchange", handleHashRouting);
    window.mindspecStudio = { setStudioTab };
  }

  document.addEventListener("DOMContentLoaded", init);
})();
