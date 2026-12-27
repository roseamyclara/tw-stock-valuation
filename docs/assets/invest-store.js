/* 模擬投資與策略回測的個人資料 — 讀寫都只經過這裡（window.InvestStore）
 *
 * 目前存在這個瀏覽器的 localStorage，鍵名 tw_invest_v1。整份是一個 JSON 物件：
 *   { v: 1, updatedAt: ISO 時間,
 *     settings: { sizeMode: "amount" | "shares", amount: 每檔買進金額（元）, shares: 每檔買進股數,
 *                 feeRate, minFee, taxRate },
 *     stars: { 代號: 加入收藏的 ISO 時間 },
 *     lots:  [ 持有中的每一筆，欄位見 invest-core.js 的 lotNow ],
 *     sold:  [ 已賣出的每一筆，欄位見 invest-core.js 的 sell ],
 *     backtest: { codes: [代號], label: 名單來源說明, start, end, budget, unit: 1 | 1000, late,
 *                 capMin, capMax: 買進日市值的下限與上限（億元，0 是不限）,
 *                 markets: 買進日在哪些市場才買，l 上市、o 上櫃、e 興櫃，三個都有（"loe"）就是不限,
 *                 psMin, psMax, peMin, … dyMax: 六個買進條件的下限與上限，數字寫成字串，"" 是不限（代碼見 invest-core.js 的 CONDS）,
 *                 ran: 上次按「開始回測」時用的名單、設定與費率（JSON 字串，見 invest-backtest.js 的 pack），"" 是沒有 } }
 *
 * 要換成雲端時，把 useBackend({ load(), save(doc) }) 換上去即可：load 回傳整份物件或 null（還沒有雲端資料），
 * save 收到整份物件。換上時雲端沒有資料就把這個瀏覽器的資料帶過去，有的話以雲端為準；瀏覽器裡的那份不會刪。 */
(() => {
  "use strict";
  const KEY = "tw_invest_v1";
  const COND_KEYS = ["ps", "pe", "ry", "cy", "ny", "dy"].flatMap((k) => [`${k}Min`, `${k}Max`]);
  const DEFAULTS = () => ({
    v: 1, updatedAt: null,
    settings: { sizeMode: "amount", amount: 100000, shares: 1000, feeRate: 0.1425, minFee: 20, taxRate: 0.3 },
    stars: {}, lots: [], sold: [],
    backtest: { codes: [], label: "", start: "", end: "", budget: 100000, unit: 1, late: false, capMin: 0, capMax: 0, markets: "loe", ran: "", ...Object.fromEntries(COND_KEYS.map((k) => [k, ""])) },
  });

  /** 補齊缺的欄位、丟掉形狀不對的內容，舊資料或手動改壞的資料都不會讓頁面壞掉 */
  function clean(x) {
    const d = DEFAULTS();
    if (!x || typeof x !== "object" || x.v !== 1) return d;
    const plain = (o) => (o && typeof o === "object" && !Array.isArray(o) ? o : {});
    d.updatedAt = typeof x.updatedAt === "string" ? x.updatedAt : null;
    for (const k of ["settings", "backtest"]) {
      const o = plain(x[k]);
      for (const f in d[k]) if (typeof o[f] === typeof d[k][f] && !(typeof o[f] === "number" && !(o[f] >= 0))) d[k][f] = o[f];
    }
    for (const k of COND_KEYS) if (!/^-?\d{1,7}(\.\d{1,4})?$/.test(d.backtest[k])) d.backtest[k] = "";
    d.backtest.markets = [..."loe"].filter((m) => d.backtest.markets.includes(m)).join("");
    const code = (c) => /^[0-9A-Z]{4,6}$/.test(c);
    d.backtest.codes = [...new Set((Array.isArray(plain(x.backtest).codes) ? x.backtest.codes : []).map(String).filter(code))];
    for (const [c, t] of Object.entries(plain(x.stars))) if (code(c)) d.stars[c] = String(t);
    const num = (o, ks) => ks.every((k) => Number.isFinite(o[k]));
    d.lots = (Array.isArray(x.lots) ? x.lots : []).filter((l) => l && code(l.code) && l.shares > 0 && num(l, ["buyPrice", "shares", "cost", "fee", "cash", "other"]) && l.buyDate && l.from);
    d.sold = (Array.isArray(x.sold) ? x.sold : []).filter((l) => l && code(l.code) && num(l, ["shares", "buyPrice", "sellPrice", "cost", "total"]) && l.sellDate);
    return d;
  }

  function readLocal() {
    try { return clean(JSON.parse(localStorage.getItem(KEY))); } catch (_) { return DEFAULTS(); }
  }

  let doc = readLocal();
  let backend = null, saveOk = true;
  const listeners = new Set();
  const tell = () => { for (const f of listeners) f(doc); };

  function persist() {
    try { localStorage.setItem(KEY, JSON.stringify(doc)); saveOk = true; } catch (_) { saveOk = false; }
    if (backend) Promise.resolve(backend.save(doc)).catch((e) => console.error("雲端儲存失敗", e));
  }

  /** 修改資料的唯一入口：change(d) 直接改 d */
  function update(change) {
    if (!backend) doc = readLocal(); // 另一個分頁可能剛改過，先拿最新的再改
    change(doc);
    doc.updatedAt = new Date().toISOString();
    persist();
    tell();
    return doc;
  }

  // 同一個瀏覽器的其他分頁改了資料
  window.addEventListener("storage", (e) => { if (e.key === KEY && !backend) { doc = readLocal(); tell(); } });

  async function useBackend(b) {
    if (!b) { backend = null; doc = readLocal(); tell(); return doc; }
    const remote = await b.load();
    const local = readLocal();
    backend = b;
    if (remote) doc = clean(remote);
    else { doc = local; await b.save(doc); }
    tell();
    return doc;
  }

  window.InvestStore = {
    get: () => doc, update, clean, useBackend,
    subscribe(f) { listeners.add(f); return () => listeners.delete(f); },
    get saved() { return saveOk; },
  };
})();
