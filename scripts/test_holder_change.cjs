// 排行個股的內部人與大股東增減：日期對應、缺資料、與個股頁同一份資料的核對。
// 執行：node --test scripts/test_holder_change.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const H = require('../docs/assets/holder-change.js');
const data = (f) => require(path.join(__dirname, '../docs/data', f));

const m = (month, v, meta = {}) => [month, 1000, v, [], meta];
const series = [m('2026-08', null), m('2026-09', 5), m('2026-10', -2.5, { rsu: 3 }), m('2026-11', 1, { verified: false })];

test('期間月份：從基準日的下一個平日算起', () => {
  assert.deepEqual(H.monthSpan('2026-10-30', '2026-11-05'), ['2026-11', '2026-11']); // 10/30 是週五
  assert.deepEqual(H.monthSpan('2026-10-29', '2026-11-05'), ['2026-10', '2026-11']);
  assert.deepEqual(H.monthSpan('2026-12-23', '2026-12-24'), ['2026-12', '2026-12']);
});

test('內部人：加總期間內已公布的月份，未公布的月份不算', () => {
  const r = H.insider(series, '2026-10-15', '2026-12-24', '2026-11');
  assert.deepEqual([r.v, r.rsu, r.from, r.to, r.outside, r.unverified], [-1.5, 3, '2026-10', '2026-11', false, true]);
});

test('內部人：期間都還沒公布時列最新一個月並標記', () => {
  const r = H.insider(series, '2026-12-23', '2026-12-24', '2026-11');
  assert.deepEqual([r.v, r.from, r.to, r.outside], [1, '2026-11', '2026-11', true]);
});

test('內部人：資料起點前不算、整段沒資料或中間缺月回傳 null', () => {
  assert.equal(H.insider(series, '2026-03-02', '2026-10-20', '2026-11').from, '2026-09');
  assert.equal(H.insider(series, '2026-03-02', '2026-06-20', '2026-11'), null);
  assert.equal(H.insider([m('2026-09', 5), m('2026-11', 1)], '2026-09-10', '2026-11-20', '2026-11'), null);
  assert.equal(H.insider([m('2026-08', 5)], '2026-10-10', '2026-11-20', '2026-11'), null); // 這家已停止申報
  assert.equal(H.insider(undefined, '2026-10-10', '2026-11-20', '2026-11'), null);
  assert.equal(H.insider(series, '2026-10-10', '2026-11-20', undefined), null);
});

const weeks = [['2026-11-20', 50], ['2026-11-27', 51.2], ['2026-12-04', null], ['2026-12-11', 50.7]];

test('大股東：起訖日當天或之前最近一週相減，單位百分點', () => {
  const r = H.big(weeks, '2026-11-24', '2026-12-14');
  assert.deepEqual([r.v, r.from, r.to, r.late, r.outside], [0.7, '2026-11-20', '2026-12-11', false, false]);
});

test('大股東：期間沒有新一週時列最近一週；早於起點時從第一筆算起', () => {
  const same = H.big(weeks, '2026-12-14', '2026-12-15');
  assert.deepEqual([same.v, same.from, same.to, same.outside], [-0.5, '2026-11-27', '2026-12-11', true]);
  const late = H.big(weeks, '2026-10-01', '2026-12-11');
  assert.deepEqual([late.from, late.late], ['2026-11-20', true]);
});

test('大股東：資料不足或太舊回傳 null，不當成 0', () => {
  assert.equal(H.big([], '2026-11-24', '2026-12-14'), null);
  assert.equal(H.big(weeks, '2026-10-01', '2026-11-22'), null);        // 期間內只有一筆
  assert.equal(H.big(weeks, '2026-10-01', '2026-10-20'), null);        // 早於起點
  assert.equal(H.big(weeks, '2026-12-01', '2027-01-20'), null);        // 最後一筆太舊
});

test('標題區間取最多檔採用的；日期簡寫', () => {
  const a = { from: '2026-12-18', to: '2026-12-24' }, b = { from: '2026-12-11', to: '2026-12-24' };
  assert.deepEqual(H.commonSpan([b, a, null, a]), a);
  assert.equal(H.commonSpan([null]), null);
  assert.equal(H.spanText(a), '12/18→12/24');
  assert.equal(H.spanText({ from: '2025-12-26', to: '2026-01-02' }), '2025/12/26→1/2');
  assert.equal(H.spanText({ from: '2026-10', to: '2026-11' }), '10–11 月');
  assert.equal(H.spanText({ from: '2026-11', to: '2026-11' }), '11 月');
});

test('實際資料：最新月與 monthlyChange 相同；集保兩份檔案算出來相同', () => {
  const flows = data('insider_flows.json'), hist = data('tdcc_history.json');
  const latest = flows.irb110Latest;
  for (const [code, s] of Object.entries(flows.stocks)) {
    const h = s.holding;
    const r = H.insider(h.series, `${latest}-05`, `${latest}-20`, latest);
    assert.equal(r ? r.v : null, h.latestMonth === latest && h.monthlyChange != null ? h.monthlyChange : null, code);
  }
  const from = hist.dates[3], to = hist.dates.at(-1);
  for (const code of Object.keys(hist.r).filter((_, i) => i % 10 === 0)) {
    const doc = data(`tdcc_weekly/${code}.json`);
    const a = H.big(hist.r[code].map((v, i) => [hist.dates[i], v]), from, to);
    const b = H.big(doc.w.map((w) => [w[0], w[3]]), from, to);
    assert.deepEqual(a && [a.v, a.from, a.to], b && [b.v, b.from, b.to], code);
  }
});
