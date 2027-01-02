// 美股 ETF 排行的計算：node scripts/test_us_etf.cjs
const assert = require("assert");
const C = require("../docs/assets/us-etf-core.js");
const cats = [{ g: "生技醫療", c: "生技綜合" }, { g: "槓桿與反向", c: "單一個股做多" }, { g: "科技", c: "量子" }];
const etfs = [
  { t: "AAA", c: [0, 2], f: "2020-01-02" }, { t: "BBB", c: [0], f: "2020-01-02" }, { t: "LEV", c: [1, 0], l: 2, f: "2020-01-02" },
  { t: "NEW", c: [2], f: "2026-02-20" }, { t: "GAP", c: [2], f: "2020-01-02" }, { t: "ETN", c: [2] },
];
const months = {
  "2026-01": { d: ["2026-01-29", "2026-01-30"], p: { AAA: [99, 100], BBB: [50, null], LEV: [10, 10], GAP: [20, 20] } },
  "2026-02": { d: ["2026-02-26", "2026-02-27"], p: { AAA: [55, 60], BBB: [40, 45], LEV: [11, 15], GAP: [9, 10], NEW: [5, 6] } },
};
const splits = { s: { AAA: [["2026-02-10", 0.5]] }, g: { GAP: [["2026-02-02", "2026-02-03"]] } };

assert.equal(C.addMonths("2026-03-31", -1), "2026-02-28");
assert.equal(C.addMonths("2026-01-15", -1), "2025-12-15");
assert.deepEqual(C.monthsBetween("2025-11-05", "2026-01-01"), ["2025-11", "2025-12", "2026-01"]);

let r = C.byPrice({ etfs, months, splits, start: "2026-01-30", end: "2026-02-27" });
const get = (t) => r.rows.find((x) => x.t === t);
assert.equal(get("AAA").r.toFixed(4), "20.0000");          // 1 拆 2：100 → 60 其實是 +20%
assert.equal(get("BBB").d0, "2026-01-29");                 // 當天沒有價格，用前一天
assert.equal(get("BBB").r.toFixed(4), "-10.0000");
assert.equal(get("GAP"), undefined);
assert.deepEqual([r.young, r.broken, r.noPrice], [1, 1, 1]);

r = C.byPrice({ etfs, months, splits, start: "2026-02-26", end: "2026-02-27" });   // 一天：一定要當天有價格
assert.equal(get("BBB").r.toFixed(2), "12.50");
assert.equal(get("NEW").r.toFixed(2), "20.00");
r = C.byPrice({ etfs, months, splits, start: "2026-01-29", end: "2026-01-30" });
assert.equal(get("BBB"), undefined);

r = C.byPrice({ etfs, months, splits, start: "2026-01-30", end: "2026-02-27" });
const g = C.byCategory(r.rows, cats);
assert.equal(g.find((x) => x.i === 0).n, 2);                // 槓桿不影響生技的中位數
assert.equal(g.find((x) => x.i === 0).med.toFixed(4), "5.0000");
assert.equal(g.find((x) => x.i === 1).n, 1);

const years = { 2025: { AAA: [null, null, null, null, null, null, null, null, null, null, 10, 10], BBB: Array(12).fill(1) }, 2026: { AAA: [-50], BBB: [null] } };
r = C.byMonths({ etfs: etfs.slice(0, 2), years, from: "2025-11", to: "2026-01" });
assert.equal(get("AAA").r.toFixed(3), "-39.500");
assert.equal(get("BBB"), undefined);
// 每日價格接上公開資料：同一天用官方收盤價，其他天補上
{
  const sec = { d: ["2026-12-10", "2026-12-11"], p: { AAA: [10, 11], BBB: [null, 20] } };
  const iex = C.toMonths({ d: ["2026-11-30", "2026-12-11", "2026-12-14", "2026-12-31"], p: { AAA: [9, 11.5, 12, 4.1], BBB: [null, null, null, 21], CCC: [5, 5, 5, 5] } });
  assert.deepEqual(Object.keys(iex), ["2026-11", "2026-12"]);
  const m = C.mergeMonth(sec, iex["2026-12"]);
  assert.deepEqual(m.d, ["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-31"]);
  assert.deepEqual(m.p, { AAA: [10, 11, 12, 4.1], BBB: [null, 20, null, 21], CCC: [null, 5, 5, 5] });
  assert.equal(C.mergeMonth(null, sec), sec);
  const etfs = [{ t: "AAA", f: "2020-01-01" }, { t: "BBB", f: "2020-01-01" }], months = { "2026-11": iex["2026-11"], "2026-12": m };
  const base = { s: { AAA: [["2020-01-01", 2]] }, g: {} };
  const withSplit = C.mergeSplits(base, { AAA: [["2026-12-01", 9], ["2026-12-20", 1 / 3]] }, "2026-12-11");
  assert.deepEqual(withSplit.s.AAA, [["2020-01-01", 2], ["2026-12-20", 1 / 3]], "公開資料那段的分割照原本的");
  const go = (splits) => C.byPrice({ etfs, months, splits: C.jumpGaps({ etfs, months, splits, after: "2026-12-11", to: "2026-12-31" }), start: "2026-12-11", end: "2026-12-31" });
  const ok = go(withSplit);
  assert.ok(Math.abs(ok.rows[0].r - (4.1 * 3 / 11 - 1) * 100) < 1e-9);
  const missing = go(base); // 有分割卻沒紀錄：不能當成大跌
  assert.deepEqual([missing.broken, missing.rows.map((x) => x.t)], [1, ["BBB"]]);
  assert.deepEqual(base, { s: { AAA: [["2020-01-01", 2]] }, g: {} }, "不改到原本的資料");
}
console.log("us-etf-core OK");
