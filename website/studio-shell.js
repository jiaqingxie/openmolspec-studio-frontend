(() => {
  const TAB_KEYS = ["chat", "workbench", "rsi"];

  function isZh() {
    return (document.documentElement.lang || "").toLowerCase().startsWith("zh");
  }

  function setStudioTab(tab, opts = {}) {
    if (!TAB_KEYS.includes(tab)) tab = "chat";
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

  function sendToAgentChat(promptText) {
    setStudioTab("chat", { scroll: true });
    const trySend = (attempt = 0) => {
      const input = document.querySelector("#ms-chat-input, .ms-chat-composer textarea");
      const sendBtn = document.querySelector("#ms-chat-send, .ms-send-btn");
      if (input && sendBtn) {
        input.value = promptText;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        setTimeout(() => sendBtn.click(), 60);
      } else if (attempt < 15) {
        setTimeout(() => trySend(attempt + 1), 120);
      }
    };
    trySend();
  }

  function triggerRsiDemo() {
    setStudioTab("rsi", { scroll: true });
    const tryRun = (attempt = 0) => {
      const btn = document.getElementById("rsi-run-btn");
      if (btn && !btn.disabled) {
        btn.click();
      } else if (attempt < 15) {
        setTimeout(() => tryRun(attempt + 1), 120);
      }
    };
    tryRun();
  }

  function renderStudioCopy() {
    const zh = isZh();
    const mapText = (sel, zhTxt, enTxt) => {
      const el = document.querySelector(sel);
      if (el) el.textContent = zh ? zhTxt : enTxt;
    };
    const mapPlaceholder = (sel, zhTxt, enTxt) => {
      const el = document.querySelector(sel);
      if (el) el.setAttribute("placeholder", zh ? zhTxt : enTxt);
    };

    mapPlaceholder(
      "#ms-omni-input",
      "输入 SMILES、中文分子名，或直接问：预测乙醇 (CCO) 的 13C NMR 碳谱…",
      "Enter SMILES, molecule name, or ask: Predict 13C NMR of ethanol (CCO)…"
    );
    mapText("#ms-omni-submit", "立即解析 →", "Analyze →");
    mapText('[data-omni-preset="cco13c"]', "⚡ 乙醇 ¹³C 碳谱（<0.1s）", "⚡ Ethanol ¹³C (<0.1s)");
    mapText('[data-omni-preset="ibu1h"]', "📊 布洛芬 ¹H + 18H 积分", "📊 Ibuprofen ¹H + Integrals");
    mapText('[data-omni-preset="workbench"]', "🧪 打开专业工作台", "🧪 Open Workbench");
    mapText('[data-omni-preset="rsi"]', "♻️ 阿司匹林 RSI 闭环打分", "♻️ Aspirin RSI Verifier");

    mapText('[data-studio-tab="chat"] .tab-title', "AI 谱学助手", "AI Spectroscopy Chat");
    mapText('[data-studio-tab="chat"] .tab-sub', "像 Gemini 一样自然对话", "Chat naturally like Gemini");
    mapText('[data-studio-tab="workbench"] .tab-title', "专业工作台", "Pro Workbench");
    mapText('[data-studio-tab="workbench"] .tab-sub', "多核 NMR · HSQC · MS · IR", "Multi-nucleus · HSQC · MS · IR");
    mapText('[data-studio-tab="rsi"] .tab-title', "RSI 物理闭环", "RSI Closed Loop");
    mapText('[data-studio-tab="rsi"] .tab-sub', "R1/R2/R3 实时验算", "Live R1/R2/R3 verifier");

    mapText("#ms-studio-badge", "书生·析微 · ¹H/¹³C 热池就绪", "MindSpec · ¹H/¹³C Warm Pool Ready");
    mapText("#ms-sidebar-new", "+ 新建对话", "+ New Chat");
    mapText("#ms-sb-cat-1", "常用快速预测", "Quick Predictions");
    mapText("#ms-sb-cat-2", "杂核与二维谱（有机所常用）", "Heteronuclei & 2D HSQC");
    mapText("#ms-sb-cat-3", "模型与 API 说明", "Model & API Mode");
    mapText(
      "#ms-sb-api-note",
      "默认内置热推理引擎，无需 Key 即可秒出结果；点击对话栏右上角「API 设置」可接入你的 hapiopen.cc / DeepSeek Key。",
      "Built-in warm engine runs instantly with no key. Open API Settings in the chat bar to use your own OpenAI/DeepSeek key."
    );
    mapText("#ms-wb-step-1", "① 左侧选择谱学任务", "① Pick a workflow");
    mapText("#ms-wb-step-2", "② 输入 SMILES / 中文名 / 峰表", "② Enter SMILES, name, or peaks");
    mapText("#ms-wb-step-3", "③ 实时查看交互谱图与积分", "③ Inspect spectrum & integrals");

    mapText("#ms-guide-eyebrow", "30 秒上手 · GUIDED WORKFLOW", "30-SECOND START · GUIDED WORKFLOW");
    mapText("#ms-guide-title", "三步完成从分子到可验证波谱", "Three clear steps from structure to verified spectra");
    mapText("#ms-g1-t", "像对话一样输入", "Natural or structured input");
    mapText("#ms-g1-p", "直接输入中文分子名（如布洛芬、阿司匹林）、SMILES、文献峰表文本或统一 JSON，系统自动规范化解析。", "Type a molecule name, SMILES, journal peak string, or JSON—auto-normalized with zero formatting friction.");
    mapText("#ms-g2-t", "毫秒级热池推理 + 积分", "Millisecond warm inference");
    mapText("#ms-g2-p", "常驻内存热推理引擎支持 ¹H（含精确质子积分与裂分）、¹³C（CH₃/CH₂/CH/Cq）、³¹P/¹⁹F/¹¹B/²⁹Si 与 2D HSQC。", "Persistent warm workers compute ¹H (with exact integrals & multiplicity), ¹³C, heteronuclei, and 2D HSQC in milliseconds.");
    mapText("#ms-g3-t", "RSI 物理闭环与昇腾进化", "Physical RSI & Ascend NPU");
    mapText("#ms-g3-p", "用分子式、¹H 积分守恒与正向模拟 MAE 实时打分，沉淀高置信轨迹，无缝衔接华为昇腾 910B2 双卡微调。", "Score candidates with exact formula, ¹H integral balance, and round-trip MAE—feeding lightweight Ascend 910B2 fine-tuning.");

    mapText("#ms-cases-summary", "展开查看 4 组完整多步 MCP 智能体录制案例（含跨溶剂转移与峰指认）", "View 4 recorded multi-step MCP Agent Harness cases");
  }

  function handleHashRouting() {
    const h = (window.location.hash || "").toLowerCase();
    if (h === "#tool" || h === "#tool-hsqc" || h === "#tool-sucrose") {
      setStudioTab("workbench");
    } else if (h === "#rsi") {
      setStudioTab("rsi");
    } else if (h === "#agent-demo" || h === "#studio") {
      setStudioTab("chat");
    }
  }

  function init() {
    // Tab click listeners
    document.querySelectorAll("[data-studio-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setStudioTab(btn.getAttribute("data-studio-tab"));
      });
    });

    // Hero Omni-bar
    const omniForm = document.getElementById("ms-omni-form");
    const omniInput = document.getElementById("ms-omni-input");
    if (omniForm && omniInput) {
      omniForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const q = omniInput.value.trim() || (isZh() ? "预测乙醇 (CCO) 的 13C NMR 碳谱" : "Predict 13C NMR of ethanol (CCO)");
        sendToAgentChat(q);
      });
    }

    // Hero 4 Guided Scenario Pills
    document.querySelectorAll("[data-omni-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.getAttribute("data-omni-preset");
        if (key === "cco13c") {
          sendToAgentChat(isZh() ? "预测乙醇 (CCO) 的 13C NMR 碳谱" : "Predict 13C NMR of ethanol (CCO)");
        } else if (key === "ibu1h") {
          sendToAgentChat(isZh() ? "预测布洛芬的 1H 氢谱和积分" : "Predict 1H NMR and integrals of ibuprofen");
        } else if (key === "workbench") {
          setStudioTab("workbench", { scroll: true });
        } else if (key === "rsi") {
          triggerRsiDemo();
        }
      });
    });

    // Sidebar guided prompt buttons
    document.querySelectorAll("[data-sidebar-prompt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const prompt = isZh()
          ? btn.getAttribute("data-sidebar-prompt-zh") || btn.getAttribute("data-sidebar-prompt")
          : btn.getAttribute("data-sidebar-prompt");
        if (prompt) sendToAgentChat(prompt);
      });
    });

    // Sidebar "+ New Chat" button
    const newBtn = document.getElementById("ms-sidebar-new");
    if (newBtn) {
      newBtn.addEventListener("click", () => {
        const clearBtn = document.querySelector(".ms-clear-btn");
        if (clearBtn) clearBtn.click();
      });
    }

    // Intercept anchor clicks to #tool, #agent-demo, #rsi so they switch the Studio tab smoothly
    document.querySelectorAll('a[href="#tool"], a[href="#tool-hsqc"], a[href="#tool-sucrose"], a[href="#agent-demo"], a[href="#rsi"]').forEach((a) => {
      a.addEventListener("click", (e) => {
        const href = a.getAttribute("href");
        e.preventDefault();
        if (href === "#rsi") {
          setStudioTab("rsi", { scroll: true });
        } else if (href === "#agent-demo") {
          setStudioTab("chat", { scroll: true });
        } else {
          setStudioTab("workbench", { scroll: true });
        }
        history.replaceState(null, "", href);
      });
    });

    renderStudioCopy();
    document.addEventListener("oms:language", renderStudioCopy);
    const obs = new MutationObserver(renderStudioCopy);
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });

    // Default to Chat mode (or hash target)
    setStudioTab("chat");
    handleHashRouting();
    window.addEventListener("hashchange", handleHashRouting);

    window.mindspecStudio = { setStudioTab, sendToAgentChat, triggerRsiDemo };
  }

  document.addEventListener("DOMContentLoaded", init);
})();
