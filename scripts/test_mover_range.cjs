// 自訂日期區間：同樣的起訖日，算出來要和 build_movers.py 產生的固定區間完全相同。
// 執行：node --test scripts/test_mover_range.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const M = require('../docs/assets/mover-range.js');
const data = (f) => require(path.join(__dirname, '../docs/data', f));

const rows = data('latest.json'), tags = data('tags_merged.json'), movers = data('movers.json');
const index = data('closes/index.json');
const tagsOf = (c) => tags[c] || [];
const run = (start, end) => M.compute({
  index, rows, tagsOf, start, end,
  months: Object.fromEntries(M.monthsFor(index.dates, start, end).map((m) => [m, data(`closes/${m}.json`)])),
});

for (const [key, p] of Object.entries(movers.periods)) {
  test(`與固定區間 ${key}（${p.from} → ${movers.asOf}）逐欄相同`, () => {
    const got = run(index.dates.indexOf(p.from), index.dates.indexOf(movers.asOf));
    for (const f of ['days', 'from', 'counts', 'markets', 'losers', 'groupsByMarket']) {
      // movers.json 的空值是 null，前端資料缺欄位時是 undefined；轉成 JSON 再比
      const norm = (v) => JSON.parse(JSON.stringify(v, (_, x) => (x === null ? undefined : x)));
      assert.deepEqual(norm(got[f]), norm(p[f]), f);
    }
    assert.equal(got.to, movers.asOf);
  });
}

test('非交易日往前找最近的交易日，早於資料起點回傳 -1', () => {
  const dates = ['2026-12-18', '2026-12-21', '2026-12-22'];
  assert.equal(M.indexOnOrBefore(dates, '2026-12-20'), 0);
  assert.equal(M.indexOnOrBefore(dates, '2026-12-22'), 2);
  assert.equal(M.indexOnOrBefore(dates, '2027-01-01'), 2);
  assert.equal(M.indexOnOrBefore(dates, '2026-12-17'), -1);
});

const small = (p, rowsIn, start, end, gaps = {}) => M.compute({
  index: { dates: ['2026-11-26', '2026-11-27', '2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03'], gaps, newAreaTags: [] },
  months: {
    '2026-11': { dates: ['2026-11-26', '2026-11-27', '2026-11-30'], p: Object.fromEntries(Object.entries(p).map(([c, a]) => [c, a.slice(0, 3)])) },
    '2026-12': { dates: ['2026-12-01', '2026-12-02', '2026-12-03'], p: Object.fromEntries(Object.entries(p).map(([c, a]) => [c, a.slice(3)])) },
  },
  rows: rowsIn, tagsOf: () => [], start, end,
});

test('停牌跨月往前找最多 3 個交易日；期間中才掛牌的不列入', () => {
  const r = small({
    1111: [100, null, null, null, 110, 120],   // 12/1 沒成交，用 11/26（剛好 3 個交易日前）
    2222: [null, null, null, null, 50, 60],    // 12/2 才掛牌
  }, [{ c: '1111', n: 'A', m: 'listed' }, { c: '2222', n: 'B', m: 'listed' }], 3, 5);
  assert.deepEqual(r.markets.listed.map((x) => [x.c, x.r]), [['1111', 20]]);
  const tooOld = small({ 1111: [100, null, null, null, null, 120] }, [{ c: '1111', n: 'A', m: 'listed' }], 4, 5);
  assert.equal(tooOld.counts.listed, 0);
});

test('上市櫃期間內有價格斷層不列入並計數；興櫃沒有漲跌幅限制，照算', () => {
  const p = { 1111: [100, 100, 50, 50, 50, 55], 3333: [100, 100, 50, 50, 50, 55] };
  const rowsIn = [{ c: '1111', n: 'A', m: 'otc' }, { c: '3333', n: 'C', m: 'esb' }];
  const gaps = { 1111: [[1, 2]], 3333: [[1, 2]] };
  const across = small(p, rowsIn, 0, 5, gaps);
  assert.equal(across.counts.otc, 0);
  assert.equal(across.skipped.otc, 1);
  assert.deepEqual(across.losers.esb.map((x) => x.r), [-45]);
  assert.deepEqual(small(p, rowsIn, 2, 5, gaps).markets.otc.map((x) => x.r), [10]);
});

test('四捨五入與分位數和 Python 一致', () => {
  assert.deepEqual([12.125, 12.375, -12.125, -0.375, 2.675, -0.001].map(M.rnd), [12.12, 12.38, -12.12, -0.38, 2.67, 0]);
  assert.deepEqual([1, 2, 3].map((q) => M.quantile([1, 2, 4, 8], q)), [1.75, 3, 5]);
});
