// 模擬投資、策略回測接上雲端同步：用真的 invest-store.js、invest-core.js，資料庫是假的（不連網路）
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const Sync = require('../docs/assets/cloud-sync.js');
const Bridge = require('../docs/assets/invest-cloud.js');
const Core = require('../docs/assets/invest-core.js');
const STORE = fs.readFileSync(path.join(__dirname, '../docs/assets/invest-store.js'), 'utf8');
const clone = (v) => JSON.parse(JSON.stringify(v));

let clock = Date.parse('2026-12-27T00:00:00Z');
const tick = () => (clock += 1000);
function server() {
  const rows = {};
  return { rows, down: false, writes: 0, client() {
    const s = this;
    return {
      async pull(u) { if (s.down) throw new Error('offline'); return clone(rows[u] || {}); },
      async insert(u, k, d) { if (s.down) throw new Error('offline'); rows[u] ||= {}; if (rows[u][k]) return null; rows[u][k] = { data: clone(d), rev: 1 }; s.writes++; return 1; },
      async update(u, k, d, rev) { if (s.down) throw new Error('offline'); const r = rows[u][k]; if (!r || r.rev !== rev) return null; rows[u][k] = { data: clone(d), rev: rev + 1 }; s.writes++; return rev + 1; },
    };
  } };
}
/** 一個瀏覽器：分頁共用 localStorage，改動時其他分頁收到 storage 事件（可延後送達） */
function browser(srv, src = STORE) {
  const m = new Map(), tabs = [];
  const box = { m, tabs, hold: false, queue: [], flush() { box.queue.splice(0).forEach((f) => f()); } };
  box.tab = () => {
    const on = [];
    const me = { on };
    const send = (key) => tabs.filter((t) => t !== me).forEach((t) => { const go = () => t.on.forEach((f) => f({ key })); box.hold ? box.queue.push(go) : go(); });
    const storage = {
      getItem: (k) => (m.has(k) ? m.get(k) : null),
      setItem(k, v) { if (m.get(k) === String(v)) return; m.set(k, String(v)); send(k); },
      removeItem(k) { if (m.delete(k)) send(k); },
    };
    const w = { addEventListener: (t, f) => { if (t === 'storage') on.push(f); } };
    class FakeDate extends Date { constructor(...a) { super(...(a.length ? a : [clock])); } static now() { return clock; } }
    vm.runInNewContext(src, { window: w, localStorage: storage, console, Date: FakeDate });
    const S = w.InvestStore, store = Bridge.createStore(S, storage, () => clock), log = [];
    const sync = Sync.createSync({ store, storage, db: srv.client(), versions: store.versions, timers: { setTimeout: () => 1, clearTimeout() {} }, onStatus: (s) => log.push(s) });
    Object.assign(me, { S, store, sync, storage, log,
      star(code, price = 100) { tick(); const id = clock.toString(36) + '0'; S.update((d) => { d.stars[code] = new Date(clock).toISOString(); d.lots.push({ id, code, name: code, buyDate: '2026-12-24', buyPrice: price, buyShares: 10, shares: 10, from: '2026-12-24', cost: price * 10, fee: 20, cash: 0, other: 0 }); }); return id; },
      sell(id, n) { tick(); S.update((d) => { const i = d.lots.findIndex((l) => l.id === id); const r = Core.sell(d.lots[i], [], n, 120, '2026-12-25', d.settings); d.sold.unshift(r.sold); if (r.rest) d.lots[i] = r.rest; else d.lots.splice(i, 1); }); },
      unstar(code) { tick(); S.update((d) => { delete d.stars[code]; d.lots = d.lots.filter((l) => l.code !== code); }); },
      view: () => { const d = S.get(); return { stars: Object.keys(d.stars).sort().join(), lots: d.lots.map((l) => `${l.code}x${l.shares}`).sort().join(), sold: d.sold.map((l) => `${l.code}x${l.shares}`).join() }; },
    });
    tabs.push(me);
    return me;
  };
  return box;
}
const device = (srv, src) => browser(srv, src).tab();
const V = (stars, lots, sold = '') => ({ stars, lots, sold });

test('登入前的收藏、持股、已賣出、設定和回測名單都帶進帳號，換裝置一模一樣', async () => {
  const s = server(), a = device(s), b = device(s);
  a.star('6919'); a.star('6446'); const id = a.star('4743'); a.sell(id, 4); a.sell(id, 3);
  a.S.update((d) => { d.settings.amount = 50000; d.settings.feeRate = 0.0855; d.backtest.codes = ['2330', '2454']; d.backtest.start = '2024-01-02'; });
  const before = clone(a.S.get());
  assert.equal(await a.sync.signedIn('u1'), true);
  const strip = (d) => ({ ...clone(d), updatedAt: null });
  assert.deepEqual(strip(a.S.get()), strip(before)); // 登入不改變畫面上的任何東西
  assert.equal(await b.sync.signedIn('u1'), true);
  assert.deepEqual(strip(b.S.get()), strip(before)); // 含已賣出的順序
  assert.equal(s.writes, 2); // sim、backtest 各寫一次；b 沒有新東西
});

test('什麼都沒做過的人登入：不寫任何資料', async () => {
  const s = server(), a = device(s);
  assert.equal(await a.sync.signedIn('u1'), true);
  assert.equal(s.writes, 0);
  assert.equal(await a.sync.beforeSignOut(), true);
});

test('新裝置的預設設定不會蓋掉帳號裡改過的設定', async () => {
  const s = server(), a = device(s), b = device(s);
  a.S.update((d) => { d.settings.minFee = 1; }); await a.sync.signedIn('u1');
  tick(); b.star('2330'); await b.sync.signedIn('u1');
  assert.equal(b.S.get().settings.minFee, 1);
  tick(); b.S.update((d) => { d.settings.minFee = 5; }); await b.sync.sync(); await a.sync.sync();
  assert.equal(a.S.get().settings.minFee, 5);
});

test('兩台各自買進：兩邊都在；取消收藏後不會被另一台帶回來', async () => {
  const s = server(), a = device(s), b = device(s);
  a.star('6919'); await a.sync.signedIn('u1'); b.star('6446'); await b.sync.signedIn('u1'); await a.sync.sync();
  assert.deepEqual(a.view(), V('6446,6919', '6446x10,6919x10'));
  a.unstar('6919'); await a.sync.sync();
  b.star('2330'); await b.sync.sync(); await a.sync.sync();
  assert.deepEqual(b.view(), V('2330,6446', '2330x10,6446x10'));
  assert.deepEqual(a.view(), b.view());
  a.star('6919'); await a.sync.sync(); await b.sync.sync(); // 取消後再收藏
  assert.deepEqual(b.view(), V('2330,6446,6919', '2330x10,6446x10,6919x10'));
});

test('賣一部分、全部賣出、刪除賣出紀錄都同步', async () => {
  const s = server(), a = device(s), b = device(s);
  const id = a.star('6919'); await a.sync.signedIn('u1'); await b.sync.signedIn('u1');
  b.sell(id, 4); await b.sync.sync(); await a.sync.sync();
  assert.deepEqual(a.view(), V('6919', '6919x6', '6919x4'));
  a.sell(id, 6); await a.sync.sync(); await b.sync.sync();
  assert.deepEqual(b.view(), V('6919', '', '6919x6,6919x4'));
  tick(); b.S.update((d) => { d.sold = d.sold.filter((x) => x.shares !== 4); }); await b.sync.sync(); await a.sync.sync();
  assert.deepEqual(a.view(), V('6919', '', '6919x6'));
});

test('同一筆在兩台同一天各賣一次：只算一筆', async () => {
  const s = server(), a = device(s), b = device(s);
  const id = a.star('6919'); await a.sync.signedIn('u1'); await b.sync.signedIn('u1');
  a.sell(id, 10); b.sell(id, 10); await a.sync.sync(); await b.sync.sync(); await a.sync.sync();
  assert.deepEqual(a.view(), V('6919', '', '6919x10'));
  assert.deepEqual(b.view(), a.view());
});

test('登出後畫面清空、雲端完整；下一位登入看不到，也不會混入', async () => {
  const s = server(), a = device(s);
  a.star('6919'); a.S.update((d) => { d.backtest.codes = ['2330']; }); await a.sync.signedIn('u1');
  assert.equal(await a.sync.beforeSignOut(), true);
  assert.deepEqual(a.view(), V('', '')); assert.equal(a.S.get().backtest.codes.length, 0);
  assert.equal(a.storage.getItem(Bridge.SYNC_KEY), null);
  await a.sync.signedIn('u2'); assert.deepEqual(a.view(), V('', '')); assert.equal(s.rows.u2, undefined);
  await a.sync.beforeSignOut(); await a.sync.signedIn('u1');
  assert.deepEqual(a.view(), V('6919', '6919x10')); assert.deepEqual([...a.S.get().backtest.codes], ['2330']);
});

test('憑證過期後在同一台離線增刪，同一人回來時都補上', async () => {
  const s = server(), a = device(s), b = device(s);
  a.star('6919'); a.star('6446'); await a.sync.signedIn('u1'); a.sync.signedOut();
  a.unstar('6919'); a.star('2330');
  await a.sync.signedIn('u1'); await b.sync.signedIn('u1');
  assert.deepEqual(b.view(), V('2330,6446', '2330x10,6446x10'));
});

test('兩個分頁：一個登出時，另一個不會把清空當成刪除，也不會把資料寫回瀏覽器', async () => {
  const s = server(), box = browser(s), a = box.tab(), b = box.tab();
  a.star('6919'); await a.sync.signedIn('u1'); await b.sync.signedIn('u1');
  assert.equal(await a.sync.beforeSignOut(), true);
  assert.equal(await b.sync.sync(), false); // b 還沒收到登出通知就先同步
  assert.deepEqual(b.view(), V('', ''));
  assert.equal(s.rows.u1.sim.data.lots.filter((x) => !x.deleted).length, 1);
  assert.equal(b.log.at(-1), 'guest');
  // 登出後以訪客身分新增，再由另一個人登入：不會寫進 u1
  a.star('2330'); assert.equal(await b.sync.sync(), false);
  assert.equal(s.rows.u1.sim.data.lots.length, 1);
});

test('兩個分頁：通知延遲時各自操作，雲端不漏、不誤刪', async () => {
  const s = server(), box = browser(s), a = box.tab(), b = box.tab(), other = device(s);
  a.star('6919'); await a.sync.signedIn('u1'); await b.sync.signedIn('u1');
  other.star('6446'); await other.sync.signedIn('u1');
  box.hold = true;
  await a.sync.sync();          // a 拿到 6446；b 的記憶體還是舊的
  await b.sync.sync();
  b.star('2330'); await b.sync.sync(); await a.sync.sync();
  box.flush(); box.hold = false; await a.sync.sync(); await b.sync.sync();
  assert.deepEqual(a.view(), V('2330,6446,6919', '2330x10,6446x10,6919x10'));
  assert.deepEqual(b.view(), a.view());
  assert.equal(s.rows.u1.sim.data.lots.some((x) => x.deleted), false);
});

test('頁面那份資料壞掉或不見：不當成刪除，用對照補回來', async () => {
  for (const bad of [null, '{oops', '{"v":2,"lots":[]}']) {
    const s = server(), a = device(s);
    a.star('6919'); await a.sync.signedIn('u1');
    if (bad === null) a.storage.removeItem(Bridge.DATA_KEY); else a.storage.setItem(Bridge.DATA_KEY, bad);
    assert.equal(await a.sync.sync(), true);
    assert.equal(s.rows.u1.sim.data.lots.some((x) => x.deleted), false, String(bad));
    assert.deepEqual(a.view(), V('6919', '6919x10'));
  }
});

test('裝置時鐘慢了：後來的修改還是算新的', async () => {
  const s = server(), a = device(s), b = device(s);
  a.star('6919'); await a.sync.signedIn('u1'); await b.sync.signedIn('u1');
  const real = clock; clock -= 86400000; // b 的時鐘慢一天
  b.unstar('6919'); await b.sync.sync(); clock = real; await a.sync.sync();
  assert.deepEqual(a.view(), V('', ''));
});

test('存滿 500 筆賣出和全市場回測名單，仍在每類 256 KB 內', () => {
  const s = server(), a = device(s);
  a.S.update((d) => {
    for (let i = 0; i < 500; i++) d.sold.push({ id: 'mfx1a2b3' + i + '-2026-12-25-1237', code: '6919', name: '康霈*', buyDate: '2026-12-24', buyPrice: 80.7, shares: 1237, cost: 99825.9, fee: 142, cash: 1234.5678, other: 0, sellDate: '2026-12-25', sellPrice: 80.7, sellFee: 142, tax: 299, gain: 0, total: -583, ret: -0.5832 });
    d.backtest.codes = Array.from({ length: 2384 }, (_, i) => String(1000 + i));
    d.backtest.ran = JSON.stringify({ b: { codes: d.backtest.codes } });
  });
  for (const k of ['sim', 'backtest']) assert.ok(Buffer.byteLength(JSON.stringify(a.store.read(k))) < 262144 * 0.85, k);
});

// 之後的版本多了設定欄位（例如回測的市值條件）：舊頁面不認得，也不能弄丟
const NEXT = STORE.replace('backtest: { codes: [],', (m) => m + ' newMin: 0, newMax: 0,');
test('新舊版本混用：舊頁面修改後，不認得的欄位原樣留著；升級本身不算修改', async () => {
  assert.notEqual(NEXT, STORE);
  const s = server(), old = device(s), a = device(s, NEXT);
  old.S.update((d) => { d.backtest.codes = ['2330']; }); await old.sync.signedIn('u1');
  const w = s.writes; await a.sync.signedIn('u1');
  assert.equal(s.writes, w); // 新版只是多了預設值，沒有東西要寫
  assert.deepEqual([a.S.get().backtest.codes.join(), a.S.get().backtest.newMin], ['2330', 0]);
  tick(); a.S.update((d) => { d.backtest.newMin = 50; d.backtest.newMax = 300; }); await a.sync.sync(); await old.sync.sync();
  assert.equal('newMin' in old.S.get().backtest, false);
  assert.equal(await old.sync.sync(), true);
  tick(); old.S.update((d) => { d.backtest.codes = ['2330', '6919']; }); await old.sync.sync(); await a.sync.sync();
  const { codes, newMin, newMax } = a.S.get().backtest;
  assert.deepEqual([codes.join(), newMin, newMax], ['2330,6919', 50, 300]);
  tick(); a.S.update((d) => { d.backtest.newMin = 0; }); await a.sync.sync(); await old.sync.sync(); await a.sync.sync();
  assert.equal(a.S.get().backtest.newMin, 0); // 清掉條件不會又跑回來
});

test('帳號裡有整塊不認得的資料、收藏多了欄位：舊頁面存檔後都還在', async () => {
  const s = server(), a = device(s);
  a.star('6919'); a.S.update((d) => { d.backtest.codes = ['2330']; }); await a.sync.signedIn('u1');
  for (const k of ['sim', 'backtest']) { s.rows.u1[k].data.extra = { x: 1, updatedAt: clock }; s.rows.u1[k].rev++; }
  Object.assign(s.rows.u1.sim.data.stars['6919'], { note: '觀察', updatedAt: clock + 1 });
  clock += 5000; await a.sync.sync();
  a.star('6446'); a.S.update((d) => { d.backtest.codes = []; }); await a.sync.sync();
  assert.equal(s.rows.u1.sim.data.extra.x, 1);
  assert.equal(s.rows.u1.backtest.data.extra.x, 1);
  assert.equal(s.rows.u1.sim.data.stars['6919'].note, '觀察');
  assert.ok(s.rows.u1.sim.data.stars['6446']);
});

test('上次的回測跟著帳號走：登出清掉，登入帶回來，換裝置也有', async () => {
  const s = server(), a = device(s), b = device(s), ran = JSON.stringify({ b: { codes: ['2330'], start: '2024-01-02' } });
  a.S.update((d) => { d.backtest.codes = ['2330']; d.backtest.ran = ran; }); await a.sync.signedIn('u1');
  assert.equal(await a.sync.beforeSignOut(), true); assert.equal(a.S.get().backtest.ran, '');
  await a.sync.signedIn('u1'); assert.equal(a.S.get().backtest.ran, ran);
  await b.sync.signedIn('u1'); assert.equal(b.S.get().backtest.ran, ran);
});
