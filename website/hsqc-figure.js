(() => {
  'use strict';

  const mount = document.getElementById('molecular-specimen');
  if (!mount) return;
  const dataURL = new URL('assets/specimen/sucrose.json', document.currentScript.src);
  const chinese = () => document.documentElement.lang.toLowerCase().startsWith('zh');
  const t = (en, zh) => (chinese() ? zh : en);
  const html = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const icons = {
    expand: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
    close: '<path d="m5 5 14 14M19 5 5 19"/>',
    reset: '<path d="M4 9a8 8 0 1 1 0 6m0-12v6h6"/>',
    plus: '<path d="M12 4v16M4 12h16"/>',
    minus: '<path d="M4 12h16"/>',
  };
  function iconButton(type) {
    const button = html('button', 'sp-icon');
    button.type = 'button';
    button.innerHTML = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + icons[type] + '</svg>';
    return button;
  }
  function describe(button, label) {
    button.title = label;
    button.setAttribute('aria-label', label);
  }

  // Find protonated carbon sites (C atoms bonded to >= 1 H) so 3D beacons highlight real C-H pairs.
  function extractCHSites(record) {
    const chSites = [];
    for (let i = 0; i < record.atoms.length; i++) {
      if (record.atoms[i][0] !== 'C') continue;
      const hs = [];
      let oCount = 0;
      for (const [a, b] of record.bonds) {
        const other = a === i ? b : b === i ? a : -1;
        if (other < 0) continue;
        if (record.atoms[other][0] === 'H') hs.push(other);
        if (record.atoms[other][0] === 'O') oCount++;
      }
      chSites.push({ cIdx: i, hIndices: hs, oCount });
    }
    // Sort so anomeric CH (2 oxygens + 1 H) comes first, matching hsqcPairs[0] = [94.86, 5.403]
    chSites.sort((a, b) => (b.oCount - a.oCount) || (a.hIndices.length - b.hIndices.length));
    return chSites;
  }

  function buildStage(panel, record) {
    const reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const chSites = extractCHSites(record);
    const protonatedSites = chSites.filter(s => s.hIndices.length > 0);

    // Shared kinetic loop state
    const STEPS = [
      {
        mode: 'hsqc', peakIdx: 0,
        btn: ['01 3D Conformer', '01 3D 构象'],
        bridge: ['3D Conformer', '3D 分子构象', '14 C–H spins', '14 组 C–H 自旋'],
        caption: [
          'Continuous 3D sucrose conformer (C₁₂H₂₂O₁₁): atomic environments govern every shielding tensor.',
          '蔗糖三维构象（C₁₂H₂₂O₁₁）：局部立体化学环境决定每个核的化学屏蔽张量。'
        ],
      },
      {
        mode: 'proton', peakIdx: 0,
        btn: ['02 ¹H + Integral', '02 ¹H 谱+积分'],
        bridge: ['¹H Spin System', '¹H 氢核自旋', '∫ 14H integral', '∫ 14H 实测积分'],
        caption: [
          'Experimental ¹H NMR in D₂O with cumulative integration curve (∫) resolving all 14 non-exchangeable C–H protons.',
          'D₂O 实测 ¹H 氢谱与累积积分曲线（∫），清晰量化全部 14 个非活泼 C–H 质子比例。'
        ],
      },
      {
        mode: 'carbon', peakIdx: 1,
        btn: ['03 ¹³C Shifts', '03 ¹³C 碳谱'],
        bridge: ['¹³C Skeleton', '¹³C 碳骨架', '12 carbon peaks', '12 个碳信号'],
        caption: [
          '12 distinct ¹³C chemical shifts from anomeric C1 (94.9 ppm) and quaternary C2′ (106.4 ppm) to CH₂OH sites.',
          '12 个独立 ¹³C 化学位移，覆盖端基碳 C1（94.9 ppm）、季碳 C2′（106.4 ppm）至羟甲基碳。'
        ],
      },
      {
        mode: 'hsqc', peakIdx: 2,
        btn: ['04 2D HSQC', '04 HSQC 关联'],
        bridge: ['Direct ¹J_CH', '直接碳氢耦合', '11 cross-peaks', '11 个交叉峰'],
        caption: [
          '¹H–¹³C HSQC contours directly couple each proton signal to its bonded carbon on the 3D conformer.',
          '¹H–¹³C HSQC 二维等高线将每个氢信号与三维分子上直接键连的碳位点一一对应。'
        ],
      },
      {
        mode: 'hsqc', peakIdx: 7,
        btn: ['05 Assign Loop', '05 闭环指认'],
        bridge: ['Structure ↔ Spectra', '结构 ↔ 光谱闭环', 'Verified BMRB', 'BMRB 实测校验'],
        caption: [
          'Click any peak or drag the 3D conformer to inspect live structure–spectrum assignments across all modalities.',
          '点击任意谱峰或拖拽三维分子，即可联动查看跨模态结构–谱峰指认闭环。'
        ],
      },
    ];

    let step = 0;
    let mode = 'hsqc';
    let selectedPeak = 0;
    let playing = !reducedMotion;
    let stepElapsed = 0;
    const STEP_MS = 4600;
    let pulsePhase = 0;

    // 1. Top Bar
    const topBar = html('div', 'sp-top-bar');
    const kicker = html('span', 'sp-kicker', 'MINDSPEC · 3D STRUCTURE ↔ SPECTRA');
    const livePill = html('span', 'sp-live-pill');
    const liveDot = html('i');
    const liveText = html('span');
    livePill.append(liveDot, liveText);
    topBar.append(kicker, livePill);
    panel.append(topBar);

    // 2. 3D Model Viewport
    const canvas = html('canvas', 'sp-model-canvas');
    canvas.tabIndex = 0;
    canvas.setAttribute('role', 'img');
    const controls = html('div', 'sp-model-actions');
    const expand = iconButton('expand'), reset = iconButton('reset');
    const minus = iconButton('minus'), plus = iconButton('plus');
    controls.append(minus, plus, reset, expand);
    const title = html('h2', 'sp-name');
    const formulaRow = html('div', 'sp-formula-row');
    const formula = html('span', 'sp-formula', 'C₁₂H₂₂O₁₁');
    const siteBadge = html('span', 'sp-site-badge');
    formulaRow.append(formula, siteBadge);
    const heading = html('div', 'sp-model-heading');
    heading.append(title, formulaRow);
    const hint = html('p', 'sp-model-hint');
    const instructions = html('span', 'sp-visually-hidden');
    instructions.id = 'sp-model-instructions';
    canvas.setAttribute('aria-describedby', instructions.id);
    const legend = html('div', 'sp-legend');
    legend.setAttribute('aria-hidden', 'true');
    for (const element of ['C', 'O', 'H']) {
      const tag = html('span', 'sp-element sp-atom-' + element, element);
      legend.append(tag);
    }
    const viewport = html('div', 'sp-model-pane');
    viewport.append(canvas, heading, controls, legend, hint, instructions);
    panel.append(viewport);

    const dialog = html('dialog', 'sp-model-dialog');
    document.body.append(dialog);
    const context = canvas.getContext('2d');
    let renderStyle = 'ceramic'; // 'ceramic' | 'spacefill' | 'crystal'
    const styleBar = html('div', 'sp-style-bar');
    const styleDefs = [
      { id: 'ceramic', zh: '瓷釉球棍', en: 'Ceramic' },
      { id: 'spacefill', zh: '空间填充', en: 'Spacefill' },
      { id: 'crystal', zh: '光晕晶格', en: 'Crystal' },
    ];
    const styleBtns = styleDefs.map(s => {
      const b = html('button', 'sp-style-btn' + (s.id === renderStyle ? ' is-active' : ''), (document.documentElement.lang || '').toLowerCase().startsWith('zh') ? s.zh : s.en);
      b.type = 'button';
      b.dataset.styleId = s.id;
      b.onclick = () => {
        renderStyle = s.id;
        styleBtns.forEach(x => x.classList.toggle('is-active', x.dataset.styleId === renderStyle));
        draw3D();
      };
      styleBar.append(b);
      return b;
    });
    viewport.append(styleBar);

    const palettes = {
      ceramic: {
        C: { radius: .34, spec: '#f8fafc', light: '#64748b', face: '#273449', shadow: '#0b1120', rim: 'rgba(56,189,248,0.45)', bondHi: '#94a3b8', bondMid: '#334155', bondLo: '#0f172a' },
        O: { radius: .36, spec: '#ffffff', light: '#fda4af', face: '#e11d48', shadow: '#6b0f22', rim: 'rgba(251,113,133,0.45)', bondHi: '#fda4af', bondMid: '#be123c', bondLo: '#4c0519' },
        H: { radius: .22, spec: '#ffffff', light: '#ffffff', face: '#dce6f2', shadow: '#64748b', rim: 'rgba(226,232,240,0.45)', bondHi: '#f8fafc', bondMid: '#cbd5e1', bondLo: '#64748b' },
      },
      spacefill: {
        C: { radius: .76, spec: '#f8fafc', light: '#64748b', face: '#273449', shadow: '#0a0f1d', rim: 'rgba(45,212,191,0.38)', bondHi: '#475569', bondMid: '#1e293b', bondLo: '#0f172a' },
        O: { radius: .68, spec: '#ffffff', light: '#fda4af', face: '#dc2626', shadow: '#5c0a16', rim: 'rgba(251,146,60,0.38)', bondHi: '#f87171', bondMid: '#991b1b', bondLo: '#450a0a' },
        H: { radius: .48, spec: '#ffffff', light: '#ffffff', face: '#e2e8f0', shadow: '#64748b', rim: 'rgba(241,245,249,0.4)', bondHi: '#ffffff', bondMid: '#cbd5e1', bondLo: '#64748b' },
      },
      crystal: {
        C: { radius: .33, spec: '#ffffff', light: '#5eead4', face: 'rgba(20,184,166,0.68)', shadow: 'rgba(13,68,80,0.85)', rim: 'rgba(94,234,212,0.7)', bondHi: '#99f6e4', bondMid: '#14b8a6', bondLo: '#115e59' },
        O: { radius: .35, spec: '#ffffff', light: '#c4b5fd', face: 'rgba(129,140,248,0.75)', shadow: 'rgba(49,46,129,0.88)', rim: 'rgba(196,181,253,0.75)', bondHi: '#ddd6fe', bondMid: '#6366f1', bondLo: '#312e81' },
        H: { radius: .21, spec: '#ffffff', light: '#ffffff', face: 'rgba(226,232,240,0.78)', shadow: 'rgba(100,116,139,0.82)', rim: 'rgba(255,255,255,0.65)', bondHi: '#ffffff', bondMid: '#94a3b8', bondLo: '#475569' },
      },
    };
    const center = [1, 2, 3].map(i => record.atoms.reduce((sum, atom) => sum + atom[i], 0) / record.atoms.length);
    const basis = [[.57310, .39475, -.71814], [-.59140, .80585, -.02900], [.56727, .44133, .69529]];
    const atoms = record.atoms.map(atom => {
      const coords = atom.slice(1).map((v, i) => v - center[i]);
      const [x, y, z] = basis.map(row => row.reduce((sum, v, i) => sum + v * coords[i], 0));
      return { element: atom[0], x, y, z };
    });
    const start = { yaw: 0.2, pitch: -0.18, zoom: 1.04, x: 0, y: 0 };
    const view = { ...start };
    const pointers = new Map();
    let userDragging = false;

    function activeSiteInfo() {
      if (mode === 'carbon') {
        const idx = selectedPeak !== null ? selectedPeak % chSites.length : 0;
        const site = chSites[idx];
        const ppm = record.carbonPeaks[selectedPeak ?? 0];
        return {
          cIdx: site.cIdx,
          hIndices: site.hIndices,
          label: `¹³C ${ppm.toFixed(1)} ppm`,
        };
      }
      if (mode === 'proton') {
        const idx = selectedPeak !== null ? selectedPeak % protonatedSites.length : 0;
        const site = protonatedSites[idx];
        const ppm = record.protonPeaks[selectedPeak ?? 0];
        return {
          cIdx: site.cIdx,
          hIndices: site.hIndices,
          label: `¹H ${ppm.toFixed(2)} ppm · ${site.hIndices.length}H`,
        };
      }
      const idx = selectedPeak !== null ? selectedPeak % protonatedSites.length : 0;
      const site = protonatedSites[idx];
      const pair = record.hsqcPairs[selectedPeak ?? 0];
      return {
        cIdx: site.cIdx,
        hIndices: site.hIndices,
        label: `C ${pair[0].toFixed(1)} · H ${pair[1].toFixed(2)}`,
      };
    }

    function draw3D() {
      const { width, height } = canvas.getBoundingClientRect();
      if (!context || !width || !height) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
      }
      context.setTransform(dpr, 0, 0, dpr, 0, 0);
      context.clearRect(0, 0, width, height);

      const sy = Math.sin(view.yaw), cy = Math.cos(view.yaw);
      const sx = Math.sin(view.pitch), cx = Math.cos(view.pitch);
      const scale = Math.min(width / 12.2, height / 7.2) * view.zoom;
      const centerX = width * .52 + view.x;
      const centerY = height * .49 + view.y;

      // Ground reflection shadow for 3D float depth
      const shadowGrad = context.createRadialGradient(centerX, height * 0.87, 8, centerX, height * 0.87, Math.min(width * 0.36, 210));
      shadowGrad.addColorStop(0, 'rgba(3, 8, 22, 0.55)');
      shadowGrad.addColorStop(0.55, 'rgba(92, 230, 208, 0.08)');
      shadowGrad.addColorStop(1, 'rgba(3, 8, 22, 0)');
      context.fillStyle = shadowGrad;
      context.beginPath();
      context.ellipse(centerX, height * 0.87, Math.min(width * 0.34, 195), 18, 0, 0, Math.PI * 2);
      context.fill();

      const site = activeSiteInfo();
      siteBadge.textContent = site.label;
      const activeSet = new Set([site.cIdx, ...site.hIndices]);

      const projected = atoms.map((atom, idx) => {
        const x = cy * atom.x + sy * atom.z, z = cy * atom.z - sy * atom.x;
        const y = cx * atom.y - sx * z, depth = sx * atom.y + cx * z;
        const k = 22 / (22 - depth);
        return { idx, x: centerX + scale * k * x, y: centerY - scale * k * y, depth, size: scale * k, element: atom.element };
      });

      const primitives = [];
      for (const [i, j] of record.bonds) {
        const a = projected[i], b = projected[j];
        const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, depth: (a.depth + b.depth) / 2 };
        const highlighted = activeSet.has(i) && activeSet.has(j);
        for (const end of [a, b]) {
          primitives.push({ end, mid, highlighted, depth: (mid.depth + end.depth) / 2 - .16 });
        }
      }
      for (const point of projected) primitives.push({ point, depth: point.depth });
      primitives.sort((a, b) => a.depth - b.depth);

      const pulse = 0.5 + 0.5 * Math.sin(pulsePhase * 4.2);

      const paint = palettes[renderStyle] || palettes.ceramic;
      for (const primitive of primitives) {
        if (primitive.point) {
          const { idx, x, y, size, element, depth } = primitive.point;
          const p = paint[element];
          const r = size * p.radius;
          const fog = Math.max(0.68, Math.min(1, 0.88 + depth * 0.04));
          context.save();
          context.globalAlpha = fog;
          if (activeSet.has(idx)) {
            const isC = idx === site.cIdx;
            const haloColor = isC ? '251, 191, 36' : '45, 212, 191';
            const haloR = r * (1.55 + 0.38 * pulse);
            const halo = context.createRadialGradient(x, y, r * 0.45, x, y, haloR);
            halo.addColorStop(0, `rgba(${haloColor}, ${0.52 * (0.75 + 0.25 * pulse)})`);
            halo.addColorStop(1, `rgba(${haloColor}, 0)`);
            context.globalAlpha = 1;
            context.fillStyle = halo;
            context.beginPath(); context.arc(x, y, haloR, 0, Math.PI * 2); context.fill();
            context.strokeStyle = `rgba(${haloColor}, ${0.72 + 0.25 * pulse})`;
            context.lineWidth = 1.6;
            context.beginPath(); context.arc(x, y, r * (1.18 + 0.18 * pulse), 0, Math.PI * 2); context.stroke();
          }
          // Studio PBR ceramic/metallic multi-stop sphere shading
          const body = context.createRadialGradient(x - r * 0.34, y - r * 0.36, r * 0.04, x, y, r);
          body.addColorStop(0, p.light);
          body.addColorStop(0.45, p.face);
          body.addColorStop(0.92, p.shadow);
          body.addColorStop(1, p.shadow);
          context.fillStyle = body;
          context.beginPath(); context.arc(x, y, r, 0, Math.PI * 2); context.fill();

          // Subtle studio softbox specular crescent (upper-left)
          const spec = context.createRadialGradient(x - r * 0.36, y - r * 0.38, 0, x - r * 0.32, y - r * 0.34, r * 0.46);
          spec.addColorStop(0, p.spec);
          spec.addColorStop(0.35, 'rgba(255,255,255,0.28)');
          spec.addColorStop(1, 'rgba(255,255,255,0)');
          context.fillStyle = spec;
          context.beginPath(); context.arc(x, y, r, 0, Math.PI * 2); context.fill();

          // Cool Fresnel rim highlight on bottom-right edge for 3D sculptural pop
          context.strokeStyle = p.rim;
          context.lineWidth = Math.max(0.8, r * 0.07);
          context.beginPath();
          context.arc(x, y, r - 0.6, 0.18 * Math.PI, 0.85 * Math.PI);
          context.stroke();
          context.restore();
        } else if (renderStyle !== 'spacefill') {
          const { end, mid, highlighted } = primitive, p = paint[end.element];
          const dx = end.x - mid.x, dy = end.y - mid.y, length = Math.hypot(dx, dy) || 1;
          const r = (highlighted ? .13 : .105) * end.size;
          const nx = -dy * r / length, ny = dx * r / length;
          const shading = context.createLinearGradient(mid.x - nx, mid.y - ny, mid.x + nx, mid.y + ny);
          if (highlighted) {
            shading.addColorStop(0, '#0f766e');
            shading.addColorStop(0.35, '#5eead4');
            shading.addColorStop(0.55, '#fef3c7');
            shading.addColorStop(1, '#d97706');
          } else {
            shading.addColorStop(0, p.bondLo);
            shading.addColorStop(0.28, p.bondHi);
            shading.addColorStop(0.58, p.bondMid);
            shading.addColorStop(1, p.bondLo);
          }
          context.save();
          context.fillStyle = shading;
          context.beginPath();
          context.moveTo(mid.x - nx, mid.y - ny);
          context.lineTo(end.x - nx, end.y - ny);
          context.lineTo(end.x + nx, end.y + ny);
          context.lineTo(mid.x + nx, mid.y + ny);
          context.closePath();
          context.fill();
          context.restore();
        }
      }
    }

    function zoom(factor) { view.zoom = Math.max(.45, Math.min(3.5, view.zoom * factor)); draw3D(); }
    function home() { Object.assign(view, start); draw3D(); }
    function setExpanded() {
      if (dialog.open) { dialog.close(); return; }
      pointers.clear(); userDragging = false;
      dialog.append(viewport); dialog.showModal();
      document.body.classList.add('sp-dialog-open');
      canvas.focus({ preventScroll: true });
      localize(); draw3D();
    }
    dialog.addEventListener('close', () => {
      topBar.after(viewport);
      document.body.classList.remove('sp-dialog-open');
      pointers.clear(); userDragging = false;
      view.x = 0; view.y = 0;
      expand.focus({ preventScroll: true });
      localize(); draw3D();
    });
    expand.onclick = setExpanded; reset.onclick = home;
    minus.onclick = () => zoom(1 / 1.2); plus.onclick = () => zoom(1.2);

    const centerOf = ([a, b]) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y) });
    canvas.addEventListener('pointerdown', e => {
      if (e.button !== 0 && e.button !== 1) return;
      e.preventDefault(); canvas.focus({ preventScroll: true });
      canvas.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      userDragging = true;
      canvas.classList.add('sp-dragging');
    });
    canvas.addEventListener('pointermove', e => {
      if (!pointers.has(e.pointerId)) return;
      const previous = [...pointers.values()], old = pointers.get(e.pointerId);
      const next = { x: e.clientX, y: e.clientY };
      pointers.set(e.pointerId, next);
      if (pointers.size === 1) {
        if (e.shiftKey || (e.buttons & 4)) { view.x += next.x - old.x; view.y += next.y - old.y; }
        else { view.yaw += (next.x - old.x) * .012; view.pitch += (next.y - old.y) * .012; }
      } else if (pointers.size === 2) {
        const a = centerOf(previous), b = centerOf([...pointers.values()]);
        view.x += b.x - a.x; view.y += b.y - a.y;
        if (a.distance > 1) zoom(b.distance / a.distance);
      }
      draw3D();
    });
    const release = e => {
      pointers.delete(e.pointerId);
      if (!pointers.size) { userDragging = false; canvas.classList.remove('sp-dragging'); }
    };
    for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) canvas.addEventListener(type, release);
    canvas.addEventListener('wheel', e => {
      if (!dialog.open && document.activeElement !== canvas) return;
      e.preventDefault(); zoom(Math.exp(-Math.max(-100, Math.min(100, e.deltaY)) * .004));
    }, { passive: false });
    canvas.addEventListener('keydown', e => {
      const moves = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
      if (moves[e.key]) {
        const [dx, dy] = moves[e.key];
        if (e.shiftKey) { view.x += 15 * dx; view.y += 15 * dy; }
        else { view.yaw += .13 * dx; view.pitch += .13 * dy; }
      } else if (['+', '='].includes(e.key)) zoom(1.2);
      else if (e.key === '-') zoom(1 / 1.2);
      else if (e.key === '0' || e.key === 'Home') home();
      else if (e.key === 'Enter') setExpanded();
      else return;
      e.preventDefault(); draw3D();
    });

    // 3. Animated Signal-Flow Bridge
    const bridge = html('div', 'sp-bridge');
    const bridgeLeft = html('span', 'sp-bridge-node');
    const bridgeTrack = html('div', 'sp-bridge-track');
    bridgeTrack.append(html('span', 'sp-bridge-packet'));
    const bridgeRight = html('span', 'sp-bridge-node');
    bridge.append(bridgeLeft, bridgeTrack, bridgeRight);
    panel.append(bridge);

    // 4. Spectra Pane
    const section = html('div', 'sp-spectra');
    const tabs = html('div', 'sp-tabs');
    tabs.setAttribute('role', 'tablist');
    const integralPill = html('span', 'sp-integral-pill');
    const plotBox = html('div', 'sp-plot-box');
    plotBox.id = 'sp-spectrum-panel'; plotBox.tabIndex = 0; plotBox.setAttribute('role', 'tabpanel');
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('role', 'img');
    const chartTitle = html('span', 'sp-plot-heading');
    const readout = html('span', 'sp-readout');
    readout.setAttribute('aria-live', 'polite');
    const subhead = html('div', 'sp-plot-meta');
    subhead.append(chartTitle, readout);
    plotBox.append(subhead, svg);
    section.append(tabs, plotBox);
    panel.append(section);

    // 5. Kinetic Progress Bar & Interactive Stepper Footer
    const progress = html('div', 'sp-progress');
    const progressBar = html('i');
    progress.append(progressBar);
    const loopFooter = html('div', 'sp-loop-footer');
    const loopCaption = html('p', 'sp-loop-caption');
    const stepControls = html('div', 'sp-step-controls');
    const stepButtons = STEPS.map((_, i) => {
      const b = html('button', 'sp-step-btn');
      b.type = 'button';
      b.onclick = () => {
        setStep(i, true);
      };
      stepControls.append(b);
      return b;
    });
    const playBtn = html('button', 'sp-step-btn sp-play-btn');
    playBtn.type = 'button';
    playBtn.onclick = () => {
      playing = !playing;
      panel.classList.toggle('sp-paused', !playing);
      updatePlayBtn();
    };
    stepControls.append(playBtn);

    const sourceLine = html('div', 'sp-source-line');
    const source = html('a', 'sp-source', 'BMRB bmse000119 ↗');
    source.href = record.source; source.target = '_blank'; source.rel = 'noopener';
    const conditions = html('span', 'sp-conditions');
    sourceLine.append(conditions, source);
    loopFooter.append(loopCaption, stepControls, sourceLine);
    panel.append(progress, loopFooter);

    const tabButtons = ['hsqc', 'proton', 'carbon'].map(key => {
      const button = html('button', 'sp-tab');
      button.type = 'button'; button.role = 'tab'; button.dataset.mode = key;
      button.setAttribute('aria-controls', plotBox.id);
      button.onclick = () => {
        mode = key;
        selectedPeak = 0;
        drawSpectra();
        draw3D();
      };
      tabs.append(button);
      return button;
    });
    tabs.append(integralPill);

    // Precompute real cumulative integral curve for 1H NMR trace (integrated high-to-low ppm)
    const protonIntegral = (() => {
      const pts = record.protonTrace;
      let acc = 0;
      const cum = pts.map(([ppm, v]) => {
        const val = Math.max(0, v - 0.015);
        acc += val;
        return [ppm, acc];
      });
      const total = Math.max(acc, 1e-6);
      return cum.map(([ppm, a]) => [ppm, a / total]);
    })();

    const ns = 'http://www.w3.org/2000/svg';
    function addSvg(parent, tag, attrs, text) {
      const node = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
      if (text !== undefined) node.textContent = text;
      parent.append(node);
      return node;
    }

    function drawSpectra() {
      const width = Math.max(320, Math.round(plotBox.getBoundingClientRect().width - 16) || 640);
      const height = 192;
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      svg.replaceChildren();

      const names = {
        hsqc: ['¹H–¹³C HSQC', '¹H–¹³C HSQC'],
        proton: ['¹H NMR + ∫', '¹H 氢谱 + 积分'],
        carbon: ['¹³C NMR', '¹³C 碳谱'],
      };
      tabButtons.forEach(b => {
        const k = b.dataset.mode;
        b.textContent = t(names[k][0], names[k][1]);
        b.setAttribute('aria-selected', String(k === mode));
      });

      const left = mode === 'hsqc' ? 46 : 24, right = width - 16;
      const top = mode === 'hsqc' ? 32 : 16, bottom = height - 28;
      const [hHi, hLo] = record.hWindow;
      const [cHi, cLo] = record.cWindow;
      const xH = ppm => left + (hHi - ppm) / (hHi - hLo) * (right - left);
      const yC = ppm => top + (ppm - cLo) / (cHi - cLo) * (bottom - top);
      const xC = ppm => left + (cHi - ppm) / (cHi - cLo) * (right - left);

      integralPill.hidden = mode !== 'proton';
      integralPill.textContent = t('∫ Cumulative Integral · 14H', '∫ 累积积分曲线 · 14H');

      if (mode === 'hsqc') {
        chartTitle.textContent = t('¹H–¹³C HSQC correlation contours', '¹H–¹³C HSQC 实测等高线');
        for (const p of [5.5, 5.0, 4.5, 4.0, 3.5]) {
          const px = xH(p);
          addSvg(svg, 'line', { x1: px, x2: px, y1: top, y2: bottom, class: 'sp-grid' });
          addSvg(svg, 'text', { x: px, y: bottom + 15, 'text-anchor': 'middle', class: 'sp-axis-text' }, p.toFixed(1));
        }
        for (const p of [60, 70, 80, 90, 100]) {
          const py = yC(p);
          addSvg(svg, 'line', { x1: left, x2: right, y1: py, y2: py, class: 'sp-grid' });
          addSvg(svg, 'text', { x: left - 7, y: py + 4, 'text-anchor': 'end', class: 'sp-axis-text' }, String(p));
        }
        addSvg(svg, 'line', { x1: left, x2: right, y1: bottom, y2: bottom, class: 'sp-axis-rule' });
        addSvg(svg, 'line', { x1: left, x2: left, y1: top, y2: bottom, class: 'sp-axis-rule' });
        addSvg(svg, 'text', { x: (left + right) / 2, y: height - 2, 'text-anchor': 'middle', class: 'sp-unit-bottom' }, '¹H (ppm)');
        addSvg(svg, 'text', { x: 11, y: (top + bottom) / 2, transform: `rotate(-90 11 ${(top + bottom) / 2})`, 'text-anchor': 'middle', class: 'sp-c-label' }, '¹³C');

        // Margin 1H trace
        const mH = record.protonTrace.map(([ppm, v], i) => (i ? 'L' : 'M') + xH(ppm).toFixed(1) + ',' + (top - 3 - Math.max(0, v) * 23).toFixed(1)).join(' ');
        addSvg(svg, 'path', { d: mH, fill: 'none', class: 'sp-h-trace sp-margin-trace' });

        // Contours
        record.contours.forEach((level, idx) => {
          for (const poly of level.lines) {
            const d = poly.map(([h, c], i) => (i ? 'L' : 'M') + xH(h).toFixed(1) + ',' + yC(c).toFixed(1)).join(' ') + 'Z';
            addSvg(svg, 'path', { d, fill: 'none', class: `sp-contour sp-level-${idx}` });
          }
        });

        // Interactive cross-peaks
        const activeIdx = selectedPeak ?? 0;
        record.hsqcPairs.forEach(([c, h], idx) => {
          const cx = xH(h), cy = yC(c);
          if (idx === activeIdx) {
            addSvg(svg, 'line', { x1: cx, x2: cx, y1: top, y2: bottom, class: 'sp-peak-marker' });
            addSvg(svg, 'line', { x1: left, x2: right, y1: cy, y2: cy, class: 'sp-peak-marker' });
            addSvg(svg, 'circle', { cx, cy, r: 8.5, class: 'sp-active-ring' });
            readout.textContent = `¹³C ${c.toFixed(2)} ppm · ¹H ${h.toFixed(3)} ppm`;
          }
          const hit = addSvg(svg, 'circle', { cx, cy, r: 10, fill: 'transparent', style: 'cursor:pointer' });
          hit.onclick = () => { selectedPeak = idx; drawSpectra(); draw3D(); };
        });
      } else if (mode === 'proton') {
        chartTitle.textContent = t('¹H NMR with experimental integration curve', '¹H 氢谱与实测积分曲线');
        for (const p of [5.5, 5.0, 4.5, 4.0, 3.5]) {
          const px = xH(p);
          addSvg(svg, 'line', { x1: px, x2: px, y1: top, y2: bottom, class: 'sp-grid' });
          addSvg(svg, 'text', { x: px, y: bottom + 15, 'text-anchor': 'middle', class: 'sp-axis-text' }, p.toFixed(1));
        }
        addSvg(svg, 'line', { x1: left, x2: right, y1: bottom, y2: bottom, class: 'sp-axis-rule' });
        addSvg(svg, 'text', { x: (left + right) / 2, y: height - 2, 'text-anchor': 'middle', class: 'sp-unit-bottom' }, '¹H (ppm)');

        // Area fill under 1H trace
        const tracePts = record.protonTrace.map(([ppm, v]) => [xH(ppm), bottom - Math.max(0, v) * (bottom - top - 28)]);
        const dLine = tracePts.map(([px, py], i) => (i ? 'L' : 'M') + px.toFixed(1) + ',' + py.toFixed(1)).join(' ');
        addSvg(svg, 'path', { d: dLine + `L${tracePts.at(-1)[0].toFixed(1)},${bottom}L${tracePts[0][0].toFixed(1)},${bottom}Z`, fill: 'rgba(110, 231, 216, 0.10)' });
        addSvg(svg, 'path', { d: dLine, fill: 'none', class: 'sp-h-trace' });

        // Cumulative Integral Curve (∫)
        const dInt = protonIntegral.map(([ppm, frac], i) => {
          const px = xH(ppm);
          const py = bottom - 12 - frac * (bottom - top - 24);
          return (i ? 'L' : 'M') + px.toFixed(1) + ',' + py.toFixed(1);
        }).join(' ');
        addSvg(svg, 'path', { d: dInt, class: 'sp-integral-trace' });
        addSvg(svg, 'text', { x: right - 4, y: top + 12, 'text-anchor': 'end', class: 'sp-integral-label' }, '∫ = 14H');

        // Highlight active proton peak + clickable peak targets
        const activeIdx = selectedPeak ?? 0;
        record.protonPeaks.forEach((ppm, idx) => {
          const px = xH(ppm);
          if (idx === activeIdx) {
            addSvg(svg, 'line', { x1: px, x2: px, y1: top, y2: bottom, class: 'sp-peak-marker' });
            const hCount = protonatedSites[idx % protonatedSites.length]?.hIndices.length || 1;
            readout.textContent = `δ ${ppm.toFixed(3)} ppm · ∫ ${hCount}H`;
          }
          const hit = addSvg(svg, 'rect', { x: px - 7, y: top, width: 14, height: bottom - top, fill: 'transparent', style: 'cursor:pointer' });
          hit.onclick = () => { selectedPeak = idx; drawSpectra(); draw3D(); };
        });
      } else {
        chartTitle.textContent = t('¹³C NMR chemical shifts', '¹³C 碳谱化学位移');
        for (const p of [105, 95, 85, 75, 65]) {
          const px = xC(p);
          addSvg(svg, 'line', { x1: px, x2: px, y1: top, y2: bottom, class: 'sp-grid' });
          addSvg(svg, 'text', { x: px, y: bottom + 15, 'text-anchor': 'middle', class: 'sp-axis-text' }, String(p));
        }
        addSvg(svg, 'line', { x1: left, x2: right, y1: bottom, y2: bottom, class: 'sp-axis-rule' });
        addSvg(svg, 'text', { x: (left + right) / 2, y: height - 2, 'text-anchor': 'middle', class: 'sp-unit-bottom' }, '¹³C (ppm)');

        const dC = record.carbonTrace.map(([ppm, v], i) => (i ? 'L' : 'M') + xC(ppm).toFixed(1) + ',' + (bottom - Math.max(0, v) * (bottom - top - 16)).toFixed(1)).join(' ');
        addSvg(svg, 'path', { d: dC, fill: 'none', class: 'sp-c-trace' });
        const activeIdx = selectedPeak ?? 0;
        record.carbonPeaks.forEach((ppm, idx) => {
          const px = xC(ppm);
          if (idx === activeIdx) {
            addSvg(svg, 'line', { x1: px, x2: px, y1: top, y2: bottom, class: 'sp-peak-marker' });
            readout.textContent = `δ ${ppm.toFixed(2)} ppm · C${idx + 1}`;
          }
          const hit = addSvg(svg, 'rect', { x: px - 7, y: top, width: 14, height: bottom - top, fill: 'transparent', style: 'cursor:pointer' });
          hit.onclick = () => { selectedPeak = idx; drawSpectra(); draw3D(); };
        });
      }
    }

    function updatePlayBtn() {
      playBtn.textContent = playing ? 'Ⅱ' : '▶';
      playBtn.setAttribute('aria-label', playing ? t('Pause live loop', '暂停循环演示') : t('Play live loop', '播放循环演示'));
    }

    function setStep(idx, resetTimer = false) {
      step = ((idx % STEPS.length) + STEPS.length) % STEPS.length;
      const spec = STEPS[step];
      mode = spec.mode;
      selectedPeak = spec.peakIdx;
      if (resetTimer) stepElapsed = 0;
      localize();
      drawSpectra();
      draw3D();
    }

    function localize() {
      const spec = STEPS[step];
      title.textContent = t('Sucrose', '蔗糖');
      liveText.textContent = t('Live Spectral Loop · Drag 3D', '实时谱学闭环 · 可拖拽 3D');
      hint.textContent = dialog.open
        ? t('Drag to rotate · Shift-drag to pan · Scroll to zoom', '拖动旋转 · Shift 拖动平移 · 滚动缩放')
        : t('Drag to orbit 3D', '拖拽旋转 3D');
      bridgeLeft.innerHTML = `${t(spec.bridge[0], spec.bridge[1])}`;
      bridgeRight.innerHTML = `<span>${t(spec.bridge[2], spec.bridge[3])}</span>`;
      loopCaption.textContent = t(spec.caption[0], spec.caption[1]);
      stepButtons.forEach((b, i) => {
        b.textContent = t(STEPS[i].btn[0], STEPS[i].btn[1]);
        b.setAttribute('aria-pressed', String(i === step));
      });
      updatePlayBtn();
      conditions.textContent = t('D₂O · 298 K · 100 mM · 500 MHz', 'D₂O · 298 K · 100 mM · 500 MHz 实测');
      describe(minus, t('Zoom out', '缩小'));
      describe(plus, t('Zoom in', '放大'));
      describe(reset, t('Reset view', '复位'));
      const iconName = dialog.open ? 'close' : 'expand';
      expand.querySelector('svg').innerHTML = icons[iconName];
      describe(expand, dialog.open ? t('Close full-screen view', '关闭全屏视图') : t('Expand molecule to full screen', '全屏查看分子'));
    }

    // Main animation loop: smooth 3D orbit + synchronized progress stepper
    let lastTs = performance.now();
    function tick(now) {
      const dt = Math.min(100, now - lastTs);
      lastTs = now;
      pulsePhase += dt * 0.001;
      if (playing && !userDragging) {
        view.yaw += dt * 0.00024;
        view.pitch = -0.18 + Math.sin(pulsePhase * 0.45) * 0.14;
        stepElapsed += dt;
        progressBar.style.width = `${Math.min(100, (stepElapsed / STEP_MS) * 100)}%`;
        if (stepElapsed >= STEP_MS) {
          stepElapsed = 0;
          setStep(step + 1, false);
        }
      }
      draw3D();
      requestAnimationFrame(tick);
    }

    new ResizeObserver(() => { draw3D(); drawSpectra(); }).observe(panel);
    setStep(0, true);
    requestAnimationFrame(tick);
    return () => { localize(); drawSpectra(); draw3D(); };
  }

  async function init() {
    const response = await fetch(dataURL);
    if (!response.ok) throw new Error('BMRB specimen data: HTTP ' + response.status);
    const record = await response.json();
    mount.replaceChildren();
    const panel = html('div', 'sp-card');
    mount.append(panel);
    const refresh = buildStage(panel, record);
    new MutationObserver(refresh).observe(document.documentElement, { attributes: true, attributeFilter: ['lang'] });
  }
  init().catch(() => {
    const link = html('a', 'sp-load-source', t('View sucrose spectra at BMRB ↗', '在 BMRB 查看蔗糖谱图 ↗'));
    link.href = 'https://bmrb.io/metabolomics/mol_summary/show_data.php?id=bmse000119';
    mount.replaceChildren(link);
  });
})();
