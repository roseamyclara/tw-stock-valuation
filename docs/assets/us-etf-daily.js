/* 美股 ETF 排行的每日價格：只有網站主人登入後才有，其他人（包括別的登入帳號）看到的一樣是公開資料。
 * 價格由 Supabase 的 us-etf-prices 現抓，只放在這個分頁的記憶體裡，不存進瀏覽器。
 * 載入順序：us-etf.js、supabase-js、supabase-config.js、auth.js 之後。 */
(function () {
  "use strict";
  const sb = window.twAuth, page = window.EtfPage, note = document.getElementById("dailyNote");
  if (!sb || !page) return;
  const TEXT = {
    no_keys: "每日價格還沒設定好：Supabase 裡少了 Alpaca 的兩個金鑰。現在顯示的是公開資料的價格。",
    bad_keys: "Alpaca 不接受目前的金鑰，請重新產生再存一次。現在顯示的是公開資料的價格。",
    not_allowed: "Alpaca 說這個帳號不能看這些價格。現在顯示的是公開資料的價格。",
    too_many: "一分鐘內查太多次了，請等一分鐘再試。",
  };
  const OTHER = "每日價格暫時抓不到，請稍後再試。";
  const zh = (d) => d.replace(/-/g, "/");
  const say = (text) => { note.textContent = text; note.hidden = !text; };

  async function call(body) {
    const { data, error } = await sb.functions.invoke("us-etf-prices", { body });
    if (!error) return data;
    let code = "";
    try { code = (await error.context.json()).error || ""; } catch (_) { /* 沒有部署或連不上 */ }
    const e = new Error(TEXT[code] || OTHER);
    e.code = code;
    e.shown = true;
    throw e;
  }

  // 等頁面的公開資料載好，才知道要從哪一天接下去
  const lastPublic = async () => {
    for (let i = 0; i < 100 && !page.lastPublic(); i++) await new Promise((r) => setTimeout(r, 100));
    return page.lastPublic();
  };
  let turn = 0;
  async function start() {
    const mine = ++turn;
    try {
      const st = await call({ mode: "status", since: await lastPublic() });
      if (mine !== turn || !st || !st.latest) return;
      const from = st.days[0];
      const { s } = await call({ mode: "splits", start: from, end: st.latest });
      if (mine !== turn) return;
      page.setDaily({ to: st.latest, days: st.days, splits: s, range: (symbols, a, b) => call({ mode: "range", symbols, start: a, end: b }) });
      say(`你已登入：價格每個交易日更新，現在到 ${zh(st.latest)}。比公開資料新的部分是 IEX 交易所當天最後一筆成交價，和官方收盤價會差一點，只有你看得到。`);
    } catch (e) {
      if (mine !== turn) return;
      say(TEXT[e.code] || (e.code === "upstream" || e.code === "failed" ? OTHER : "")); // 不是主人、沒有部署：不打擾
    }
  }
  function stop() {
    turn++;
    say("");
    page.setDaily(null);
  }

  // 不在 callback 裡直接呼叫 Supabase（官方文件提醒會卡住），排到下一輪
  let current = null;
  sb.auth.onAuthStateChange((event, session) => {
    const id = (session && session.user && session.user.id) || null;
    if (id === current) return;
    const had = current;
    current = id;
    setTimeout(() => { if (had) stop(); if (id) start(); }, 0);
  });
})();
