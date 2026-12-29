/* chips.js 的解碼、面額換算與週月合成；與 Python 端用同一份編碼結果對照。 */
const assert = require("node:assert");
const { execFileSync } = require("node:child_process");
const C = require("../docs/assets/chips.js");
const K = require("../docs/assets/kline.js");

// Python 編碼 → JS 解碼，逐欄相同（含跨週、長假、空值、融資融券中斷）
const rows = {
  "2025-12-26": [-655, 690, 0, 27238, 16],
  "2025-12-29": [0, 0, 0, 27000, 0],
  "2025-12-31": [12, 0, -3, null, null],
  "2026-01-02": [null, null, null, 27100, 5],
  "2026-01-12": [1, 2, 3, 27100, 5],
};
const doc = JSON.parse(execFileSync("python3", ["-c", "import sys,json,chips;print(json.dumps(chips.encode(json.loads(sys.argv[1]))))", JSON.stringify(rows)], { cwd: __dirname }).toString());
const got = C.decode(doc);
assert.deepStrictEqual(Object.fromEntries(got.map((r) => [K.toISO(r.t), [r.f, r.i, r.d, r.m, r.s]])), rows);
assert.deepStrictEqual(C.decode(undefined), []);
assert.deepStrictEqual(C.join(got, [[{ ...got[4], f: 9 }]]).map((r) => r.f), [-655, 0, 12, null, 9]);

// 面額變更：之前的張數乘上倍數，空值維持空值
const split = C.applySplits(got, [[K.toDay("2026-01-02"), 10]]);
assert.deepStrictEqual([split[0].f, split[0].m, split[2].m, split[3].m], [-6550, 272380, null, 27100]);

const bar = (iso) => ({ t: K.toDay(iso) });
// 日：餘額增減和前一個交易日比；中斷後第一天沒有增減
const day = C.align(got, ["2025-12-26", "2025-12-29", "2025-12-30", "2025-12-31", "2026-01-02"].map(bar), (t) => t);
assert.deepStrictEqual(day.map((r) => r && [r.sum, r.dm]), [[35, null], [0, -238], null, [9, null], [null, null]]);
// 週：買賣超加總，餘額取最後一天；整週都沒有官方資料才是空的
const week = C.align(got, ["2025-12-26", "2026-01-02", "2026-01-12"].map(bar), K.weekOf);
assert.deepStrictEqual(week.map((r) => [r.f, r.i, r.d, r.sum, r.m, r.s, r.dm]), [[-655, 690, 0, 35, 27238, 16, null], [12, 0, -3, 9, 27100, 5, -138], [1, 2, 3, 6, 27100, 5, 0]]);
// 月
const month = C.align(got, ["2025-12-31", "2026-01-12"].map(bar), K.monthOf);
assert.deepStrictEqual(month.map((r) => [r.sum, r.m, r.dm]), [[44, 27000, null], [6, 27100, 100]]);

assert.strictEqual(K.signed(-1234.4), "−1,234 張");
assert.strictEqual(K.signed(0), "0 張");
assert.deepStrictEqual([500, -2500, 12000, -150000, 2500000].map(K.axisLots), ["500", "−2,500", "1.2萬", "−15萬", "250萬"]);
console.log("法人與融資融券資料：全部通過");
