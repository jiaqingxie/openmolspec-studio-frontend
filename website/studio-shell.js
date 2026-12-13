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

    setHtml("#portal-title", "一个分子，<br><em>多种波谱。</em>", "One molecule.<br><em>Many spectra.</em>");
    set(".hero-description", "输入结构，预测核磁、红外、拉曼和质谱等数据。也可以上传实验谱图，指认峰位、筛选候选结构。", "Predict spectra, assign peaks and compare candidate structures using a molecule or an experimental spectrum.");
    set("#ms-cta-workbench", "打开工作台 →", "Open workspace →");
    set("#ms-cta-chat", "选择谱种 ↓", "Choose a method ↓");
    set("#ms-nav-app", "工作台", "Workspace");
    set("#ms-nav-cap", "核心能力", "Capabilities");
    set("#ms-nav-lab", "谱学实验台", "Spectroscopy lab");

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
