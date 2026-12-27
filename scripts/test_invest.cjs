/* 持股試算的核對（docs/assets/invest-core.js）：node scripts/test_invest.cjs
 * 每個數字都能用計算機照著算一次。 */
const assert = require("node:assert/strict");
const C = require("../docs/assets/invest-core.js");
const cost = C.DEFAULT_COST;
let n = 0;
const test = (name, f) => { f(); n++; console.log("ok", name); };
const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) < e, `${a} ≠ ${b}`);

test("手續費：0.1425%、不到 1 元捨去、最低 20 元", () => {
  assert.equal(C.feeOf(100000, cost), 142);
  assert.equal(C.feeOf(5000, cost), 20);
  assert.equal(C.feeOf(5000, { ...cost, minFee: 1 }), 7);
  assert.equal(C.feeOf(5000, { ...cost, feeRate: 0 }), 0);
  assert.equal(C.taxOf(100000, cost), 300);
});

test("預算換股數：含手續費不超過預算，零股與整張", () => {
  assert.equal(C.sharesFor(100000, 24.25, 1, cost), 4117);          // 4117 × 24.25 = 99,837.25 ＋ 142
  assert.ok(4118 * 24.25 + C.feeOf(4118 * 24.25, cost) > 100000);
  assert.equal(C.sharesFor(100000, 24.25, 1000, cost), 4000);
  assert.equal(C.sharesFor(100000, 2120, 1000, cost), 0);           // 買不起 1 張
  assert.equal(C.sharesFor(100000, 2120, 1, cost), 47);
  assert.equal(C.sharesFor(0, 10, 1, cost), 0);
});

test("除息、除權、減資、換股依序套用", () => {
  let h = C.hold(1000, [{ d: "2020-07-01", cash: 2.5 }], "2020-06-30", "2020-12-31");
  assert.deepEqual([h.shares, h.cash, h.other], [1000, 2500, 0]);
  h = C.hold(1000, [{ d: "2020-07-01", cash: 1.5, stk: 0.1 }], "2020-01-01", "2020-12-31");
  assert.deepEqual([h.shares, h.cash], [1100, 1500]);               // 現金用除權前股數算
  h = C.hold(1000, [{ d: "2020-07-01", ratio: 0.6 }], "2020-01-01", "2020-12-31");
  assert.deepEqual([h.shares, h.other], [600, 0]);
  h = C.hold(1000, [{ d: "2020-07-01", ratio: 0.9, refund: 1 }], "2020-01-01", "2020-12-31");
  assert.deepEqual([h.shares, h.other, h.cash], [900, 1000, 0]);    // 退還股款不算股息
  h = C.hold(262, [{ d: "2024-03-29", split: 2 }, { d: "2025-07-21", split: 10 }], "2024-01-02", "2026-12-24");
  assert.equal(h.shares, 5240);
  h = C.hold(105, [{ d: "2020-07-01", stk: 0.05 }], "2020-01-01", "2020-12-31");
  assert.equal(h.shares, 110); near(h.other, 2.5);                  // 110.25 股，0.25 股 × 面額 10 元
});

test("買進當天的除權息不算，賣出當天的算", () => {
  const e = [{ d: "2020-07-01", cash: 1 }];
  assert.equal(C.hold(1000, e, "2020-07-01", "2020-12-31").cash, 0);
  assert.equal(C.hold(1000, e, "2020-06-30", "2020-07-01").cash, 1000);
  assert.equal(C.hold(1000, e, "2020-01-01", "2020-06-30").cash, 0);
});

const rows = [["2020-01-02", 100], ["2020-01-03", 101], ["2020-06-30", 110], ["2020-07-01", 105], ["2020-12-30", 120]].map(([d, c]) => ({ d, c, m: "l" }));
const opt = { start: "2020-01-01", end: "2020-12-31", budget: 100000, unit: 1, cost };

test("回測：休市日往後買、往前賣，價差與股息分開", () => {
  const r = C.backtest(rows, [{ d: "2020-07-01", cash: 5 }], opt);
  assert.ok(r.ok);
  assert.deepEqual([r.buyDate, r.sellDate, r.shares0], ["2020-01-02", "2020-12-30", 998]); // 998 × 100 ＋ 142 ≤ 100,000
  assert.equal(r.price, 998 * 20);
  assert.equal(r.cash, 998 * 5);
  assert.equal(r.fees, 142 + Math.floor(998 * 120 * 0.001425) + Math.floor(998 * 120 * 0.003));
  near(r.total, r.price + r.cash - r.fees);
  near(r.ret, r.total / (99800 + 142) * 100);
});

test("回測：買不到的情況各有原因", () => {
  assert.equal(C.backtest([], [], opt).why, "none");
  assert.equal(C.backtest(rows, [], { ...opt, start: "2019-06-01" }).why, "early");
  assert.equal(C.backtest(rows, [], { ...opt, start: "2019-06-01", late: true }).buyDate, "2020-01-02");
  assert.equal(C.backtest(rows, [], { ...opt, start: "2020-02-01" }).why, "halt");
  assert.equal(C.backtest(rows, [], { ...opt, start: "2021-01-01", end: "2021-06-01" }).why, "ended");
  assert.equal(C.backtest(rows, [], { ...opt, start: "2020-12-30" }).why, "short");
  assert.equal(C.backtest(rows, [], { ...opt, unit: 1000, budget: 50000 }).why, "budget");
});

test("走勢最後一點＝市值＋股息", () => {
  const ev = [{ d: "2020-07-01", cash: 5, stk: 0.1 }];
  const r = C.backtest(rows, ev, opt);
  const v = C.valueLine(rows, ev, r, ["2019-12-31", ...rows.map((x) => x.d)]);
  assert.equal(v[0], null);
  assert.equal(v[1], r.paid);
  near(v[v.length - 1], r.gross + r.cash + r.other);
});

test("合併事件：同一天的股利與換股合成一筆、依日期排序", () => {
  const e = C.mergeEvents([["2020-08-01", 1], ["2020-07-01", 0, 0.1]], [["2020-07-01", 10]]);
  assert.deepEqual(e, [{ d: "2020-07-01", stk: 0.1, split: 10 }, { d: "2020-08-01", cash: 1 }]);
});

test("模擬投資：持有中的損益與分批賣出，加起來和一次賣完相同（手續費尾差除外）", () => {
  const lot = { id: "a", code: "1", name: "甲", buyDate: "2026-06-01", buyPrice: 50, buyShares: 2000, shares: 2000, from: "2026-06-01", cost: 100000, fee: 142, cash: 0, other: 0 };
  const ev = [{ d: "2026-07-01", cash: 2 }, { d: "2026-08-03", stk: 0.1 }];
  const now = C.lotNow(lot, ev, 60, "2026-08-10");
  assert.deepEqual([now.shares, now.cash, now.gain, now.total], [2200, 4000, 32000, 35858]);
  const a = C.sell(lot, ev, 1100, 60, "2026-08-10", cost);
  assert.deepEqual([a.sold.shares, a.sold.cash, a.sold.cost], [1100, 2000, 50000]);
  assert.equal(a.rest.shares, 1100);
  // 剩下的部分不會重複領同一次股息
  assert.equal(C.lotNow(a.rest, ev, 60, "2026-08-10").cash, 2000);
  const b = C.sell(a.rest, ev, 9999, 60, "2026-08-10", cost), all = C.sell(lot, ev, 2200, 60, "2026-08-10", cost);
  assert.equal(b.rest, null);
  near(a.sold.total + b.sold.total, all.sold.total, 3);
  assert.equal(C.sell(lot, ev, 0, 60, "2026-08-10", cost), null);
});

console.log(`${n} 項都過`);
