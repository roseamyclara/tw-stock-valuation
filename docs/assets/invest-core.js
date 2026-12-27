/* 持股試算 — 模擬投資與策略回測共用的計算（純函式，不碰畫面；scripts/test_invest.cjs 會核對）
 *
 * 價格一律用當天實際成交的價格（未還原權息、未換算面額），期間發生的事另外一件一件套到持股上：
 *   除息  現金股利 ＝ 除息前股數 × 每股現金，累計成「股息」，不再投入
 *   除權  股數 × (1 ＋ 每股配股)
 *   減資  股數 × 換發比例；退還股款的減資另外收到現金，算進價差
 *   換股  面額變更，股數 × 倍數
 * 不足 1 股的部分按面額 10 元折成現金，算進價差。
 *
 * 事件 {d: "2026-07-14", cash, stk, ratio, refund, split}，欄位缺的就是沒有。同一天除權又除息時，
 * 現金與配股都以除權息前的股數計算。買進當天不參加當天的除權息（除權息日是第一個不含權息的日子，
 * 當天買已經是除完的價格），賣出當天有參加。 */
(() => {
  "use strict";

  const PAR = 10;
  const SHARES_PER_LOT = 1000;
  const DEFAULT_COST = { feeRate: 0.1425, minFee: 20, taxRate: 0.3 }; // 百分比、元、百分比

  /** 手續費：成交金額 × 費率，不到 1 元捨去，低於最低手續費就收最低手續費 */
  const feeOf = (amount, c) => (amount <= 0 || !c.feeRate ? 0 : Math.max(Number(c.minFee) || 0, Math.floor(amount * c.feeRate / 100 + 1e-6)));
  const taxOf = (amount, c) => Math.floor(amount * (c.taxRate || 0) / 100 + 1e-6);

  /** 預算買得起的股數（含手續費不超過預算）；整張時取整張 */
  function sharesFor(budget, price, unit, c) {
    if (!(budget > 0) || !(price > 0)) return 0;
    let n = Math.floor(budget / price / unit + 1e-9) * unit;
    while (n > 0 && n * price + feeOf(n * price, c) > budget + 1e-6) n -= unit;
    return n;
  }

  /**
   * 把 (from, to] 之間的事件依序套到持股上。
   * 回傳 {shares, cash 現金股利, other 減資退款與畸零股折現, log: [...]}
   */
  function hold(shares, events, from, to) {
    let n = shares, cash = 0, other = 0;
    const log = [];
    for (const e of events || []) {
      if (e.d <= from || e.d > to) continue;
      const before = n;
      const got = e.cash ? before * e.cash : 0;
      let refund = e.refund ? before * e.refund : 0;
      let after = before * (1 + (e.stk || 0)) * (e.ratio || 1) * (e.split || 1);
      const whole = Math.floor(after + 1e-6);
      const odd = after - whole > 1e-6 ? (after - whole) * PAR : 0;
      cash += got;
      other += refund + odd;
      n = whole;
      log.push({ ...e, before, after: n, got, refund, odd });
    }
    return { shares: n, cash, other, log };
  }

  /** 第一筆日期 >= day 的位置；沒有就回傳長度 */
  function lowerBound(rows, day) {
    let a = 0, b = rows.length;
    while (a < b) { const m = (a + b) >> 1; if (rows[m].d < day) a = m + 1; else b = m; }
    return a;
  }

  const daysBetween = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5);
  const LATE_DAYS = 31; // 選的日期之後超過這麼多天才有第一筆成交，就當作那時還買不到

  /**
   * 一檔的回測：在 start 當天（或之後第一個有成交的交易日）用收盤價買進，抱到 end（或之前最後一個有成交的交易日）賣出。
   * rows: [{d, c}] 由舊到新的實際收盤；回傳 {ok:false, why, ...} 或 {ok:true, ...}
   */
  function backtest(rows, events, opt) {
    const { start, end, budget, unit = 1, cost = DEFAULT_COST, late = false } = opt;
    if (!rows.length) return { ok: false, why: "none" };
    const i = lowerBound(rows, start);
    if (i >= rows.length || rows[i].d > end) return { ok: false, why: "ended", last: rows[rows.length - 1].d };
    if (daysBetween(start, rows[i].d) > LATE_DAYS && !late) return { ok: false, why: i === 0 ? "early" : "halt", first: rows[i].d };
    let j = lowerBound(rows, end);
    if (j >= rows.length || rows[j].d > end) j--;
    if (j <= i) return { ok: false, why: "short", first: rows[i].d };
    const buy = rows[i], sell = rows[j];
    const n0 = sharesFor(budget, buy.c, unit, cost);
    if (!n0) return { ok: false, why: "budget", price: buy.c, buyDate: buy.d };
    const paid = n0 * buy.c, buyFee = feeOf(paid, cost);
    const h = hold(n0, events, buy.d, sell.d);
    const gross = h.shares * sell.c, sellFee = feeOf(gross, cost), tax = taxOf(gross, cost);
    const fees = buyFee + sellFee + tax;
    const price = gross + h.other - paid;            // 價差（含配股、減資換股後的市值）
    const total = price + h.cash - fees;
    return {
      ok: true, i, j, buyDate: buy.d, buyPrice: buy.c, sellDate: sell.d, sellPrice: sell.c,
      shares0: n0, shares: h.shares, paid, buyFee, gross, sellFee, tax, fees,
      price, cash: h.cash, other: h.other, total, ret: total / (paid + buyFee) * 100, log: h.log,
      lateBy: daysBetween(start, buy.d), earlyBy: daysBetween(sell.d, end),
    };
  }

  /** 每個日期的持有價值（市值＋累計現金），畫走勢用；沒成交的日子沿用前一筆收盤 */
  function valueLine(rows, events, r, days) {
    const out = [];
    let k = r.i, ev = 0, n = r.shares0, cash = 0;
    const es = (events || []).filter((e) => e.d > r.buyDate && e.d <= r.sellDate);
    for (const d of days) {
      if (d < r.buyDate) { out.push(null); continue; }
      while (k + 1 <= r.j && rows[k + 1].d <= d) k++;
      while (ev < es.length && es[ev].d <= rows[k].d) { const h = hold(n, [es[ev]], "", "9999"); n = h.shares; cash += h.cash + h.other; ev++; }
      out.push(n * rows[k].c + cash);
    }
    return out;
  }

  /**
   * 持有期間裡，股利、減資紀錄解釋不了的價格斷點。減資或換股沒算到時，恢復買賣那天股價會憑空變成好幾倍，
   * 報酬就完全不對，所以分成兩級：
   *   bad = true   報酬不能信，不列入排名（停止交易超過一年、停牌後跳升像是查不到的減資、上市櫃單日變動一半以上）
   *   bad = false  可能只是冷門股或興櫃的正常波動，照算但標「待確認」
   * redFrom: {l, o} 上市、上櫃從哪天起查得到減資；興櫃沒有減資的整批資料。
   * kind: "gone" 長期沒有交易、"red" 像是減資、"jump" 變動太大
   */
  function breaks(rows, events, from, to, redFrom = {}) {
    const out = [];
    let run = 0, e = 0; // run：在同一個市場連續第幾筆（掛牌頭幾天沒有漲跌幅限制）
    const es = events || [];
    for (let i = 1; i < rows.length && rows[i].d <= to; i++) {
      const a = rows[i - 1], b = rows[i];
      run = a.m === b.m ? run + 1 : 0;
      while (e < es.length && es[e].d <= a.d) e++;
      if (a.d < from) continue;
      let ref = a.c;
      for (let k = e; k < es.length && es[k].d <= b.d; k++) {
        const v = es[k];
        ref = (ref - (v.cash || 0) - (v.refund || 0)) / ((1 + (v.stk || 0)) * (v.ratio || 1) * (v.split || 1));
      }
      const x = ref > 0 ? b.c / ref - 1 : 9, gap = daysBetween(a.d, b.d);
      const add = (kind, bad) => out.push({ d: b.d, last: a.d, before: a.c, after: b.c, gap, kind, bad });
      if (gap > 365) { add("gone", true); continue; }
      const stop = gap >= 8; // 減資換發新股至少停止買賣一週以上
      if (b.m === "e" && a.m === "e") {
        if (stop && x > 0.6) add("red", true);
        else if (stop && x > 0.25 && gap <= 60) add("red", false);
        else if (x > 0.6 || x < -0.5) add("jump", false);
      } else if (a.m !== b.m || run < 6) {
        if (x > 1.5 || x < -0.6) add("jump", false);
      } else {
        const known = redFrom[b.m] && b.d >= redFrom[b.m];
        if (stop && x > (known ? 0.5 : 0.15)) add("red", true);
        else if (x > 0.5 || x < -0.5) add("jump", true);
        else if (x > 0.3 || x < -0.3) add("jump", false);
      }
    }
    return out;
  }

  /** 併入面額變更（K 線索引的 splits）並依日期排序；同一天的事合成一筆 */
  function mergeEvents(divs, splits) {
    const by = new Map();
    const at = (d) => by.get(d) || by.set(d, { d }).get(d);
    for (const [d, cash, stk, ratio, refund] of divs || []) {
      const e = at(d);
      if (cash) e.cash = (e.cash || 0) + cash;
      if (stk) e.stk = (e.stk || 0) + stk;
      if (ratio) e.ratio = (e.ratio || 1) * ratio;
      if (refund) e.refund = (e.refund || 0) + refund;
    }
    for (const [d, n] of splits || []) at(d).split = n;
    return [...by.values()].sort((a, b) => (a.d < b.d ? -1 : 1));
  }

  // ---------------------------------------------------------------- 市值
  const SHARES_LATE = 31; // 第一次查到股數之前、最後一次更新之後，最多容許差這麼多天

  /**
   * 某一天的發行股數；查不到回 null。
   * enc: data/invest/shares.json 的一檔 [日序, 千股, 相隔天數, 千股增減, ...]；asOf 是這個市場的股數更新到哪一天。
   * 股數是 0 的那段表示當時不在市場的報表裡，也算查不到，不拿別天的股數代替。
   */
  function sharesOn(enc, day, asOf) {
    if (!enc || !enc.length) return null;
    const t = Math.round(Date.parse(day + "T00:00:00Z") / 864e5);
    if (asOf && daysBetween(asOf, day) > SHARES_LATE) return null;
    let d = enc[0], n = enc[1];
    if (t < d) return d - t <= SHARES_LATE && n > 0 ? n * 1000 : null;
    for (let i = 2; i < enc.length && d + enc[i] <= t; i += 2) { d += enc[i]; n += enc[i + 1]; }
    return n > 0 ? n * 1000 : null;
  }

  /** 市值（元）在不在範圍內；min、max 是億元，0 是不限，剛好等於也算 */
  const capFits = (cap, min, max) => (!(min > 0) || cap >= min * 1e8) && (!(max > 0) || cap <= max * 1e8);

  /** 買進條件；資料一期一檔（scripts/conditions.py），只用買進日已經過了公布期限的那一期 */
  const CONDS = [
    { k: "ps", name: "股價營收比", unit: "倍", of: "rev" }, { k: "pe", name: "本益比", unit: "倍", of: "fin" },
    { k: "ry", name: "月營收年增", unit: "%", of: "rev" }, { k: "cy", name: "累計營收年增", unit: "%", of: "rev" },
    { k: "ny", name: "淨利年增", unit: "%", of: "fin" }, { k: "dy", name: "合約負債年增", unit: "%", of: "fin" },
  ];
  const DUE = { // 法定申報期限 [季, 月, 日, 跨到下一年]；金融保險業取各業別裡最晚的，興櫃只有第二季和年度
    l: [[1, 5, 15, 0], [2, 8, 14, 0], [3, 11, 14, 0], [4, 3, 31, 1]],
    fi: [[1, 5, 30, 0], [2, 8, 31, 0], [3, 11, 29, 0], [4, 3, 31, 1]],
    e: [[2, 8, 31, 0], [4, 4, 30, 1]],
  };
  const two = (n) => String(n).padStart(2, "0");

  /** 期限遇假日順延到下一個開市日，那天收盤後才公布的也要排除，所以再隔一天才算公布。cal 是開市日清單 */
  function publicFrom(due, cal) {
    let lo = 0, hi = cal.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (cal[m] < due) lo = m + 1; else hi = m; }
    const open = lo ? cal[lo] : null; // 清單沒有涵蓋到的日子只避開週末
    const d = new Date(`${open || due}T00:00:00Z`);
    if (!open) while (d.getUTCDay() % 6 === 0) d.setUTCDate(d.getUTCDate() + 1);
    d.setUTCDate(d.getUTCDate() + 1);
    return d.toISOString().slice(0, 10);
  }
  const dueOf = (p, market, finance) => {
    const y = Number(p.slice(0, 4));
    if (p[4] === "-") { const m = Number(p.slice(5)); return m === 12 ? `${y + 1}-01-10` : `${y}-${two(m + 1)}-10`; }
    const x = DUE[market === "e" ? "e" : finance ? "fi" : "l"].find((q) => q[0] === Number(p[5]));
    return x ? `${y + x[3]}-${two(x[1])}-${two(x[2])}` : null;
  };

  /** 某天已經公布的最新一期：{rev: "2023-11", fin: "2023Q3"} */
  function periodsOn(day, market, finance, cal) {
    let y = Number(day.slice(0, 4)), m = Number(day.slice(5, 7)), rev, fin;
    do { m--; if (!m) { m = 12; y--; } rev = `${y}-${two(m)}`; } while (publicFrom(dueOf(rev), cal) > day);
    y = Number(day.slice(0, 4));
    for (let q = 4; !fin; q--) {
      if (!q) { q = 4; y--; }
      const due = dueOf(`${y}Q${q}`, market, finance);
      if (due && publicFrom(due, cal) <= day) fin = `${y}Q${q}`;
    }
    return { rev, fin };
  }

  const NET_WHY = ["", "去年同期虧損、這期賺錢（轉盈），算不出年增率", "去年同期虧損、這期虧得比較少，算不出年增率", "去年同期虧損、這期虧得更多，算不出年增率", "去年同期賺錢、這期虧損（轉虧），算不出年增率", "去年同期淨利是 0，算不出年增率"];
  /**
   * 買進時的六個數字。r、f 是營收檔、財報檔裡這一檔的那一列，cap 是市值（元）。
   * 每個是 {v} 數字、{why} 有資料但算不出來（當作不符合），或 {none} 查不到（不列入）。
   */
  function condValues(cap, r, f) {
    const noRev = { none: "查不到當時已經公布的月營收" }, noFin = { none: "查不到當時已經公布的財報" }, noCap = { none: "查不到當時的發行股數，算不出市值" };
    const yoy = (v) => (v == null ? { why: "去年同期沒有營收，算不出年增率" } : { v });
    return {
      ps: !r ? noRev : r[3] == null ? { none: "當時還沒有完整 12 個月的營收" } : cap == null ? noCap : { v: cap / (r[3] * 1000) },
      pe: !f || f[0] == null ? noFin : f[1] == null ? { none: "當時還湊不齊近四季的淨利" } : f[1] <= 0 ? { why: "近四季虧損，沒有本益比" } : cap == null ? noCap : { v: cap / (f[1] * 1000) },
      ry: r ? yoy(r[1]) : noRev, cy: r ? yoy(r[2]) : noRev,
      ny: !f || f[0] == null ? noFin : f[2] != null ? { v: f[2] } : f[3] ? { why: NET_WHY[f[3]] } : { none: "查不到去年同期的淨利" },
      dy: !f ? noFin : f[4] == null ? { none: "財報沒有單獨列出這期或去年同期的合約負債" } : { v: f[4] },
    };
  }
  /** 上下限是字串，空的是不限 */
  const inRange = (v, min, max) => (min === "" || v >= Number(min)) && (max === "" || v <= Number(max));

  /** 大盤指數檔 → {d: [日期], p: [加權指數], t: [加權指數含股息]} */
  function indexSeries(doc) {
    const sum = (xs) => { let a = 0; return xs.map((x) => (a += x)); };
    return { d: sum(doc.d).map((x) => new Date(x * 864e5).toISOString().slice(0, 10)), p: sum(doc.p), t: sum(doc.t) };
  }

  /**
   * 同樣的錢、同樣的買賣日改買大盤會變多少：每檔的投入金額從它的買進日起跟著指數走，到它的賣出日為止，還沒買進前算現金。
   * lots: [{buyDate, sellDate, cost}]；回傳每個日期的合計金額。指數沒有涵蓋到就回傳 null。
   */
  function indexLine(dates, v, lots, days) {
    const at = (d) => { let lo = 0, hi = dates.length; while (lo < hi) { const m = (lo + hi) >> 1; if (dates[m] <= d) lo = m + 1; else hi = m; } return lo ? v[lo - 1] : null; };
    const first = lots.reduce((a, l) => (l.buyDate < a ? l.buyDate : a), "9999"), last = lots.reduce((a, l) => (l.sellDate > a ? l.sellDate : a), "");
    if (!dates.length || first < dates[0] || daysBetween(dates[dates.length - 1], last) > 10) return null;
    const base = lots.map((l) => at(l.buyDate));
    return days.map((d) => lots.reduce((a, l, i) => a + (d < l.buyDate ? l.cost : l.cost * at(d > l.sellDate ? l.sellDate : d) / base[i]), 0));
  }

  /** 市場代碼，順序固定；選了哪些市場存成字串，例如 "lo" 是上市和上櫃 */
  const MARKETS = { l: "上市", o: "上櫃", e: "興櫃" };
  const marketSet = (s) => Object.keys(MARKETS).filter((m) => String(s).includes(m)).join("");
  const marketText = (s) => [...marketSet(s)].map((m) => MARKETS[m]).join("、");

  // ---------------------------------------------------------------- 模擬投資的一筆持股
  /**
   * lot {id, code, buyDate, buyPrice, shares, from, cost, fee, cash, other}
   * from 之後的除權息還沒結算；cost、fee、cash、other 是這筆剩下的股數攤到的買進成本、買進手續費、已結算股息、其他現金。
   * price、day 是最新收盤與它的日期。回傳目前狀態（賣出費用另列，不先扣）。
   */
  function lotNow(lot, events, price, day) {
    const h = hold(lot.shares, events, lot.from, day > lot.from ? day : lot.from);
    const value = h.shares * price;
    const cash = lot.cash + h.cash, other = lot.other + h.other;
    const gain = value + other - lot.cost;
    const total = gain + cash - lot.fee;
    return { shares: h.shares, value, cash, other, gain, total, ret: total / (lot.cost + lot.fee) * 100, log: h.log };
  }

  /** 賣出 n 股：回傳 {sold 已實現的一筆, rest 剩下的持股或 null} */
  function sell(lot, events, n, price, day, cost) {
    const now = lotNow(lot, events, price, day);
    n = Math.min(Math.floor(n), now.shares);
    if (!(n > 0)) return null;
    const f = n / now.shares, amount = n * price;
    const sellFee = feeOf(amount, cost), tax = taxOf(amount, cost);
    const part = { cost: lot.cost * f, fee: lot.fee * f, cash: now.cash * f, other: now.other * f };
    const gain = amount + part.other - part.cost;
    const total = gain + part.cash - part.fee - sellFee - tax;
    const sold = { id: lot.id + "-" + day + "-" + now.shares, code: lot.code, name: lot.name, buyDate: lot.buyDate, buyPrice: lot.buyPrice,
      shares: n, ...part, sellDate: day, sellPrice: price, sellFee, tax, gain, total, ret: total / (part.cost + part.fee) * 100 };
    const rest = n === now.shares ? null : { ...lot, shares: now.shares - n, from: day > lot.from ? day : lot.from,
      cost: lot.cost - part.cost, fee: lot.fee - part.fee, cash: now.cash - part.cash, other: now.other - part.other };
    return { sold, rest };
  }

  const api = { SHARES_PER_LOT, DEFAULT_COST, feeOf, taxOf, sharesFor, hold, lowerBound, backtest, valueLine, breaks, mergeEvents, sharesOn, capFits, MARKETS, marketSet, marketText, indexSeries, indexLine, CONDS, publicFrom, dueOf, periodsOn, condValues, inRange, lotNow, sell, daysBetween };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else window.InvestCore = api;
})();
