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

    set("#ms-guide-title", "核心能力", "Capabilities");
    set("#guide-workbench", "打开工作台 ↗", "Open workspace ↗");
    set("#ms-g1-t", "从结构预测波谱", "Predict spectra");
    set("#ms-g1-p", "输入分子结构，选择谱种和实验条件，查看预测结果。", "Choose a structure, method and conditions to preview the predicted spectrum.");
    set("#ms-g2-t", "实验峰归属", "Assign peaks");
    set("#ms-g2-p", "用丁腈的 HSQC 实验峰，查看每个交叉峰对应的碳原子。", "Match each measured HSQC cross-peak of butanenitrile to a carbon atom.");
    set("#ms-g3-t", "查谱与比对", "Find and compare spectra");
    set("#ms-g3-p", "按 SMILES 查找实测谱，逐峰比较实验值与预测值。", "Find spectra by SMILES and compare measured and predicted peaks.");
    const prompt=zh?"请将丁腈的 HSQC 实验交叉峰归属到碳原子。":"Assign the measured HSQC cross-peaks of butanenitrile to carbon atoms. ";
    const inputs={smiles:"CCCC#N",solvent:"CDCl3",hsqc_peaks:[[13.3,1.081],[19.04,1.699],[19.26,2.339]]};
    for(const a of document.querySelectorAll("a.hsqc-example"))a.href="app/?prompt="+encodeURIComponent(prompt+JSON.stringify(inputs));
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
