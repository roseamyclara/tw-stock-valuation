/* 模擬投資與策略回測要用的價格與股利（window.InvestData），都是站內的靜態檔，用到才下載
 *   data/invest/last.json            每檔最近一次成交的收盤價與日期（scripts/dividends.py last）
 *   data/invest/index.json           {asOf, base: 舊檔涵蓋到哪一年, years, ver, redFrom: {市場: 減資從哪天起查得到}, missing, doubt}
 *   data/invest/div-base.json        base 年底以前的股利、減資
 *   data/invest/div-<年>.json        之後每年一份，每日更新只改寫今年這份
 *   data/invest/shares.json          歷年發行股數 {asOf, from, s: {代號: [...]}}（scripts/shares.py），只有策略回測會下載
 *   data/invest/taiex.json           發行量加權股價指數與報酬指數（含股息）{asOf, d, p, t}（scripts/taiex.py），只有策略回測會下載
 *   data/invest/cond/index.json、rev-<年>-<月>.json、fin-<年>Q<季>.json   買進條件用的營收與財報（scripts/conditions.py），只下載買進日用得到的那幾期
 * 股利檔 {代號: [[日期, 每股現金, 每股配股, 減資換發比例, 減資每股退款], ...]}，尾端的 0 省略。 */
(() => {
  "use strict";
  const Core = window.InvestCore;
  const cache = new Map();
  function getJSON(path) {
    let p = cache.get(path);
    if (!p) {
      p = fetch(path).then((r) => { if (!r.ok) throw new Error(`${path} ${r.status}`); return r.json(); });
      p.catch(() => cache.delete(path));
      cache.set(path, p);
    }
    return p;
  }
  const divIndex = () => getJSON("data/invest/index.json");

  /** 某天以後的股利事件：回傳 (代號, 面額變更) => 事件陣列 */
  async function events(since) {
    const idx = await divIndex();
    const parts = [];
    const get = (k) => getJSON(`data/invest/div-${k}.json?v=${idx.ver[k]}`);
    if (since <= `${idx.base}-12-31`) parts.push(get("base"));
    for (const y of idx.years) if (since <= `${y}-12-31`) parts.push(get(y));
    const docs = await Promise.all(parts);
    return (code, splits) => Core.mergeEvents(docs.flatMap((d) => d[code] || []), splits);
  }

  const last = () => getJSON("data/invest/last.json");

  /** 歷年發行股數：回傳 (代號, 日期, 市場) => 當時的發行股數或 null */
  async function shares() {
    const doc = await getJSON("data/invest/shares.json");
    return (code, day, market) => Core.sharesOn(doc.s[code], day, doc.asOf[market]);
  }

  /** 大盤 {d: [日期], p: [加權指數], t: [加權指數含股息]} */
  const taiex = async () => Core.indexSeries(await getJSON("data/invest/taiex.json"));

  /** 買進條件的資料：回傳 async (代號, 日期, 市場) => {rev, fin, r, f}；cal 是開市日清單 */
  async function conditions(cal) {
    const idx = await getJSON("data/invest/cond/index.json"), fi = new Set(idx.fi);
    const file = (n) => (idx.ver[n] ? getJSON(`data/invest/cond/${n}.json?v=${idx.ver[n]}`) : Promise.resolve({}));
    const read = async (code, day, market) => {
      const p = Core.periodsOn(day, market, fi.has(code), cal);
      const [r, f] = await Promise.all([file(`rev-${p.rev}`), file(`fin-${p.fin}`)]);
      return { ...p, r: r[code], f: f[code] };
    };
    read.from = idx.from;
    return read;
  }

  window.InvestData = {
    last, events, divIndex, shares, taiex, conditions,
    /** 最近一次成交的收盤價 {price, day}；沒有就 null */
    async price(code) {
      const x = (await last()).p[code];
      return x ? { day: x[0], price: x[1] / 100 } : null;
    },
    closes: (code, since) => window.KLine.closes(code, since),
    splits: async (code) => { const i = await window.KLine.index(); return (i.splits && i.splits[code]) || []; },
  };
})();
