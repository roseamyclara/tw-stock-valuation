/* 會員登入（Supabase Auth）：頂欄登入按鈕、登入／註冊／忘記密碼／設定新密碼視窗；登入成功後記錄一次登入（IP 與地點由伺服器端解析）。
 * 未設定 supabase-config.js 時整個功能隱藏，網站其他部分照常運作。
 * <body data-auth="google"> 的頁面只提供 Google 登入（不顯示 Email 與密碼），沒有 googleClientId 時不顯示登入按鈕。
 * 登入按鈕放在 #authSlot；沒有這個元素就放在頂欄。
 * window.twAccount（選用，由個人資料同步提供）：beforeSignOut({force}) 回傳 false 代表還有變更沒存到雲端。 */
(function () {
  const cfg = window.SUPABASE_CONFIG || {};
  if (!cfg.url || !cfg.anonKey || !window.supabase) return;
  const hasRecoveryParam = () => {
    const hash = String(location.hash || "").replace(/^#/, "");
    const search = String(location.search || "").replace(/^\?/, "");
    return new URLSearchParams(hash).get("type") === "recovery" ||
      new URLSearchParams(search).get("type") === "recovery";
  };
  const googleId = window.TwGoogle ? String(cfg.googleClientId || "") : "";
  const googleOnly = !!(document.body.dataset && document.body.dataset.auth === "google");
  if (googleOnly && !googleId) return;
  let pendingInitialRecovery = hasRecoveryParam();
  const redirectUrl = () => location.origin + location.pathname;
  const sb = window.supabase.createClient(cfg.url, cfg.anonKey);
  window.twAuth = sb;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const style = document.createElement("style");
  style.textContent = `
    .auth-btn{font:inherit;font-size:13px;font-weight:600;border:1px solid var(--border);background:var(--surface-1);color:var(--text-primary);
      border-radius:999px;padding:6px 14px;cursor:pointer;margin-left:auto;white-space:nowrap}
    .auth-btn:hover{border-color:var(--accent);color:var(--accent)}
    .auth-menu{position:relative;margin-left:auto}
    .auth-menu + .icon-btn{margin-left:0}
    .auth-pop{position:absolute;right:0;top:calc(100% + 8px);min-width:200px;background:var(--surface-1);border:1px solid var(--border);
      border-radius:12px;padding:8px;box-shadow:var(--shadow-2);z-index:80}
    .auth-pop a,.auth-pop button{display:block;width:100%;text-align:left;font:inherit;font-size:13.5px;padding:8px 10px;border:0;background:none;
      color:var(--text-primary);border-radius:8px;cursor:pointer;text-decoration:none}
    .auth-pop a:hover,.auth-pop button:hover{background:var(--surface-2)}
    .auth-pop .who{font-size:12px;color:var(--muted);padding:6px 10px 8px;border-bottom:1px solid var(--border-soft);margin-bottom:4px;word-break:break-all}
    .auth-dialog{border:0;border-radius:16px;padding:0;width:min(380px,92vw);background:var(--surface-1);color:var(--text-primary)}
    .auth-dialog::backdrop{background:rgba(0,0,0,.4)}
    .auth-form{display:flex;flex-direction:column;gap:12px;padding:22px}
    .auth-form [hidden]{display:none!important}
    .auth-form h3{margin:0;font-size:18px}
    .auth-form .hint{margin:0;font-size:13px;color:var(--text-secondary);line-height:1.6}
    .auth-form label{display:flex;flex-direction:column;gap:5px;font-size:13px;color:var(--text-secondary)}
    .auth-form input{font:inherit;font-size:15px;padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-1);color:var(--text-primary)}
    .auth-form .primary{font:inherit;font-weight:700;padding:11px;border:0;border-radius:10px;background:var(--accent);color:#fff;cursor:pointer}
    .auth-form .primary:disabled{opacity:.6;cursor:wait}
    .auth-form .link{font:inherit;font-size:13px;border:0;background:none;color:var(--accent);cursor:pointer;padding:0;align-self:flex-start}
    .auth-form .row .link{align-self:center}
    .auth-form .msg{font-size:13px;min-height:1.2em;color:var(--down)}
    .auth-form .msg.ok{color:var(--accent)}
    .auth-form .privacy{font-size:11.5px;color:var(--muted);line-height:1.6}
    .auth-form .privacy a{color:inherit}
    .auth-google{display:flex;flex-direction:column;align-items:center;gap:10px}
    .auth-google-box{min-height:44px;display:flex;justify-content:center;color-scheme:light}
    .auth-google .msg{align-self:stretch;text-align:center;color:var(--text-secondary)}
    .auth-google .msg:empty{display:none}
    .auth-google .msg.err{color:var(--down)}
    .auth-google .auth-ext{display:block;font-weight:700;padding:11px 18px;border-radius:999px;background:var(--accent);color:#fff;text-decoration:none}
    .auth-or{align-self:stretch;text-align:center;font-size:12px;color:var(--muted)}
    .auth-form .row{display:flex;justify-content:space-between;align-items:center}
  `;
  document.head.appendChild(style);

  const ownSlot = document.getElementById("authSlot");
  const slot = ownSlot || document.querySelector(".topbar-in");
  const holder = document.createElement("div");
  holder.className = "auth-menu";
  if (ownSlot) slot.appendChild(holder);
  else slot.insertBefore(holder, document.getElementById("themeToggle") || null);

  const dialog = document.createElement("dialog");
  dialog.className = "auth-dialog";
  dialog.innerHTML = `<form class="auth-form" method="dialog">
    <div class="row"><h3 id="authTitle">登入</h3><button type="button" class="link" id="authClose" aria-label="關閉">關閉</button></div>
    <p class="hint" id="authHint" hidden></p>
    <div class="auth-google" id="authGoogle" hidden>
      <div class="auth-google-box" id="authGoogleBox"></div>
      <div class="msg" id="authGoogleMsg" role="status"></div>
      <div class="auth-or" id="authOr">或使用 Email</div>
    </div>
    <label id="authEmailWrap">Email<input type="email" id="authEmail" autocomplete="email" required></label>
    <label id="authPasswordWrap"><span id="authPasswordLabel">密碼</span><input type="password" id="authPassword" autocomplete="current-password" minlength="6" required></label>
    <label id="authConfirmWrap" hidden>確認新密碼<input type="password" id="authPasswordConfirm" autocomplete="new-password" minlength="6"></label>
    <button type="submit" class="primary" id="authSubmit">登入</button>
    <div class="msg" id="authMsg" role="status"></div>
    <div class="row" id="authLinks">
      <button type="button" class="link" id="authSwitch">還沒有帳號？註冊</button>
      <button type="button" class="link" id="authForgot">忘記密碼？</button>
    </div>
    <p class="privacy" id="authPrivacy">登入時會記錄登入時間、IP 位址與其對應的大略地點（國家／城市），只用於帳號安全稽核與使用統計。</p>
    <p class="privacy" id="authGooglePrivacy" hidden>登入後，你的模擬投資和回測會存到雲端，其他使用者看不到。<a href="privacy.html">隱私權說明</a></p>
  </form>`;
  document.body.appendChild(dialog);
  let mode = "in";
  let recoveryActive = false;
  let recoveryCompleted = false;
  let currentSession = null;
  const $ = (id) => document.getElementById(id);

  function openDialog() {
    if (!dialog.open) dialog.showModal();
    if (googleId && mode === "in") mountGoogle();
  }

  function mountGoogle() {
    window.TwGoogle.mount({
      box: $("authGoogleBox"), sb, clientId: googleId,
      dark: (document.documentElement.getAttribute("data-theme") || (window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark",
      onMessage: (text, isError) => {
        $("authGoogleMsg").textContent = text;
        $("authGoogleMsg").className = isError ? "msg err" : "msg";
      },
      onDone: () => dialog.close(),
    });
  }

  function errText(error, fallback) {
    const m = String(error && error.message || "");
    if (!m) return fallback;
    if (/Invalid login credentials/i.test(m)) return "Email 或密碼錯誤";
    if (/rate limit|only request this after|too many requests|429/i.test(m)) return "請求過於頻繁，請稍候再試。";
    if (/invalid.*email|unable to validate email/i.test(m)) return "請輸入有效的 Email 格式。";
    if (/same password|different from the old password/i.test(m)) return "新密碼不可與目前密碼相同，請輸入其他密碼。";
    if (/at least 6|weak|password should be/i.test(m)) return "密碼長度至少需要 6 個字元。";
    if (/session missing|not logged in|expired|invalid.*token/i.test(m)) return "重設連結已失效或過期，請重新申請「忘記密碼」。";
    return fallback ? `${fallback}：${m}` : m;
  }

  const setMode = (m) => {
    mode = m;
    const isIn = m === "in";
    const isUp = m === "up";
    const isForgot = m === "forgot";
    const isRecovery = m === "recovery";
    const isDone = m === "recovery-done";

    $("authTitle").textContent = isIn ? "登入" : isUp ? "註冊" : isForgot ? "忘記密碼" : "設定新密碼";
    $("authSubmit").textContent = isIn ? "登入" : isUp ? "註冊" : isForgot ? "寄送重設密碼信" : isRecovery ? "更新密碼" : "完成";
    $("authSubmit").disabled = false;

    const hint = $("authHint");
    hint.hidden = !(isForgot || isRecovery);
    hint.textContent = isForgot ? "請輸入註冊時的 Email，我們會寄送重設密碼連結到您的信箱。"
      : isRecovery ? "請設定您的新密碼（至少 6 個字元）。" : "";

    $("authGoogle").hidden = !(googleId && isIn);
    $("authOr").hidden = googleOnly;
    $("authGooglePrivacy").hidden = !(googleId && isIn);

    $("authEmailWrap").hidden = isRecovery || isDone;
    $("authEmail").required = !(isRecovery || isDone);

    $("authPasswordWrap").hidden = isForgot || isDone;
    $("authPasswordLabel").textContent = isRecovery ? "新密碼" : "密碼";
    $("authPassword").required = !(isForgot || isDone);
    $("authPassword").autocomplete = isIn ? "current-password" : "new-password";
    if (isForgot || isRecovery || isDone) $("authPassword").value = "";

    $("authConfirmWrap").hidden = !isRecovery;
    $("authPasswordConfirm").required = isRecovery;
    $("authPasswordConfirm").autocomplete = "new-password";
    $("authPasswordConfirm").value = "";

    $("authLinks").hidden = isRecovery || isDone;
    $("authSwitch").hidden = isRecovery || isDone;
    $("authSwitch").textContent = isIn ? "還沒有帳號？註冊" : isUp ? "已有帳號？登入" : "返回登入";
    $("authForgot").hidden = !isIn;
    $("authPrivacy").hidden = isForgot || isRecovery || isDone;

    if (googleOnly) { // 這一頁只有 Google 登入；密碼欄位、註冊和忘記密碼都收起來
      for (const id of ["authEmailWrap", "authPasswordWrap", "authConfirmWrap", "authSubmit", "authMsg", "authLinks", "authPrivacy"]) $(id).hidden = true;
      $("authEmail").required = $("authPassword").required = false;
    }

    const msg = $("authMsg");
    msg.className = isDone ? "msg ok" : "msg";
    msg.textContent = isDone ? "密碼已更新完成，目前為已登入狀態。" : "";
  };

  $("authSwitch").addEventListener("click", () => setMode(mode === "in" ? "up" : "in"));
  $("authForgot").addEventListener("click", () => setMode("forgot"));
  $("authClose").addEventListener("click", () => dialog.close());

  async function recordLogin() {
    try { await sb.functions.invoke("record-login", { method: "POST", body: {} }); } catch (_) { /* 記錄失敗不影響登入 */ }
  }

  dialog.querySelector("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (mode === "recovery-done") { dialog.close(); return; }
    const email = $("authEmail").value.trim();
    const password = $("authPassword").value;
    const confirm = $("authPasswordConfirm").value;
    const msg = $("authMsg");
    const submitBtn = $("authSubmit");
    msg.className = "msg";

    if (mode === "forgot") {
      if (!email) { msg.textContent = "請輸入 Email。"; return; }
      msg.textContent = "寄送中…";
      submitBtn.disabled = true;
      try {
        const { error } = await sb.auth.resetPasswordForEmail(email, { redirectTo: redirectUrl() });
        if (error) { msg.textContent = errText(error, "寄送失敗，請稍後再試"); return; }
        msg.className = "msg ok";
        msg.textContent = "若此 Email 已註冊，我們已寄出重設密碼信，請至信箱查看（也請留意垃圾郵件匣）。";
      } catch (err) {
        msg.textContent = errText(err, "寄送失敗，請稍後再試");
      } finally {
        submitBtn.disabled = false;
      }
      return;
    }

    if (mode === "recovery") {
      if (password.length < 6) { msg.textContent = "密碼長度至少需要 6 個字元。"; return; }
      if (password !== confirm) { msg.textContent = "兩次輸入的新密碼不一致，請重新確認。"; return; }
      msg.textContent = "更新中…";
      submitBtn.disabled = true;
      try {
        const { data, error } = await sb.auth.updateUser({ password });
        if (error) { msg.textContent = errText(error, "更新密碼失敗"); return; }
        recoveryActive = false;
        recoveryCompleted = true;
        pendingInitialRecovery = false;
        if (hasRecoveryParam()) {
          try {
            const cleanParams = new URLSearchParams(location.search || "");
            cleanParams.delete("type");
            const qs = cleanParams.toString();
            history.replaceState(null, "", location.pathname + (qs ? `?${qs}` : ""));
          } catch (_) {}
        }
        setMode("recovery-done");
        const nextSession = (data && data.session) || ((await sb.auth.getSession()).data || {}).session || currentSession;
        await render(nextSession);
      } catch (err) {
        msg.textContent = errText(err, "更新密碼失敗");
      } finally {
        submitBtn.disabled = false;
      }
      return;
    }

    msg.textContent = "處理中…";
    submitBtn.disabled = true;
    try {
      if (mode === "up") {
        const { data, error } = await sb.auth.signUp({ email, password, options: { emailRedirectTo: redirectUrl() } });
        if (error) { msg.textContent = errText(error, "註冊失敗"); return; }
        if (data && data.session) { await recordLogin(); dialog.close(); return; }
        msg.className = "msg ok"; msg.textContent = "已寄出驗證信，請到信箱點連結完成註冊後再登入。";
        return;
      }
      const { error } = await sb.auth.signInWithPassword({ email, password });
      if (error) { msg.textContent = errText(error, "登入失敗"); return; }
      await recordLogin();
      dialog.close();
    } catch (err) {
      msg.textContent = errText(err, mode === "up" ? "註冊失敗" : "登入失敗");
    } finally {
      submitBtn.disabled = false;
    }
  });

  document.addEventListener("click", () => {
    const pop = holder.querySelector(".auth-pop");
    if (pop) pop.hidden = true;
  });

  // 還有變更沒存到雲端時先問；使用者選擇不登出就回傳 false
  async function readyToLeave() {
    const acct = window.twAccount;
    if (!acct || await acct.beforeSignOut()) return true;
    if (!window.confirm("還有變更沒存到雲端，現在登出會遺失這些變更。仍要登出嗎？")) return false;
    await acct.beforeSignOut({ force: true });
    return true;
  }

  async function signOut() {
    if (!(await readyToLeave())) return;
    if (googleId) window.TwGoogle.signedOut();
    if (googleOnly) await sb.auth.signOut({ scope: "local" }); // 只登出這台裝置，其他裝置照常
    else await sb.auth.signOut();
  }

  async function deleteAccount() {
    if (!window.confirm("要永久刪除你的帳號，以及雲端裡所有的模擬投資和回測嗎？刪除後無法復原。")) return;
    const { error } = await sb.rpc("delete_my_account");
    if (error) {
      window.alert(/admin account/.test(error.message || "") ? "管理員帳號不能從這裡刪除。" : "刪除沒有成功，資料都還在。請稍後再試。");
      return;
    }
    if (window.twAccount) await window.twAccount.beforeSignOut({ force: true });
    if (googleId) window.TwGoogle.signedOut();
    await sb.auth.signOut({ scope: "local" });
    window.alert("帳號和雲端資料都已刪除。");
  }

  async function render(session) {
    currentSession = session || null;
    if (!session) {
      holder.innerHTML = `<button type="button" class="auth-btn">登入</button>`;
      holder.querySelector("button").addEventListener("click", () => { setMode("in"); openDialog(); });
      return;
    }
    let isAdmin = false;
    try { const { data } = await sb.rpc("is_login_admin"); isAdmin = !!data; } catch (_) {}
    const email = (session.user && session.user.email) || "";
    const label = email ? email.split("@")[0] : "帳號";
    holder.innerHTML = `<button type="button" class="auth-btn" aria-haspopup="true">${esc(label)} ▾</button>
      <div class="auth-pop" hidden><div class="who">${esc(email)}</div>
      ${recoveryActive ? '<button type="button" data-recovery>設定新密碼</button>' : ""}
      ${isAdmin ? '<a href="admin.html">訪客分析後台</a>' : ""}<button type="button" data-out>登出</button>
      ${googleId && !isAdmin ? '<a href="privacy.html">隱私權說明</a><button type="button" data-del>刪除帳號與資料</button>' : ""}</div>`;
    const pop = holder.querySelector(".auth-pop");
    holder.querySelector(".auth-btn").addEventListener("click", (e) => { e.stopPropagation(); pop.hidden = !pop.hidden; });
    const recBtn = holder.querySelector("[data-recovery]");
    if (recBtn) recBtn.addEventListener("click", () => { pop.hidden = true; setMode("recovery"); openDialog(); });
    holder.querySelector("[data-out]").addEventListener("click", signOut);
    const delBtn = holder.querySelector("[data-del]");
    if (delBtn) delBtn.addEventListener("click", deleteAccount);
  }

  function enterRecovery(session) {
    recoveryActive = true;
    currentSession = session || currentSession;
    if (mode !== "recovery") setMode("recovery");
    openDialog();
    render(currentSession);
  }

  sb.auth.getSession().then(({ data }) => {
    const session = data && data.session;
    if (pendingInitialRecovery && !recoveryCompleted && session) {
      enterRecovery(session);
      return;
    }
    render(session);
  });

  sb.auth.onAuthStateChange((event, session) => {
    if (event === "PASSWORD_RECOVERY") {
      enterRecovery(session);
      return;
    }
    if (event === "SIGNED_IN") {
      if (recoveryActive || (pendingInitialRecovery && !recoveryCompleted)) {
        enterRecovery(session);
        return;
      }
      render(session);
      return;
    }
    if (event === "SIGNED_OUT") {
      recoveryActive = false;
      pendingInitialRecovery = false;
      render(null);
      return;
    }
    if (event === "USER_UPDATED") {
      render(session);
    }
  });
})();
