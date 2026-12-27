// 雲端同步：合併規則、兩台裝置同時寫、換帳號、登出、斷線（不連網路）
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { mergeDocs, canon, createSync, supabaseDb, OWNER_KEY } = require('../docs/assets/cloud-sync.js');

const clone = (v) => JSON.parse(JSON.stringify(v));
const eq = (a, b) => assert.equal(canon(a), canon(b));
const rec = (id, t, extra = {}) => ({ id, updatedAt: t, ...extra });
const doc = (...items) => ({ version: 1, updatedAt: Math.max(0, ...items.map((x) => x.updatedAt)), items });
const ids = (d) => d.items.filter((x) => !x.deleted).map((x) => x.id).sort().join();

function memStorage() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
}
function memStore(kinds = ['sim', 'backtest']) {
  const data = {}, subs = new Set();
  return {
    kinds, data,
    read: (k) => (data[k] ? clone(data[k]) : null),
    write(k, d) { if (d) data[k] = clone(d); else delete data[k]; subs.forEach((f) => f(k)); },
    subscribe(f) { subs.add(f); return () => subs.delete(f); },
  };
}
// 仿資料庫：rev 由伺服器遞增，rev 對不上就不更新
function server() {
  const rows = {};
  const s = {
    rows, down: false, writes: 0, beforeWrite: null, beforePull: null,
    client: () => ({
      async pull(uid) { if (s.beforePull) await s.beforePull(uid); if (s.down) throw new Error('offline'); return clone(rows[uid] || {}); },
      async insert(uid, kind, data) {
        if (s.beforeWrite) await s.beforeWrite(uid, kind); if (s.down) throw new Error('offline');
        rows[uid] ||= {}; if (rows[uid][kind]) return null;
        rows[uid][kind] = { data: clone(data), rev: 1 }; s.writes++; return 1;
      },
      async update(uid, kind, data, rev) {
        if (s.beforeWrite) await s.beforeWrite(uid, kind); if (s.down) throw new Error('offline');
        const r = (rows[uid] || {})[kind]; if (!r || r.rev !== rev) return null;
        rows[uid][kind] = { data: clone(data), rev: rev + 1 }; s.writes++; return rev + 1;
      },
    }),
  };
  return s;
}
function device(srv, opts = {}) {
  const store = memStore(), storage = memStorage(), log = [];
  const timers = { setTimeout: () => 1, clearTimeout() {} }; // 測試自己呼叫 sync()，不等計時
  const sync = createSync({ store, storage, db: srv.client(), timers, onStatus: (s, d) => log.push(d && d.code ? `${s}:${d.code}` : s), ...opts });
  return { store, storage, sync, log };
}

test('合併：兩邊不同的紀錄都留下，同一筆取較新的', () => {
  const m = mergeDocs(doc(rec('a', 1), rec('b', 5, { q: 1 })), doc(rec('b', 9, { q: 2 }), rec('c', 3)));
  assert.equal(ids(m), 'a,b,c');
  assert.equal(m.items.find((x) => x.id === 'b').q, 2);
});

test('合併：刪除標記會蓋過較舊的紀錄，但蓋不過刪除後的修改', () => {
  const del = doc({ id: 'a', deleted: true, updatedAt: 5 });
  assert.equal(ids(mergeDocs(doc(rec('a', 4)), del)), '');
  assert.equal(ids(mergeDocs(doc(rec('a', 6)), del)), 'a');
  assert.equal(ids(mergeDocs(doc(rec('a', 5)), del)), '');
});

test('合併：對調、重複、三方先後順序都得到同一份（隨機 500 組）', () => {
  let seed = 7;
  const rnd = (n) => (seed = (seed * 48271) % 2147483647) % n;
  const make = () => ({
    ...doc(...[...new Set(Array.from({ length: rnd(6) }, () => 'r' + rnd(6)))].map((id) =>
      rnd(4) ? rec(id, rnd(5), { v: rnd(3) }) : { id, deleted: true, updatedAt: rnd(5) })),
    byCode: Object.fromEntries(Array.from({ length: rnd(4) }, () => ['k' + rnd(4), { updatedAt: rnd(5), v: rnd(3) }])),
  });
  for (let i = 0; i < 500; i++) {
    const a = make(), b = make(), c = make();
    const lists = (d) => ({ items: d.items, byCode: d.byCode });
    eq(lists(mergeDocs(a, b)), lists(mergeDocs(b, a)));
    eq(lists(mergeDocs(mergeDocs(a, b), c)), lists(mergeDocs(a, mergeDocs(b, c))));
    eq(mergeDocs(mergeDocs(a, b), b), mergeDocs(a, b));
  }
});

test('合併：空的一邊、設定值、異常的鍵', () => {
  eq(mergeDocs(null, doc(rec('a', 1))), doc(rec('a', 1)));
  eq(mergeDocs(doc(rec('a', 1)), undefined), doc(rec('a', 1)));
  assert.equal(mergeDocs(null, undefined), null);
  assert.equal(mergeDocs({ updatedAt: 1, cash: 10 }, { updatedAt: 2, cash: 20 }).cash, 20);
  const m = mergeDocs(JSON.parse('{"m":{"__proto__":{"updatedAt":1,"x":1}}}'), { m: { a: { updatedAt: 1 } } });
  assert.equal(m.m.x, undefined);
  assert.equal({}.x, undefined);
});

test('第一次登入：登入前的資料帶進帳號；換一台裝置看得到', async () => {
  const s = server(), a = device(s), b = device(s);
  a.store.write('sim', doc(rec('6696', 1)));
  assert.equal(await a.sync.signedIn('u1'), true);
  assert.equal(ids(s.rows.u1.sim.data), '6696');
  assert.equal(await b.sync.signedIn('u1'), true);
  assert.equal(ids(b.store.data.sim), '6696');
  assert.equal(s.writes, 1); // b 沒有新東西，不應該再寫
  assert.equal(a.log.at(-1), 'synced');
});

test('兩台裝置同時改：後寫的重新合併，兩邊的變更都在', async () => {
  const s = server(), a = device(s), b = device(s);
  await a.sync.signedIn('u1'); await b.sync.signedIn('u1');
  a.store.write('sim', doc(rec('a', 1))); await a.sync.sync();
  b.store.write('sim', doc(rec('b', 2)));
  let once = true;
  s.beforeWrite = async () => { // b 讀完、還沒寫時，a 又寫了一筆
    if (!once) return; once = false;
    a.store.write('sim', doc(rec('a', 1), rec('a2', 3))); await a.sync.sync();
  };
  assert.equal(await b.sync.sync(), true);
  assert.equal(ids(s.rows.u1.sim.data), 'a,a2,b');
  assert.equal(ids(b.store.data.sim), 'a,a2,b');
});

test('一台刪除，另一台同步後也不見，不會復活', async () => {
  const s = server(), a = device(s), b = device(s);
  a.store.write('sim', doc(rec('x', 1))); await a.sync.signedIn('u1'); await b.sync.signedIn('u1');
  a.store.write('sim', doc({ id: 'x', deleted: true, updatedAt: 5 })); await a.sync.sync();
  await b.sync.sync();
  assert.equal(ids(b.store.data.sim), '');
  assert.equal(ids(s.rows.u1.sim.data), '');
});

test('瀏覽器資料意外被清空時，不會把雲端的也清掉', async () => {
  const s = server(), a = device(s);
  a.store.write('sim', doc(rec('x', 1))); await a.sync.signedIn('u1');
  a.store.write('sim', doc()); await a.sync.sync();
  assert.equal(ids(s.rows.u1.sim.data), 'x');
  assert.equal(ids(a.store.data.sim), 'x');
});

test('同步途中又改了資料：同一次就會存上去', async () => {
  const s = server(), a = device(s);
  a.store.write('sim', doc(rec('x', 1)));
  let once = true;
  s.beforeWrite = async () => { if (once) { once = false; a.store.write('sim', doc(rec('x', 1), rec('y', 2))); } };
  assert.equal(await a.sync.signedIn('u1'), true);
  assert.equal(ids(s.rows.u1.sim.data), 'x,y');
});

test('登出：清掉瀏覽器那份，下一位登入的人看不到', async () => {
  const s = server(), a = device(s);
  a.store.write('sim', doc(rec('x', 1))); await a.sync.signedIn('u1');
  assert.equal(await a.sync.beforeSignOut(), true);
  assert.equal(a.store.read('sim'), null);
  assert.equal(a.storage.getItem(OWNER_KEY), null);
  await a.sync.signedIn('u2');
  assert.equal(a.store.read('sim'), null);
  assert.equal(s.rows.u2, undefined);
});

test('沒按登出就換人（憑證過期）：前一位的資料不會混進新帳號', async () => {
  const s = server(), a = device(s);
  a.store.write('sim', doc(rec('x', 1))); await a.sync.signedIn('u1');
  a.sync.signedOut();
  assert.equal(ids(a.store.data.sim), 'x'); // 同一人回來還在
  s.down = true;
  await a.sync.signedIn('u2'); // 連不上雲端時也不能顯示前一位的
  assert.equal(a.store.read('sim'), null);
  s.down = false; await a.sync.sync();
  assert.equal(s.rows.u2, undefined);
});

test('讀雲端途中換帳號：舊的回應作廢，不寫進新帳號', async () => {
  const s = server(), a = device(s);
  s.rows.u1 = { sim: { data: doc(rec('secret', 1)), rev: 1 } };
  let release; const gate = new Promise((r) => { release = r; });
  s.beforePull = (uid) => (uid === 'u1' ? gate : null);
  const first = a.sync.signedIn('u1');
  const second = a.sync.signedIn('u2');
  await second; release();
  assert.equal(await first, false);
  assert.equal(a.store.read('sim'), null);
  assert.equal(s.rows.u2, undefined);
});

test('斷線：資料留在瀏覽器，連上後補存；登出前會先回報還沒存', async () => {
  const s = server(), a = device(s);
  await a.sync.signedIn('u1');
  s.down = true;
  a.store.write('sim', doc(rec('x', 1)));
  assert.equal(await a.sync.sync(), false);
  assert.equal(a.log.at(-1), 'error');
  assert.equal(await a.sync.beforeSignOut(), false);
  assert.equal(ids(a.store.data.sim), 'x');
  s.down = false;
  assert.equal(await a.sync.beforeSignOut(), true);
  assert.equal(ids(s.rows.u1.sim.data), 'x');
});

test('一登入就斷線：登入前的資料不會被清，也算還沒存', async () => {
  const s = server(), a = device(s);
  a.store.write('sim', doc(rec('x', 1))); s.down = true;
  assert.equal(await a.sync.signedIn('u1'), false);
  assert.equal(ids(a.store.data.sim), 'x');
  assert.equal(await a.sync.beforeSignOut(), false);
  assert.equal(await a.sync.beforeSignOut({ force: true }), true);
  assert.equal(a.store.read('sim'), null);
});

test('雲端是較新的格式：舊分頁不覆蓋', async () => {
  const s = server(), a = device(s, { versions: { sim: 1 } });
  s.rows.u1 = { sim: { data: { version: 2, items: [] }, rev: 3 } };
  a.store.write('sim', doc(rec('x', 1)));
  assert.equal(await a.sync.signedIn('u1'), false);
  assert.equal(a.log.at(-1), 'error:outdated');
  assert.equal(s.rows.u1.sim.rev, 3);
});

test('Supabase 存取：每個請求都限定自己的 user_id 和 rev', async () => {
  const calls = [];
  const q = (result) => { const o = {}; for (const m of ['select', 'insert', 'update', 'eq']) o[m] = (...a) => { calls.push([m, ...a]); return o; }; o.then = (f, r) => Promise.resolve(result).then(f, r); return o; };
  let result = { data: [{ rev: 4 }], error: null };
  const db = supabaseDb({ from: (t) => { calls.push(['from', t]); return q(result); } });
  assert.equal(await db.update('u1', 'sim', { a: 1 }, 3), 4);
  assert.deepEqual(calls, [['from', 'user_docs'], ['update', { data: { a: 1 } }], ['eq', 'user_id', 'u1'], ['eq', 'kind', 'sim'], ['eq', 'rev', 3], ['select', 'rev']]);
  result = { data: [], error: null };
  assert.equal(await db.update('u1', 'sim', {}, 3), null);
  result = { data: null, error: { code: '23505', message: 'dup' } };
  assert.equal(await db.insert('u1', 'sim', {}), null);
  result = { data: null, error: { code: '23514', message: 'too big' } };
  await assert.rejects(db.insert('u1', 'sim', {}), { code: '23514' });
});
