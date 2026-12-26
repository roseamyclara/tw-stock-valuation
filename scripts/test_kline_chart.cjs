/* kline.js 的資料解碼、週月合成與刻度計算；與 Python 端用同一份編碼結果對照。 */
const assert = require("node:assert");
const { execFileSync } = require("node:child_process");
const path = require("node:path");
const K = require("../docs/assets/kline.js");

// Python 編碼 → JS 解碼，逐欄相同（含興櫃開盤高於最高、轉板）
const rows = [
  ["2013-01-02", "e", [4234, 4230, 4200, 4277, 10]],
  ["2013-01-03", "e", [4277, 4300, 4100, 4100, 0]],
  ["2014-06-03", "o", [5000, 5350, 4990, 5350, 12000]],
  ["2014-06-04", "o", [5350, 5350, 5000, 5010, 900]],
];
const doc = JSON.parse(execFileSync("python3", ["-c",
  "import sys,json,kline;print(json.dumps(kline.encode_base('1260',[tuple(r) for r in json.loads(sys.argv[1])])))",
  JSON.stringify(rows)], { cwd: path.join(__dirname) }).toString());
const base = K.decodeBase(doc);
assert.deepStrictEqual(base.map((r) => [K.toISO(r.t), r.m, [r.o, r.h, r.l, r.c, r.v]]), rows);
assert.deepStrictEqual(K.marketChanges(base), [[2, "o"]]);

// 分年檔接在舊檔後面，重疊的日期以分年檔為準
const year = K.decodeYear({ dates: ["2014-06-04", "2014-06-05"], s: { 1260: [[0, "o", 1, 2, 1, 2, 3], [1, "l", 5, 6, 5, 6, 7]] } }, "1260");
const joined = K.joinRows(base, [year]);
assert.deepStrictEqual(joined.map((r) => K.toISO(r.t)), ["2013-01-02", "2013-01-03", "2014-06-03", "2014-06-04", "2014-06-05"]);
assert.strictEqual(joined[3].c, 2);
assert.deepStrictEqual(K.decodeYear({ dates: [], s: {} }, "1260"), []);
assert.deepStrictEqual(K.joinRows([], [[]]), []);

// 面額變更：新股開始買賣日之前換算，當天起不動
assert.deepStrictEqual(K.applySplits(base.slice(2), [["2014-06-04", 10]]).map((r) => [r.o, r.h, r.l, r.c, r.v]),
  [[500, 535, 499, 535, 120000], [5350, 5350, 5000, 5010, 900]]);
assert.strictEqual(K.applySplits(base, undefined), base);

// 週線：跨年的一週合成一根；月線：以月份分
const d = (iso, o, h, l, c, v) => ({ t: K.toDay(iso), o, h, l, c, v, m: "l" });
const daily = [d("2025-12-29", 10, 12, 9, 11, 1), d("2025-12-31", 11, 15, 11, 14, 2), d("2026-01-02", 14, 14, 8, 9, 3), d("2026-01-05", 9, 10, 9, 10, 4)];
const week = K.groupRows(daily, "w");
assert.strictEqual(week.length, 2);
assert.deepStrictEqual([week[0].o, week[0].h, week[0].l, week[0].c, week[0].v, K.toISO(week[0].t0), K.toISO(week[0].t)], [10, 15, 8, 9, 6, "2025-12-29", "2026-01-02"]);
const month = K.groupRows(daily, "m");
assert.deepStrictEqual(month.map((r) => [r.o, r.h, r.l, r.c, r.v]), [[10, 15, 9, 14, 3], [14, 14, 8, 10, 7]]);
assert.strictEqual(daily[0].h, 12, "合成不可改到日線");

// 未走完的週、月
const last = (iso) => ({ t: K.toDay(iso) });
assert.strictEqual(K.unfinished(last("2026-12-24"), "w", K.toDay("2026-12-25")), true);
assert.strictEqual(K.unfinished(last("2026-12-24"), "w", K.toDay("2026-12-26")), false, "週六起本週已結束");
assert.strictEqual(K.unfinished(last("2026-12-18"), "w", K.toDay("2026-12-21")), false);
assert.strictEqual(K.unfinished(last("2026-12-25"), "w", K.toDay("2026-12-25")), false);
assert.strictEqual(K.unfinished(last("2026-12-24"), "m", K.toDay("2026-12-26")), true);
assert.strictEqual(K.unfinished(last("2026-12-31"), "m", K.toDay("2026-12-31")), false);
assert.strictEqual(K.unfinished(last("2026-12-31"), "m", K.toDay("2027-01-02")), false);
assert.strictEqual(K.unfinished(last("2026-12-24"), "d", K.toDay("2026-12-24")), false);

// 刻度：不重疊、有遞增、範圍內
for (const [lo, hi] of [[1000, 2300], [52, 60], [99990, 151000], [4277, 4278]]) {
  const t = K.niceTicks(lo, hi, 5);
  assert.ok(t.length >= 2 && t.length <= 7, `${lo}-${hi}: ${t}`);
  assert.ok(t.every((v) => v >= lo - 1e-6 && v <= hi + 1e-6));
}
const many = [];
for (let t = K.toDay("2004-02-11"); t < K.toDay("2026-12-25"); t++) if ((t + 3) % 7 < 5) many.push({ t, t0: t });
for (const [n, w] of [[60, 320], [250, 320], [1200, 780], [many.length, 320], [many.length, 780], [many.length, 225]]) {
  const step = w / n, ticks = K.timeTicks(many, many.length - n, many.length, step);
  assert.ok(ticks.length >= 2, `${n} 根應有時間刻度`);
  ticks.slice(1).forEach((x, i) => assert.ok((x[0] - ticks[i][0]) * step >= 40));
}
const weekly = K.groupRows(many.map((r) => ({ ...r, o: 1, h: 1, l: 1, c: 1, v: 1, m: "l" })), "w");
assert.ok(K.timeTicks(weekly, 0, weekly.length, 225 / weekly.length).length >= 2, "窄螢幕看全部週線也要有年份");
assert.strictEqual(K.lots(0), "不到 1 張");
assert.strictEqual(K.lots(39511), "39,511 張");
assert.strictEqual(K.lots(123456), "12.3 萬張");
console.log("K 線圖資料與刻度：全部通過");
