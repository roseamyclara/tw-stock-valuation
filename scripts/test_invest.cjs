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

test("價格斷點：查不到的減資不列入排名，除權息、有紀錄的減資和一般漲跌不誤報", () => {
  const redFrom = { l: "2011-01-01", o: "2013-01-01" };
  const mk = (m, tail, pre = "2010-12") => [...Array(10)].map((_, i) => ({ d: `${pre}-${10 + i}`, c: tail[0][1], m })).concat(tail.map(([d, c, k]) => ({ d, c, m: k || m })));
  const run = (rows, ev = []) => C.breaks(rows, ev, "2010-12-10", "2999-12-31", redFrom).map((b) => [b.d, b.kind, b.bad]);
  // 松崗：上櫃 2013 年以前的減資查不到，停牌 13 天後 2.35 → 40.2
  assert.deepEqual(run(mk("o", [["2011-02-09", 2.35], ["2011-02-22", 40.2]])), [["2011-02-22", "red", true]]);
  // 同樣的事有減資紀錄就不標
  assert.deepEqual(run(mk("o", [["2011-02-09", 2.35], ["2011-02-22", 40.2]]), [{ d: "2011-02-22", ratio: 2.35 / 39 }]), []);
  // 台灣高鐵：興櫃 2015-12-25 減資後 3.95 → 10.47
  assert.deepEqual(run(mk("e", [["2015-12-10", 3.95], ["2015-12-25", 10.47]]).slice(-2)), [["2015-12-25", "red", true]]);
  // 除息、除權當天的參考價落差不算；減資資料齊全的年份，冷門股停幾天漲兩成也不算
  assert.deepEqual(run(mk("l", [["2018-07-25", 45], ["2018-07-26", 39.5]], "2018-07"), [{ d: "2018-07-26", cash: 1.5, stk: 0.1 }]), []);
  assert.deepEqual(run(mk("l", [["2015-12-20", 10], ["2015-12-31", 12]], "2015-12")), []);
  // 停止交易好幾年再回來
  assert.deepEqual(run([{ d: "2018-07-10", c: 4.43, m: "e" }, { d: "2026-06-15", c: 300.47, m: "e" }]), [["2026-06-15", "gone", true]]);
  // 興櫃沒有漲跌幅限制，單日翻倍只標待確認；掛牌首日大漲不標
  assert.deepEqual(run([{ d: "2026-04-15", c: 11.39, m: "e" }, { d: "2026-04-16", c: 24.15, m: "e" }]), [["2026-04-16", "jump", false]]);
  assert.deepEqual(run([{ d: "2026-04-15", c: 50, m: "e" }, { d: "2026-04-16", c: 100, m: "o" }]), []);
});

test("某一天的發行股數：變動前後、沒有資料、下市後都分得清楚", () => {
  const day = (iso) => Math.round(Date.parse(iso + "T00:00:00Z") / 864e5);
  // 2010-01-08 起 100,000 千股；2012-07-10 起 110,000；2015-03-02 起不在市場；2018-05-04 重新掛牌 200,000
  const at = [["2010-01-08", 100000], ["2012-07-10", 110000], ["2015-03-02", 0], ["2018-05-04", 200000]];
  const enc = []; let d = 0, k = 0;
  for (const [iso, n] of at) { enc.push(day(iso) - d, n - k); d = day(iso); k = n; }
  const f = (x) => C.sharesOn(enc, x, "2026-12-24");
  assert.equal(f("2012-07-09"), 100000000);
  assert.equal(f("2012-07-10"), 110000000);
  assert.equal(f("2016-01-04"), null);
  assert.equal(f("2026-12-24"), 200000000);
  assert.equal(f("2010-01-04"), 100000000);      // 剛掛牌、還沒輪到查詢日
  assert.equal(f("2009-06-01"), null);            // 不拿後來的股數代替
  assert.equal(C.sharesOn(enc, "2027-03-01", "2026-12-24"), null);
  assert.equal(C.sharesOn(undefined, "2020-01-01", "2026-12-24"), null);
});

test("市值範圍：剛好等於也算，0 是不限", () => {
  assert.ok(C.capFits(50e8, 50, 0) && C.capFits(50e8, 0, 50) && C.capFits(1, 0, 0));
  assert.ok(!C.capFits(49.99e8, 50, 0) && !C.capFits(50.01e8, 0, 50) && C.capFits(75e8, 50, 100));
});

test("市場選擇：順序固定、不認得的字不收", () => {
  assert.equal(C.marketSet("eol"), "loe");
  assert.equal(C.marketSet("ex"), "e");
  assert.equal(C.marketSet(""), "");
  assert.equal(C.marketText("el"), "上市、興櫃");
});

test("大盤：同樣的錢、同樣的買賣日改買指數", () => {
  const ix = C.indexSeries({ d: [18262, 1, 1, 3], p: [10000, 1000, -500, 1500], t: [20000, 2200, -1000, 3200] });
  assert.deepEqual(ix.d, ["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-06"]);
  assert.deepEqual(ix.p, [10000, 11000, 10500, 12000]);
  const one = [{ buyDate: "2020-01-01", sellDate: "2020-01-06", cost: 100 }];
  assert.deepEqual(C.indexLine(ix.d, ix.p, one, ix.d).map((x) => +x.toFixed(6)), [100, 110, 105, 120]);
  // 兩檔買賣日不同：還沒買進前算現金，賣出後不再變動；沒開市的日子用前一天的指數
  const two = [...one, { buyDate: "2020-01-02", sellDate: "2020-01-03", cost: 110 }];
  assert.deepEqual(C.indexLine(ix.d, ix.p, two, [...ix.d.slice(0, 3), "2020-01-05", ix.d[3]]).map((x) => +x.toFixed(6)), [210, 220, 210, 210, 225]);
  assert.equal(C.indexLine(ix.d, ix.p, [{ buyDate: "2019-12-31", sellDate: "2020-01-06", cost: 1 }], ix.d), null); // 指數沒涵蓋到
  assert.equal(C.indexLine(ix.d, ix.p, [{ buyDate: "2020-01-01", sellDate: "2020-01-20", cost: 1 }], ix.d), null);
});

test("買進條件：只用買進日已經公布的那一期", () => {
  // 2026-11-14 是星期六，順延到 11-16，隔天才算公布；10 日是開市日就 11 日起
  const cal = ["2026-11-09", "2026-11-10", "2026-11-11", "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-12-10", "2026-12-24"];
  const on = (d, m = "l", fi = false) => { const p = C.periodsOn(d, m, fi, cal); return `${p.rev} ${p.fin}`; };
  assert.equal(on("2026-11-10"), "2026-09 2026Q2");
  assert.equal(on("2026-11-11"), "2026-10 2026Q2");
  assert.equal(on("2026-11-16"), "2026-10 2026Q2");
  assert.equal(on("2026-11-17", "o"), "2026-10 2026Q3");
  assert.equal(on("2026-11-17", "l", true), "2026-10 2026Q2"); // 金融保險業第三季到 11/29
  assert.equal(on("2026-12-24", "e"), "2026-11 2026Q2");        // 興櫃沒有第三季
  // 沒有開市日清單時只避開週末；跨年
  const bare = (d, m) => { const p = C.periodsOn(d, m, false, []); return `${p.rev} ${p.fin}`; };
  assert.equal(bare("2024-01-05", "l"), "2023-11 2023Q3");
  assert.equal(bare("2024-04-01", "l"), "2024-02 2023Q3");      // 3/31 是星期日
  assert.equal(bare("2024-04-02", "l"), "2024-02 2023Q4");
  assert.equal(bare("2024-04-30", "e"), "2024-03 2023Q2");
  assert.equal(bare("2024-05-01", "e"), "2024-03 2023Q4");
});

test("買進條件：六個數字與算不出來的原因", () => {
  const v = C.condValues(20e9, [900, 12.5, -3.1, 10e6], [1e6, 2e6, 25, 0, 40.2]);
  assert.deepEqual([v.ps.v, v.pe.v, v.ry.v, v.cy.v, v.ny.v, v.dy.v], [2, 10, 12.5, -3.1, 25, 40.2]);
  const bad = C.condValues(null, [900, null, 1, null], [-5, -100, null, 4, null]);
  assert.ok(bad.ps.none && bad.pe.why.includes("虧損") && bad.ry.why && bad.ny.why.includes("轉虧") && bad.dy.none);
  assert.ok(C.condValues(null, [1, 1, 1, 9], [5, 9, 1, 0, 1]).pe.none);
  const none = C.condValues(1, undefined, undefined);
  assert.ok(C.CONDS.every((c) => none[c.k].none));
  assert.ok(C.inRange(0, "0", "") && !C.inRange(-0.1, "0", "") && C.inRange(-20, "", "-10") && C.inRange(5, "", ""));
});

console.log(`${n} 項都過`);
