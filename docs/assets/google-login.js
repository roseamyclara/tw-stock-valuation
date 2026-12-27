/* Google 登入按鈕（Google Identity Services）。
 * 用 Google 官方按鈕在小視窗登入，拿到 ID token 後交給 Supabase 換成本站的登入狀態：
 *   - 使用者不會離開目前頁面，所以 …/6919 這類網址登入後仍停在原處，也不必處理登入後的返回網址。
 *   - Google 畫面顯示的是本站網域，不是資料庫的網址。
 * 只要求基本資料（email、姓名、頭像），不要求其他 Google 權限。
 * 需要 supabase-config.js 的 googleClientId（公開值）；沒填就不顯示按鈕。
 */
(function (root) {
  "use strict";
  const SRC = "https://accounts.google.com/gsi/client?hl=zh-TW";
  const LOAD_TIMEOUT = 12000;

  const hex = (buf) => Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");

  // 一次性亂數：雜湊值給 Google、原值給 Supabase 核對，別處攔到的 token 不能拿來登入
  async function makeNonce(cryptoObj) {
    const raw = hex(cryptoObj.getRandomValues(new Uint8Array(32)));
    const hashed = hex(await cryptoObj.subtle.digest("SHA-256", new TextEncoder().encode(raw)));
    return { raw, hashed };
  }

  // App 內建瀏覽器：Google 不允許在裡面登入
  function inAppBrowser(ua) {
    if (/\bLine\//i.test(ua)) return "line";
    if (/FBAN|FBAV|FB_IAB|Instagram|MicroMessenger|; ?wv\)/i.test(ua)) return "other";
    return "";
  }

  // LINE 看到這個參數會改用手機的瀏覽器打開
  function externalUrl(href) {
    const u = new URL(href);
    u.searchParams.set("openExternalBrowser", "1");
    return u.toString();
  }

  let loading = null;
  function loadScript(doc) {
    if (root.google && root.google.accounts && root.google.accounts.id) return Promise.resolve();
    if (loading) return loading;
    loading = new Promise((resolve, reject) => {
      const s = doc.createElement("script");
      const timer = setTimeout(() => reject(new Error("timeout")), LOAD_TIMEOUT);
      s.src = SRC;
      s.async = true;
      s.onload = () => { clearTimeout(timer); resolve(); };
      s.onerror = () => { clearTimeout(timer); s.remove(); reject(new Error("blocked")); };
      doc.head.appendChild(s);
    }).catch((e) => { loading = null; throw e; }); // 失敗後可以再試
    return loading;
  }

  let turn = 0; // 登入視窗重開時，前一次的回應作廢

  /* 在 box 裡畫出 Google 按鈕。onMessage(文字, 是否錯誤)；登入成功後呼叫 onDone(session) */
  async function mount({ box, sb, clientId, dark = false, onMessage = () => {}, onDone = () => {} }) {
    const mine = ++turn;
    const doc = box.ownerDocument;
    box.textContent = "";
    onMessage("", false);

    const inApp = inAppBrowser(root.navigator.userAgent || "");
    if (inApp === "line") {
      const a = doc.createElement("a");
      a.className = "auth-ext";
      a.href = externalUrl(root.location.href);
      a.textContent = "用手機瀏覽器開啟後登入";
      box.appendChild(a);
      onMessage("Google 不允許在 LINE 裡登入。在 LINE 裡加過的收藏留在 LINE，不會一起帶過去。", false);
      return;
    }
    if (inApp) {
      onMessage("Google 不允許在這個 App 裡登入。請從右上角選單改用 Safari 或 Chrome 開啟本頁。", false);
      return;
    }

    onMessage("載入 Google 登入按鈕…", false);
    let nonce;
    try {
      nonce = await makeNonce(root.crypto);
      await loadScript(doc);
    } catch (_) {
      if (mine === turn) onMessage("Google 登入按鈕載入失敗。請檢查網路，或暫時關閉擋廣告的擴充功能後再試。", true);
      return;
    }
    if (mine !== turn) return;

    let busy = false;
    root.google.accounts.id.initialize({
      client_id: clientId,
      nonce: nonce.hashed,
      ux_mode: "popup",
      auto_select: false,
      callback: async (res) => {
        if (mine !== turn || busy || !res || !res.credential) return;
        busy = true;
        onMessage("登入中…", false);
        let out;
        try {
          out = await sb.auth.signInWithIdToken({ provider: "google", token: res.credential, nonce: nonce.raw });
        } catch (e) { out = { error: e }; }
        if (mine !== turn) return;
        if (out.error || !out.data || !out.data.session) {
          // 亂數用過一次就換新的，再按一次按鈕才會成功
          await mount({ box, sb, clientId, dark, onMessage, onDone });
          onMessage("登入沒有成功，請再試一次。", true);
          return;
        }
        onMessage("", false);
        onDone(out.data.session);
      },
    });
    root.google.accounts.id.renderButton(box, {
      type: "standard", size: "large", shape: "pill", text: "signin_with", logo_alignment: "left",
      theme: dark ? "filled_black" : "outline", locale: "zh_TW", width: 280,
    });
    onMessage("", false);
  }

  function signedOut() {
    try { root.google.accounts.id.disableAutoSelect(); } catch (_) { /* 這次沒有載入 Google 的程式 */ }
  }

  const api = { mount, signedOut, inAppBrowser, externalUrl, makeNonce };
  if (typeof module === "object" && module.exports) module.exports = api;
  root.TwGoogle = api;
})(typeof window !== "undefined" ? window : globalThis);
