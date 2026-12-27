/* 把登入狀態（auth.js）、頁面資料（window.TwUserStore，見 invest-cloud.js）和雲端同步（cloud-sync.js）接起來。
 * 載入順序：invest-store.js、supabase-js、supabase-config.js → cloud-sync.js → invest-cloud.js → google-login.js → auth.js → 本檔。
 * 缺任何一個就什麼都不做，資料照舊只存在瀏覽器。
 * 同步狀態放在 <html data-cloud="guest|syncing|synced|pending|error">，並填進每個 [data-cloud-status]（原本寫的是只存在瀏覽器的說明）。 */
(function () {
  "use strict";
  const sb = window.twAuth, store = window.TwUserStore, lib = window.TwCloudSync;
  if (!sb || !store || !lib) return;

  const TEXT = {
    guest: "紀錄只存在你現在用的這個瀏覽器。用右上角的「登入」存到你的 Google 帳號，換裝置也看得到。",
    syncing: "正在和你的 Google 帳號同步…",
    pending: "正在和你的 Google 帳號同步…",
    synced: "紀錄已存到你的 Google 帳號，換裝置登入也看得到。",
    error: "現在連不上雲端，紀錄先留在這個瀏覽器，連上後會自動補存。",
  };
  const ERR = {
    outdated: "網站已更新，請重新整理頁面，才能繼續存到你的帳號。",
    "23514": "紀錄太多，超過帳號可存的上限。請刪掉一些已賣出的紀錄。",
  };
  function show(state, detail) {
    document.documentElement.dataset.cloud = state;
    const text = (state === "error" && ERR[detail && detail.code]) || TEXT[state];
    document.querySelectorAll("[data-cloud-status]").forEach((el) => { if (el.textContent !== text) el.textContent = text; });
  }

  const sync = lib.createSync({
    store, db: lib.supabaseDb(sb), storage: window.localStorage, versions: store.versions || {}, onStatus: show,
  });
  window.twAccount = sync;
  show("guest");

  const apply = (session) => {
    const id = session && session.user && session.user.id;
    if (id) sync.signedIn(id); else sync.signedOut();
  };
  // 不在 callback 裡直接呼叫 Supabase（官方文件提醒會卡住），排到下一輪
  let current;
  sb.auth.onAuthStateChange((event, session) => {
    const id = (session && session.user && session.user.id) || null;
    if (id === current) return; // 憑證更新不必重新同步
    current = id;
    setTimeout(() => apply(session), 0);
  });

  // 回到這個分頁、重新連上網路時，拿別台裝置的變更
  let last = 0;
  const refresh = () => {
    if (!current || Date.now() - last < 20000) return;
    last = Date.now();
    sync.sync();
  };
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refresh(); });
  window.addEventListener("online", () => { last = 0; refresh(); });
})();
