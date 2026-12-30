/* 三大法人買賣超與融資融券餘額的資料端：K 線圖（kline.js）最下面那張圖用。
 * window.Chips.load(code) → {rows, info}；沒有這檔時 rows 是空的
 *
 * 資料由 scripts/chips.py 產生（docs/data/chips/）：
 *   index.json          {asOf: {f: 法人到哪天, m: 融資融券到哪天}, start: {市場: {f, m}}, years, ver, noBase, pending: [還在補更早歷史的]}
 *   d/<代號>.json        分年檔以前的全部日子
 *   y/<年>/<前兩碼>.json  {s: {代號: 同一種格式}}；每日更新只改寫這一層
 * 一檔的欄位都是壓縮字串（見 unpack），每個元素是一個交易日：
 *   t 日期間隔  f 外資  i 投信  d 自營商（買賣超，張）  m 融資餘額  s 融券餘額（張，存與前一筆的差）
 * 沒有官方資料的日子是空值，不是 0。 */
(() => {
  "use strict";

  /** "+12-3z4x2" → [12, -3, 0, 0, 0, 0, null, null]：帶正負號的數、z 是連續幾個 0、x 是連續幾個空值 */
  function unpack(text) {
    const out = [];
    for (const [tok, kind, run] of (text || "").matchAll(/([zx])(\d*)|[+-]\d+/g)) {
      if (!kind) out.push(Number(tok));
      else for (let k = run ? Number(run) : 1; k > 0; k--) out.push(kind === "z" ? 0 : null);
    }
    return out;
  }

  /** 存的是與前一筆的差；空值跳過，之後接著原來的水準算 */
  function levels(diffs) {
    let v = 0;
    return diffs.map((x) => (x == null ? null : (v += x)));
  }

  /** 日期存成「比平常多隔幾天」：平常是隔 1 天，星期五之後隔 3 天。1970-01-01 是星期四 */
  function days(gaps) {
    let t = 0;
    return gaps.map((x, i) => (t += i ? x + ((t + 3) % 7 === 4 ? 3 : 1) : x));
  }

  /** → [{t: 日序, f, i, d, m, s}]，由舊到新 */
  function decode(doc) {
    if (!doc) return [];
    const t = days(unpack(doc.t)), f = unpack(doc.f), i = unpack(doc.i), d = unpack(doc.d);
    const m = levels(unpack(doc.m)), s = levels(unpack(doc.s));
    return t.map((x, k) => ({ t: x, f: f[k], i: i[k], d: d[k], m: m[k], s: s[k] }));
  }

  /** 舊檔在前、分年檔在後；日期重複時以分年檔為準 */
  function join(base, years) {
    const recent = years.flat().sort((a, b) => a.t - b.t);
    const first = recent.length ? recent[0].t : Infinity;
    return base.filter((r) => r.t < first).concat(recent);
  }

  const add = (a, b) => (b == null ? a : (a || 0) + b);

  /** 面額變更：新股開始買賣日（日序）之前的張數乘以換股倍數，和 K 線的成交量同一套 */
  function applySplits(rows, splits) {
    for (const [t, n] of splits) {
      const k = (v) => (v == null ? null : v * n);
      rows = rows.map((r) => (r.t < t ? { t: r.t, f: k(r.f), i: k(r.i), d: k(r.d), m: k(r.m), s: k(r.s) } : r));
    }
    return rows;
  }

  /** 對到每一根 K 棒：買賣超是流量，區間內加總；餘額是存量，取區間最後一天。
   * keyOf(日序) 決定同一根的範圍（日、週、月）。回傳和 bars 一樣長的陣列，沒有官方資料的是 null。
   * dm、ds 是餘額和前一段（日、週、月）最後餘額的差。 */
  function align(rows, bars, keyOf) {
    const by = new Map();
    let lastM = null, lastS = null, cur = null, key = null;
    const close = () => {
      if (!cur) return;
      cur.dm = cur.m == null || lastM == null ? null : cur.m - lastM;
      cur.ds = cur.s == null || lastS == null ? null : cur.s - lastS;
      if (cur.f != null) cur.sum = cur.f + cur.i + cur.d;
      lastM = cur.m; lastS = cur.s;
    };
    for (const r of rows) {
      const k = keyOf(r.t);
      if (!cur || k !== key) {
        close();
        cur = { f: null, i: null, d: null, sum: null, m: null, s: null, dm: null, ds: null };
        key = k;
        by.set(k, cur);
      }
      cur.f = add(cur.f, r.f); cur.i = add(cur.i, r.i); cur.d = add(cur.d, r.d);
      if (r.m != null) { cur.m = r.m; cur.s = r.s; }
    }
    close();
    return bars.map((b) => by.get(keyOf(b.t)) || null);
  }

  const core = { unpack, levels, days, decode, join, applySplits, align };
  if (typeof module !== "undefined" && module.exports) { module.exports = core; return; }

  const cache = new Map();
  function getJSON(path) {
    let p = cache.get(path);
    if (!p) {
      p = fetch(path).then((r) => {
        if (!r.ok) throw new Error(`${path} ${r.status}`);
        return r.json();
      });
      p.catch(() => cache.delete(path));
      cache.set(path, p);
    }
    return p;
  }

  async function load(code) {
    const idx = await getJSON("data/chips/index.json");
    const shard = code.slice(0, 2);
    const [base, ...years] = await Promise.all([
      idx.noBase.includes(code) ? null : getJSON(`data/chips/d/${code}.json?v=${idx.ver.d}`),
      ...idx.years.filter((y) => idx.ver[`${y}/${shard}`]).map((y) => getJSON(`data/chips/y/${y}/${shard}.json?v=${idx.ver[`${y}/${shard}`]}`)),
    ]);
    return { rows: join(decode(base), years.map((d) => decode(d.s[code]))), info: idx };
  }

  window.Chips = { ...core, load };
})();
