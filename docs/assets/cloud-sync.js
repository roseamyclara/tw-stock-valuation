/* 個人資料的雲端同步：把瀏覽器裡的模擬投資、策略回測合併到登入者自己的雲端資料（Supabase user_docs）。
 *
 * 只負責「合併」和「何時讀寫」，不管畫面，也不知道資料內容。頁面照常讀寫瀏覽器裡的 store。
 *
 * 合併規則（mergeDocs）
 *   - 每一筆紀錄以 id 對應，updatedAt 較新的整筆勝出；兩邊都有的紀錄不會少。
 *   - 少了一筆不算刪除；要刪除須留下 { id, deleted: true, updatedAt }，否則另一台裝置會把它帶回來。
 *   - 自己帶 updatedAt 的欄位（例如設定值整組）取較新的那組；其他欄位跟著整份 updatedAt 較新的那一份。
 *   - a、b 對調結果相同，重複合併也不會變，所以多台裝置先後同步都會得到同一份。
 *
 * 瀏覽器裡的資料屬於誰（OWNER_KEY）
 *   - 沒有主人＝登入前的資料，第一次登入時併進帳號。
 *   - 主人是別人＝上一位使用者留下的，一律清掉，不會混進現在的帳號。
 *   - 登出後清掉瀏覽器裡的那一份；還有沒存到雲端的變更時先回報，不直接清。
 *   - 讀過雲端後主人不再是自己＝別的分頁已經登出或換人，這個分頁立刻停止同步，不把資料寫回來。
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.TwCloudSync = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const OWNER_KEY = "tw_cloud_owner";
  const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  const stampOf = (v) => (isObj(v) && Number.isFinite(Number(v.updatedAt)) ? Number(v.updatedAt) : 0);

  // 鍵排序後的 JSON：資料庫會重排鍵的順序，比對內容時不能受影響
  function canon(v) {
    if (Array.isArray(v)) return "[" + v.map((x) => canon(x === undefined ? null : x)).join(",") + "]";
    if (isObj(v)) {
      return "{" + Object.keys(v).filter((k) => v[k] !== undefined).sort()
        .map((k) => JSON.stringify(k) + ":" + canon(v[k])).join(",") + "}";
    }
    return JSON.stringify(v === undefined ? null : v);
  }
  const same = (a, b) => canon(a) === canon(b);

  // 兩筆同 id 的紀錄取一筆：較新的；時間相同時刪除優先，再用內容排序讓結果固定
  function pick(a, b) {
    const ta = stampOf(a), tb = stampOf(b);
    if (ta !== tb) return ta > tb ? a : b;
    const da = !!(a && a.deleted), db = !!(b && b.deleted);
    if (da !== db) return da ? a : b;
    return canon(a) >= canon(b) ? a : b;
  }

  const isRecordList = (v) => Array.isArray(v) && v.every((x) => isObj(x) && x.id !== undefined && x.id !== null);
  const isRecordMap = (v) => isObj(v) && Object.keys(v).length > 0 && Object.values(v).every((x) => isObj(x) && "updatedAt" in x);

  function mergeList(a, b) {
    const byId = new Map();
    for (const r of [...a, ...b]) {
      const k = String(r.id);
      byId.set(k, byId.has(k) ? pick(byId.get(k), r) : r);
    }
    return [...byId.values()].sort((x, y) => {
      const cx = Number(x.createdAt) || 0, cy = Number(y.createdAt) || 0;
      return cx - cy || (String(x.id) < String(y.id) ? -1 : 1);
    });
  }

  function mergeMap(a, b) {
    const out = {};
    for (const k of [...new Set([...Object.keys(a), ...Object.keys(b)])].sort()) {
      if (k === "__proto__") continue;
      out[k] = !(k in a) ? b[k] : !(k in b) ? a[k] : pick(a[k], b[k]);
    }
    return out;
  }

  function mergeDocs(a, b) {
    if (!isObj(a)) return isObj(b) ? b : null;
    if (!isObj(b)) return a;
    const newer = pick(a, b);
    const out = {};
    for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) {
      if (k === "__proto__") continue;
      const x = a[k], y = b[k];
      if (x === undefined || y === undefined) out[k] = x === undefined ? y : x;
      else if (k === "updatedAt" || k === "version") out[k] = Math.max(Number(x) || 0, Number(y) || 0);
      else if (isObj(x) && isObj(y) && Number.isFinite(x.updatedAt) && Number.isFinite(y.updatedAt)) out[k] = pick(x, y);
      else if (isRecordList(x) && isRecordList(y)) out[k] = mergeList(x, y);
      else if ((isRecordMap(x) || isRecordMap(y)) && isObj(x) && isObj(y)) out[k] = mergeMap(x, y);
      else out[k] = newer[k];
    }
    return out;
  }

  // ---------------------------------------------------------------- Supabase 存取
  // 每個請求都明寫 user_id：同步途中換了帳號時，資料庫規則會擋下來，不會寫進別人的帳號
  function supabaseDb(sb) {
    const fail = (error) => {
      const e = new Error(error.message || "cloud error");
      e.code = error.code || "";
      throw e;
    };
    return {
      async pull(uid) {
        const { data, error } = await sb.from("user_docs").select("kind,data,rev").eq("user_id", uid);
        if (error) fail(error);
        return Object.fromEntries((data || []).map((r) => [r.kind, { data: r.data, rev: r.rev }]));
      },
      // 回傳新的 rev；另一台裝置先寫了就回傳 null
      async insert(uid, kind, doc) {
        const { data, error } = await sb.from("user_docs").insert({ user_id: uid, kind, data: doc }).select("rev");
        if (error) { if (error.code === "23505") return null; fail(error); }
        return data && data[0] ? data[0].rev : null;
      },
      async update(uid, kind, doc, rev) {
        const { data, error } = await sb.from("user_docs").update({ data: doc })
          .eq("user_id", uid).eq("kind", kind).eq("rev", rev).select("rev");
        if (error) fail(error);
        return data && data[0] ? data[0].rev : null;
      },
    };
  }

  // ---------------------------------------------------------------- 同步
  /* store（由頁面的資料模組提供）
   *   kinds                  例如 ["sim", "backtest"]
   *   read(kind)             整份資料，沒有就回傳 null
   *   write(kind, doc)       換掉整份；doc 為 null 表示清空
   *   subscribe(fn)          資料變更時呼叫 fn(kind)，回傳取消訂閱的函式
   * onStatus(state, detail)  state：guest｜syncing｜synced｜pending｜error
   */
  function createSync({ store, db, storage, onStatus = () => {}, delay = 1500, versions = {}, timers = globalThis }) {
    let uid = null;      // 正在同步的帳號
    let gen = 0;         // 每次登入／登出加一；較舊的非同步工作看到不同就放棄
    let cloud = {};      // kind → { data, rev }：上次看到的雲端內容
    let loaded = false;  // 這次登入後是否已成功讀過雲端
    let applying = false;
    let timer = null;
    let running = null;

    const owner = () => { try { return storage.getItem(OWNER_KEY); } catch (_) { return null; } };
    const setOwner = (v) => { try { v ? storage.setItem(OWNER_KEY, v) : storage.removeItem(OWNER_KEY); } catch (_) {} };
    const put = (kind, doc) => { applying = true; try { store.write(kind, doc); } finally { applying = false; } };
    const clearLocal = () => { for (const k of store.kinds) put(k, null); };
    const dirty = (kind) => {
      const local = store.read(kind);
      if (!local) return false;
      const known = cloud[kind];
      return !known || !same(mergeDocs(local, known.data), known.data);
    };
    const taken = () => loaded && owner() !== uid; // 別的分頁登出或換了帳號
    const hasUnsaved = () => !!uid && !taken() && store.kinds.some((k) => (loaded ? dirty(k) : !!store.read(k)));

    function schedule() {
      timers.clearTimeout(timer);
      timer = timers.setTimeout(() => { sync(); }, delay);
    }

    // 讀雲端 → 合併 → 寫回瀏覽器 → 有差異才上傳；上傳撞到別台裝置就重來
    async function run(mine, me) {
      const live = () => mine === gen && uid === me && !taken();
      for (let attempt = 0; attempt < 5; attempt++) {
        const rows = await db.pull(me);
        if (!live()) return false;
        for (const kind of store.kinds) {
          const max = versions[kind];
          if (max && rows[kind] && Number(rows[kind].data.version) > max) {
            const e = new Error("newer version"); e.code = "outdated"; throw e; // 舊分頁不要蓋掉新格式的資料
          }
        }
        cloud = rows;
        for (const kind of store.kinds) {
          const local = store.read(kind);
          const merged = mergeDocs(local, rows[kind] && rows[kind].data);
          if (merged && !same(merged, local)) put(kind, merged);
        }
        loaded = true;
        setOwner(me); // 從這裡起，瀏覽器裡的資料屬於這個帳號
        let clash = false;
        for (const kind of store.kinds) {
          if (!dirty(kind)) continue;
          const known = cloud[kind];
          const doc = mergeDocs(store.read(kind), known && known.data); // 一定含雲端已有的紀錄，不會漏寫
          const rev = known ? await db.update(me, kind, doc, known.rev) : await db.insert(me, kind, doc);
          if (!live()) return false;
          if (rev === null) { clash = true; continue; }
          cloud[kind] = { data: doc, rev };
        }
        if (!clash && !store.kinds.some(dirty)) return true;
      }
      const e = new Error("too many conflicts"); e.code = "conflict"; throw e;
    }

    function sync() {
      if (!uid) return Promise.resolve(false);
      if (taken()) { stop(); return Promise.resolve(false); }
      timers.clearTimeout(timer); timer = null;
      if (running && running.gen === gen) return running.promise; // 進行中的那次結束前會再檢查一次變更
      const mine = gen, me = uid;
      onStatus("syncing");
      const promise = run(mine, me).then((ok) => {
        if (ok) onStatus("synced");
        return ok;
      }, (err) => {
        if (mine === gen) onStatus("error", { code: err.code || "", message: err.message });
        return false;
      }).finally(() => { if (running && running.promise === promise) running = null; });
      running = { gen: mine, promise };
      return promise;
    }

    function stop() {
      gen++; uid = null; cloud = {}; loaded = false;
      timers.clearTimeout(timer); timer = null;
      onStatus("guest");
    }

    const unsubscribe = store.subscribe(() => {
      if (applying || !uid || taken()) return;
      onStatus("pending");
      schedule();
    });

    return {
      signedIn(id) {
        if (uid === id) return sync();
        gen++; uid = id; cloud = {}; loaded = false;
        const o = owner();
        if (o && o !== id) { clearLocal(); setOwner(null); }
        return sync();
      },
      // 使用者按登出：先把變更存上去。還有沒存到的就回傳 false，由畫面問過再用 force
      async beforeSignOut({ force = false } = {}) {
        if (!uid) return true;
        if (!force) {
          if (hasUnsaved()) await sync();
          if (hasUnsaved()) return false;
        }
        if (taken()) { stop(); return true; }
        clearLocal(); setOwner(null);
        stop();
        return true;
      },
      // 登入狀態自己消失（憑證過期、在別的分頁登出）：停止同步，瀏覽器裡的資料留著等同一人回來
      signedOut() {
        if (uid) stop();
      },
      sync,
      hasUnsaved,
      destroy() { gen++; uid = null; timers.clearTimeout(timer); unsubscribe(); },
    };
  }

  return { mergeDocs, canon, supabaseDb, createSync, OWNER_KEY };
});
