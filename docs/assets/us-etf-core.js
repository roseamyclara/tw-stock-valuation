/* 美股 ETF 排行的計算（不碰畫面，scripts/test_us_etf.cjs 會直接測這支）。
   價格檔存的是原始收盤價，分割在這裡還原；資料由 scripts/build_us_etf.py 產生。 */
const EtfCore = (() => {
  "use strict";
  const DAY = 86400000;
  const ms = (d) => Date.parse(d + "T00:00:00Z");
  const iso = (t) => new Date(t).toISOString().slice(0, 10);
  const addDays = (d, n) => iso(ms(d) + n * DAY);
  const gapDays = (a, b) => Math.round((ms(b) - ms(a)) / DAY);

  /** 往前 n 個月的同一天；那個月沒有這天就用月底。 */
  function addMonths(d, n) {
    const [y, m, day] = d.split("-").map(Number);
    const q = y * 12 + m - 1 + n;
    const last = new Date(Date.UTC(Math.floor(q / 12), (q % 12) + 1, 0)).getUTCDate();
    return `${Math.floor(q / 12)}-${String((q % 12) + 1).padStart(2, "0")}-${String(Math.min(day, last)).padStart(2, "0")}`;
  }
  const monthsBetween = (a, b) => {
    const out = [];
    for (let m = a.slice(0, 7); m <= b.slice(0, 7); m = addMonths(m + "-01", 1).slice(0, 7)) out.push(m);
    return out;
  };

  /** 區間越長，允許用越遠的日子代替（來源有些日子沒有價格）；一天的排行一定要當天。 */
  function slackFor(start, end) {
    const n = gapDays(start, end);
    return n <= 4 ? 0 : n <= 10 ? 2 : n <= 45 ? 5 : n <= 200 ? 7 : 14;
  }

  /** 算某天前後 slack 天的價格需要哪些月檔。 */
  const monthsFor = (day, slack) => monthsBetween(addDays(day, -slack), addDays(day, slack));

  /** 先找當天，再往前、最後往後找，最多差 slack 天。回 [日期, 價格] 或 null。 */
  function priceNear(months, t, day, slack, max) {
    let best = null;
    for (const m of monthsFor(day, slack)) {
      const f = months[m];
      const row = f && f.p[t];
      if (!row) continue;
      for (let i = 0; i < f.d.length; i++) {
        if (row[i] == null || (max && f.d[i] > max)) continue;
        const gap = gapDays(f.d[i], day);
        if (Math.abs(gap) > slack) continue;
        const score = gap >= 0 ? gap : 100 - gap; // 往前找優先
        if (!best || score < best[2]) best = [f.d[i], row[i], score];
      }
    }
    return best && [best[0], best[1]];
  }

  /** d0 之後到 d1（含）發生的分割，合計把舊價換成新單位要乘多少。 */
  function splitFactor(splits, t, d0, d1) {
    let f = 1;
    for (const [d, k] of (splits.s[t] || [])) if (d > d0 && d <= d1) f *= k;
    return f;
  }
  const hasGap = (splits, t, d0, d1) => (splits.g[t] || []).some(([a, b]) => a >= d0 && b <= d1);

  /** 收盤價漲跌幅。回 {rows:[{t,r,d0,d1}], young, noPrice, broken} */
  function byPrice({ etfs, months, splits, start, end }) {
    const slack = slackFor(start, end);
    const out = { rows: [], young: 0, noPrice: 0, broken: 0, slack };
    for (const e of etfs) {
      if (!e.f || e.f > addDays(start, slack)) { if (e.f) out.young++; else out.noPrice++; continue; }
      const a = priceNear(months, e.t, start, slack);
      const b = priceNear(months, e.t, end, slack, end);
      if (!a || !b || a[0] >= b[0]) { out.noPrice++; continue; }
      if (hasGap(splits, e.t, a[0], b[0])) { out.broken++; continue; }
      const r = (b[1] / (a[1] * splitFactor(splits, e.t, a[0], b[0])) - 1) * 100;
      out.rows.push({ t: e.t, e, r, d0: a[0], d1: b[0] });
    }
    return out;
  }

  /** 含配息：把 from 到 to（含）每個月的總報酬連乘。中間缺一個月就不算。 */
  function byMonths({ etfs, years, from, to }) {
    const list = monthsBetween(from + "-01", to + "-01");
    const out = { rows: [], young: 0, noPrice: 0, broken: 0 };
    for (const e of etfs) {
      let f = 1, missing = 0;
      for (const m of list) {
        const v = years[m.slice(0, 4)]?.[e.t]?.[Number(m.slice(5)) - 1];
        if (v == null) { missing++; break; }
        f *= 1 + v / 100;
      }
      if (missing) { if (e.f && e.f.slice(0, 7) >= from) out.young++; else out.noPrice++; continue; }
      out.rows.push({ t: e.t, e, r: (f - 1) * 100 });
    }
    return out;
  }

  /** 把兩份同月的價格檔合起來；同一天兩邊都有時用第一份（官方收盤價）。 */
  function mergeMonth(a, b) {
    if (!a || !b) return a || b || null;
    const d = [...new Set([...a.d, ...b.d])].sort(), p = {};
    const ia = d.map((x) => a.d.indexOf(x)), ib = d.map((x) => b.d.indexOf(x));
    for (const t of new Set([...Object.keys(a.p), ...Object.keys(b.p)])) {
      const ra = a.p[t] || [], rb = b.p[t] || [];
      p[t] = d.map((_, i) => ra[ia[i]] ?? rb[ib[i]] ?? null);
    }
    return { d, p };
  }
  /** 一段期間的價格（可能跨月）拆成月檔。 */
  function toMonths({ d, p }) {
    const out = {};
    for (const m of new Set(d.map((x) => x.slice(0, 7)))) {
      const idx = d.map((x, i) => [x, i]).filter(([x]) => x.startsWith(m)).map(([, i]) => i);
      out[m] = { d: idx.map((i) => d[i]), p: Object.fromEntries(Object.entries(p).map(([t, a]) => [t, idx.map((i) => a[i])])) };
    }
    return out;
  }
  /** 合併分割紀錄：after 之後的用 more，之前的照原本。 */
  function mergeSplits(base, more, after) {
    const s = { ...base.s };
    for (const [t, a] of Object.entries(more || {})) {
      const add = a.filter(([d]) => d > after);
      if (add.length) s[t] = [...(s[t] || []), ...add].sort((x, y) => (x[0] < y[0] ? -1 : 1));
    }
    return { s, g: { ...base.g } };
  }
  /** 官方資料最後一天和之後第一筆每日價格差太多、又沒有分割紀錄的，記成斷層，不拿來排行。 */
  function jumpGaps({ etfs, months, splits, after, to }) {
    const g = {};
    for (const e of etfs) {
      const a = priceNear(months, e.t, after, 20, after), b = priceNear(months, e.t, to, 6, to);
      if (!a || !b || b[0] <= after) continue;
      const r = b[1] / (a[1] * splitFactor(splits, e.t, a[0], b[0])), lim = e.l == null ? 1.8 : 1 + Math.abs(e.l) * 1.2;
      if (r > lim || r < 1 / lim) g[e.t] = [...(splits.g[e.t] || []), [a[0], b[0]]];
    }
    return { s: splits.s, g: { ...splits.g, ...g } };
  }

  const median = (a) => {
    if (!a.length) return null;
    const s = [...a].sort((x, y) => x - y), i = s.length >> 1;
    return s.length % 2 ? s[i] : (s[i - 1] + s[i]) / 2;
  };

  /** 每個細分類的中位數。槓桿與反向的 ETF 只算在自己的類別裡，不影響其他類別。 */
  function byCategory(rows, cats) {
    const box = cats.map(() => []);
    for (const x of rows) for (const i of x.e.c) {
      if (x.e.l != null && cats[i].g !== "槓桿與反向") continue;
      box[i].push(x);
    }
    return box.map((v, i) => ({ i, n: v.length, med: median(v.map((x) => x.r)) })).filter((x) => x.n);
  }

  return { addDays, addMonths, gapDays, monthsBetween, monthsFor, slackFor, priceNear, splitFactor, hasGap, byPrice, byMonths, byCategory, median, mergeMonth, toMonths, mergeSplits, jumpGaps };
})();
if (typeof module !== "undefined") module.exports = EtfCore;
