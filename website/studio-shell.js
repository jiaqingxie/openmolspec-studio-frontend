(() => {
  function isZh() {
    return (document.documentElement.lang || "").toLowerCase().startsWith("zh");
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

    setHtml(
      "#portal-title",
      "分子波谱，<br><em>洞微析理。</em>",
      "Molecular spectra,<br><em>decoded.</em>",
    );
    set(".hero-description", "画出分子或输入实验峰表，用 MindSpec 预测波谱、指认峰位，查找可供比对的实验数据。", "Draw a molecule or enter a peak list to predict spectra, assign peaks and find experimental data for comparison.");
    set("#ms-cta-workbench", "进入独立谱学空间 →", "Launch MindSpec App →");
    set("#ms-cta-chat", "接入外部 MCP Agent", "Connect External MCP");

    set("#ms-nav-app", "在线应用", "Web App");
    set("#ms-nav-cap", "核心能力", "Capabilities");

    set("#ms-launch-eyebrow", "MINDSPEC WEB APP · 独立清爽对话工作空间", "MINDSPEC WEB APP · STANDALONE WORKSPACE");
    set("#ms-launch-title", "从一个分子，开始探索", "Start exploring from a single molecule");
    set("#ms-launch-sub", "在工作台画出结构或输入 SMILES，用中文或英文提问。可以旋转分子、放大光谱，逐步查看智能体调用的工具和结果。", "Draw a structure or enter SMILES, then ask a question in English or Chinese. Rotate the molecule, zoom in on a spectrum and inspect each tool result.");
    set("#ms-launch-btn", "打开独立网页端 →", "Open Clean Web App →");
    set("#ms-launch-mcp", "外部 Agent MCP 配置", "External MCP Guide");
    set("#ms-launch-f1", "Ketcher 在线画分子 · 2D / 3D 交互预览", "Ketcher editor · 2D / 3D viewer");
    set("#ms-launch-f2", "谱学工具 · NMR、质谱、IR、拉曼、UV-Vis 与 HPLC", "Spectroscopy tools for NMR, MS, IR, Raman, UV-Vis and HPLC");
    set("#ms-launch-f3", "端砚 TokenPlan 免费算力直连 · 免登录即用（可选自带 API Key）", "Powered by InternAI TokenPlan · Zero-login (Optional BYOK)");
    set("#ms-launch-quick-lbl", "或带入示例问题直接跳转：", "Or jump straight in with an example:");
    set("#ms-q1", "阿司匹林 ¹H 氢谱与积分 →", "Aspirin ¹H NMR + integrals →");
    set("#ms-q2", "丁腈 2D HSQC 交叉峰 →", "Butanenitrile 2D HSQC →");
    set("#ms-q3", "槲皮素 14 峰位原子指认 →", "Quercetin 14-peak assignment →");
    set("#ms-q4", "乙醇 IR / Raman 理论光谱 →", "Ethanol IR / Raman spectra →");

    set("#ms-guide-eyebrow", "CORE CAPABILITIES · 核心能力", "CORE CAPABILITIES");
    set("#ms-guide-title", "从输入结构到核对谱峰", "From molecular structure to peak review");
    set("#ms-g1-t", "输入分子或实验数据", "Enter a molecule or spectrum");
    set("#ms-g1-p", "直接支持手绘结构、SMILES、中英文常见分子名、实验峰表与光谱文件，自动规范化输入并校验边界。", "Accepts drawn structures, SMILES, EN/ZH molecule names, journal peak lists, and CSV/XYZ uploads with automatic validation.");
    set("#ms-g2-t", "预测波谱与指认峰位", "Predict spectra and assign peaks");
    set("#ms-g2-p", "根据结构预测化学位移和 HSQC 交叉峰，或将实验峰与分子中的原子对应起来。", "Predict chemical shifts and HSQC cross-peaks from a structure, or match measured peaks to atoms in the molecule.");
    set("#ms-g3-t", "查看与比对结果", "Review the results");
    set("#ms-g3-p", "放大谱图查看相邻峰，结合分子结构和峰表核对指认结果。", "Zoom in on neighboring peaks and check the assignments against the structure and peak list.");
    set("#ms-footer-note", "分子波谱预测与实验数据检索", "Molecular spectra, predictions and experimental data.");
  }

  function init() {
    renderStudioCopy();
    document.addEventListener("oms:language", renderStudioCopy);
    new MutationObserver(renderStudioCopy).observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["lang"],
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
