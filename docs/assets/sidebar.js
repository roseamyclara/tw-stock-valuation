/* 側邊欄開合 — index.html 與 screener.html 共用
 * 1024px 以上：固定在左側，按鈕收起或展開，選擇記在 localStorage 的 sidebar（"closed"）。
 * 1024px 以下：平常藏在左邊，按鈕滑出；點頁面、點旁邊空白、按 Esc 都會關上。 */
(() => {
  "use strict";
  const root = document.documentElement;
  const nav = document.getElementById("sidebar");
  const btn = document.getElementById("sideToggle");
  const scrim = document.getElementById("sideScrim");
  if (!nav || !btn || !scrim) return;
  const WIDE = window.matchMedia("(min-width: 1024px)");
  let drawer = false; // 抽屜是否滑出（只在窄螢幕有意義）

  const isOpen = () => (WIDE.matches ? root.getAttribute("data-side") !== "closed" : drawer);
  function paint() {
    const open = isOpen();
    root.classList.toggle("side-open", !WIDE.matches && open);
    scrim.hidden = WIDE.matches || !open;
    nav.inert = !open; // 收起時鍵盤與報讀都不會走進去
    btn.setAttribute("aria-expanded", String(open));
    btn.setAttribute("aria-label", open ? "收起頁面選單" : "開啟頁面選單");
  }
  function closeDrawer(refocus) {
    if (!drawer) return;
    drawer = false;
    paint();
    if (refocus) btn.focus();
  }

  btn.addEventListener("click", () => {
    if (WIDE.matches) {
      const closing = isOpen();
      if (closing) root.setAttribute("data-side", "closed");
      else root.removeAttribute("data-side");
      try {
        if (closing) localStorage.setItem("sidebar", "closed");
        else localStorage.removeItem("sidebar");
      } catch (_) {}
      paint();
      return;
    }
    drawer = !drawer;
    paint();
    if (drawer) (nav.querySelector("[aria-current]") || nav.querySelector("a")).focus();
  });
  scrim.addEventListener("click", () => closeDrawer(true));
  nav.addEventListener("click", (e) => { if (e.target.closest("a")) closeDrawer(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(true); });
  WIDE.addEventListener("change", () => { drawer = false; paint(); });
  paint();
})();
