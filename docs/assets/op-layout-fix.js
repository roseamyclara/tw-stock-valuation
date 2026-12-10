/* 營運先行指標版面修正：來源附註固定放在「指標」上方 */
(() => {
  "use strict";

  function injectStyle() {
    if (document.getElementById("op-layout-fix-style")) return;
    const style = document.createElement("style");
    style.id = "op-layout-fix-style";
    style.textContent = `
      #opSourceNote.op-source-above-metric {
        display: block;
        margin: 12px 0 8px;
      }
    `;
    document.head.appendChild(style);
  }

  function moveSourceNote(panel) {
    const sourceNote = panel.querySelector("#opSourceNote");
    const metricControls = [...panel.querySelectorAll(".op-controls")]
      .find((el) => el.querySelector("#opMetric"));
    if (!sourceNote || !metricControls) return;
    if (sourceNote.nextElementSibling === metricControls) return;
    sourceNote.classList.add("op-source-above-metric");
    metricControls.before(sourceNote);
  }

  function loadInsiderFlows() {
    if (document.querySelector('script[src*="assets/insider.js"]')) return;
    const script = document.createElement("script");
    script.src = "assets/insider.js?v=20261211-detailperf";
    script.async = false;
    document.body.appendChild(script);
  }

  function run() {
    document.querySelectorAll(".overlay .panel").forEach(moveSourceNote);
  }

  const isCounterNode = (node) => {
    const el = node && node.nodeType === 1 ? node : node && node.parentElement;
    return !!(el && el.closest && el.closest(".counterapi"));
  };
  const isCounterApiOnly = (mutations) =>
    mutations.length > 0 && mutations.every((m) => {
      if (isCounterNode(m.target)) return true;
      const nodes = [...m.addedNodes, ...m.removedNodes];
      return nodes.length > 0 && nodes.every((n) => n.nodeType === 1 && n.classList.contains("counterapi"));
    });

  let scheduled = false;
  function scheduleRun() {
    if (scheduled) return;
    scheduled = true;
    const flush = () => {
      scheduled = false;
      run();
    };
    if (!document.hidden && typeof requestAnimationFrame === "function") requestAnimationFrame(flush);
    else Promise.resolve().then(flush);
  }

  injectStyle();
  loadInsiderFlows();
  new MutationObserver((mutations) => {
    if (isCounterApiOnly(mutations)) return;
    scheduleRun();
  }).observe(document.body, { childList: true, subtree: true });
  run();
})();
