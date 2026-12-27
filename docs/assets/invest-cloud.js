/* 模擬投資與策略回測的資料 ⇄ 雲端同步的格式（window.TwUserStore，給 cloud.js 用）
 *
 * 頁面照舊只透過 InvestStore 讀寫 localStorage 的 tw_invest_v1。那份資料沒有「每一筆何時改的」，刪除也不留痕跡，
 * 所以這裡另外存一份帶時間的對照（tw_invest_sync_v1）：每次要同步時拿目前的資料和對照比，
 * 新增或改過的蓋上時間、不見的留下刪除標記，兩台裝置才能逐筆合併，刪掉的也不會被另一台帶回來。
 *
 *   sim      { version, settings:{updatedAt,…}, stars:{代號:{updatedAt,at}}, lots:[{…,updatedAt}], sold:[{…,updatedAt}] }
 *   backtest { version, config:{updatedAt,…} }
 *   刪除標記 { id?, deleted:true, updatedAt }
 *
 * 寫入順序不能換（同一個瀏覽器可能開著好幾個分頁，另一個分頁會在兩次寫入之間讀到）：
 *   換資料：先寫 InvestStore 再寫對照——中途只會看到「多出來的」，不會誤判成刪除。
 *   清空：先清對照再清 InvestStore——沒有對照就不會產生刪除標記。 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else if (root.InvestStore) root.TwUserStore = factory().createStore(root.InvestStore, root.localStorage);
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const DATA_KEY = "tw_invest_v1", SYNC_KEY = "tw_invest_sync_v1";
  const KINDS = ["sim", "backtest"], VERSION = 1;

  const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  const canon = (v) => (Array.isArray(v) ? `[${v.map(canon)}]` : isObj(v)
    ? `{${Object.keys(v).filter((k) => v[k] !== undefined).sort().map((k) => JSON.stringify(k) + ":" + canon(v[k]))}}` : JSON.stringify(v === undefined ? null : v));
  const same = (a, b) => canon(a) === canon(b);
  const unknown = (r, known) => Object.fromEntries(Object.entries(r).filter(([k]) => !(k in known)));
  const bare = (r) => { const { updatedAt, ...rest } = r; return rest; };

  function createStore(Store, storage, now = Date.now) {
    const parse = (key) => { try { return JSON.parse(storage.getItem(key)); } catch (_) { return null; } };
    const readShadow = () => { const s = parse(SYNC_KEY); return isObj(s) ? s : {}; };
    function writeShadow(s) {
      try { Object.keys(s).length ? storage.setItem(SYNC_KEY, JSON.stringify(s)) : storage.removeItem(SYNC_KEY); } catch (_) { /* 空間滿了：下次同步再比一次 */ }
    }
    const defaults = () => Store.clean(null);

    /** 目前的資料；讀不到或格式不認得時回傳 null，不能當成「使用者全刪了」 */
    function current() {
      const raw = parse(DATA_KEY);
      return isObj(raw) && raw.v === 1 ? raw : null;
    }

    // 一組紀錄和對照比，回傳蓋好時間的新對照。first：還沒有對照（登入前的資料），用資料原本的時間
    function stampAll(cur, old, t, first) {
      const out = new Map();
      let i = 0;
      for (const [k, v] of cur) {
        const o = old.get(k);
        if (o && !o.deleted && same(bare(o), v)) out.set(k, o);
        else out.set(k, { ...v, updatedAt: o ? Math.max(t, o.updatedAt + 1) : first ? t - i++ : t });
      }
      for (const [k, o] of old) {
        if (cur.has(k)) continue;
        out.set(k, o.deleted ? o : { ...(o.id !== undefined ? { id: o.id } : {}), deleted: true, updatedAt: Math.max(t, o.updatedAt + 1) });
      }
      return out;
    }
    const byId = (list) => new Map((Array.isArray(list) ? list : []).filter((r) => isObj(r) && r.id !== undefined).map((r) => [String(r.id), r]));

    // 和 mergeDocs 合併後的順序一致，內容沒變就不會重寫雲端
    const sorted = (m) => [...m.values()].sort((a, b) => (String(a.id) < String(b.id) ? -1 : 1));

    // 設定值整組比；從來沒動過（和預設一樣）時間記 0，不會蓋掉帳號裡改過的
    // 帳號裡有這個頁面不認得的欄位（別台已經是新版）：原樣留著。帳號裡缺新欄位（別台還是舊版）：當作預設，不算改過
    function stampGroup(v, old, def, t) {
      if (old) v = { ...unknown(bare(old), def), ...v };
      if (old && same({ ...def, ...bare(old) }, v)) return old;
      if (!old && same(v, def)) return { ...v, updatedAt: 0 };
      return { ...v, updatedAt: old ? Math.max(t, old.updatedAt + 1) : t };
    }

    /** 把目前的資料併進對照並存起來 */
    function absorb() {
      const shadow = readShadow(), raw = current();
      if (!raw) return shadow;
      const d = Store.clean(raw), def = defaults();
      const first = !shadow.sim;
      const t = first ? Date.parse(d.updatedAt) || now() : now();
      const old = shadow.sim || {}, oldStars = old.stars || {};
      const stars = new Map(Object.entries(d.stars).map(([c, at]) => [c, { ...(oldStars[c] && !oldStars[c].deleted ? bare(oldStars[c]) : {}), at }]));
      const sim = {
        ...old,
        version: VERSION,
        settings: stampGroup(d.settings, old.settings, def.settings, t),
        stars: Object.fromEntries(stampAll(stars, new Map(Object.entries(oldStars)), t, false)),
        lots: sorted(stampAll(byId(raw.lots), byId(old.lots), t, first)),
        sold: sorted(stampAll(byId(raw.sold), byId(old.sold), t, first)), // 畫面上新的在前，時間依序遞減，順序才留得住
      };
      const backtest = { ...shadow.backtest, version: VERSION, config: stampGroup(d.backtest, shadow.backtest && shadow.backtest.config, def.backtest, t) };
      const next = { sim, backtest };
      if (!same(next, shadow)) writeShadow(next);
      return next;
    }

    const blank = {
      sim: (d) => d.settings.updatedAt === 0 && !d.lots.length && !d.sold.length && !Object.keys(d.stars).length,
      backtest: (d) => d.config.updatedAt === 0,
    };

    /** 對照 → 頁面用的格式 */
    function project(shadow) {
      const d = defaults(), sim = shadow.sim, bt = shadow.backtest;
      const alive = (list) => (list || []).filter((r) => !r.deleted);
      if (sim) {
        if (sim.settings) d.settings = bare(sim.settings);
        for (const [c, s] of Object.entries(sim.stars || {})) if (!s.deleted) d.stars[c] = s.at;
        d.lots = alive(sim.lots).sort((a, b) => (String(a.id) < String(b.id) ? -1 : 1)).map(bare); // id 開頭是買進的時間
        d.sold = alive(sim.sold).sort((a, b) => b.updatedAt - a.updatedAt || (String(a.id) < String(b.id) ? -1 : 1)).map(bare);
      }
      if (bt && bt.config) d.backtest = bare(bt.config);
      return Store.clean(d);
    }
    const put = (d) => Store.update((x) => { for (const k of ["settings", "stars", "lots", "sold", "backtest"]) x[k] = d[k]; });

    return {
      kinds: KINDS,
      versions: { sim: VERSION, backtest: VERSION },
      read(kind) {
        const shadow = absorb();
        // 頁面那份壞掉或不見、對照還在：用對照補回來
        if (shadow.sim && !current()) put(project(shadow));
        const doc = shadow[kind];
        return doc && !blank[kind](doc) ? doc : null;
      },
      write(kind, doc) {
        if (!doc) {
          writeShadow({});
          put(defaults());
          return;
        }
        const next = { ...absorb(), [kind]: doc };
        const d = project(next), cur = current();
        if (!cur || !same({ ...Store.clean(cur), updatedAt: null }, { ...d, updatedAt: null })) put(d);
        writeShadow(next);
      },
      subscribe: (f) => Store.subscribe(() => f()),
    };
  }

  return { createStore, DATA_KEY, SYNC_KEY };
});
