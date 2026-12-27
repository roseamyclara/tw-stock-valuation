/* 策略回測頁（index.html#backtest）：整批個股、同一段期間、每檔投入一樣多，比哪一檔賺最多 */
(() => {
  "use strict";
  const Core = window.InvestCore, Store = window.InvestStore, Data = window.InvestData, UI = window.InvestUI, App = window.InvestApp;
  const { esc } = window.StockPanel.util;
  const { money, signed, pct, px, int } = UI;
  const root = document.getElementById("backtestSection");
  if (!root || !App) return;
  const $ = (s) => root.querySelector(s);
  const FIRST_DAY = "2005-01-01"; // 股利公告從 2005 年起才有（收盤價是 2004-02 起）
  const MAX_FULL = 500;           // 買進日在今年以前時，每檔要另外下載一份歷史，一次最多這麼多檔
  const cfg = () => Store.get().backtest;
  const set = (f) => Store.update((d) => f(d.backtest));
  const nameOf = (c) => (App.row(c) || {}).n || c;

  // ---------------------------------------------------------------- 名單
  /** 首頁按「加入策略回測」（搜尋時是勾選的個股）：已有名單時問要換掉還是合併 */
  async function addBatch(codes, label) {
    if (!codes.length) { UI.toast("目前的條件沒有符合的個股"); return; }
    const had = cfg().codes;
    const fresh = codes.filter((c) => !had.includes(c));
    let merge = false;
    if (had.length && !(fresh.length === 0 && had.length === codes.length)) {
      const v = await UI.ask({
        title: `加入 ${int(codes.length)} 檔`,
        body: `<p class="iv-line">回測名單裡已經有 ${int(had.length)} 檔。要換成這次的 ${int(codes.length)} 檔，還是合併成 ${int(had.length + fresh.length)} 檔？</p>`,
        buttons: [{ text: "取消" }, { text: "合併", value: "merge" }, { text: "換成這次的", value: "swap", kind: "main" }],
      });
      if (!v) return;
      merge = v === "merge";
    }
    set((b) => {
      b.label = merge && b.label ? `${b.label}＋${label}` : label;
      b.codes = merge ? [...b.codes, ...fresh] : codes;
    });
    App.go("backtest");
    UI.toast(`回測名單共 ${int(cfg().codes.length)} 檔，選好日期就可以開始`);
  }
  document.getElementById("toBacktest")?.addEventListener("click", () => {
    const v = App.view();
    if (!v) { UI.toast("搜尋結果還在載入，請稍等一下再按"); return; }
    if (v.searched && !v.codes.length) { UI.toast("先勾選個股，或按「全選」，再加入策略回測"); return; }
    addBatch(v.codes, v.label);
  });

  const CHIPS = window.matchMedia("(max-width: 860px)").matches ? 12 : 40; // 手機先列 12 檔，免得結果被擠到很下面
  let allChips = false;
  function paintList() {
    const b = cfg(), n = b.codes.length;
    $("#btCount").textContent = `${int(n)} 檔`;
    $("#btFrom").textContent = n && b.label ? `名單來源：${b.label}` : "";
    $("#btEmpty").hidden = n > 0;
    $("#btClear").hidden = !n;
    $("#btStars").hidden = !Object.keys(Store.get().stars).some((c) => !b.codes.includes(c));
    const list = allChips ? b.codes : b.codes.slice(0, CHIPS);
    $("#btChips").innerHTML = list.map((c) => `<li><span>${esc(c)} ${esc(nameOf(c))}</span><button type="button" data-rm="${esc(c)}" aria-label="從名單移除 ${esc(nameOf(c))}">×</button></li>`).join("")
      + (n > CHIPS ? `<li class="is-more"><button type="button" id="btMoreChips">${allChips ? "收起" : `還有 ${int(n - CHIPS)} 檔，全部顯示`}</button></li>` : "");
  }
  $("#btChips").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.id === "btMoreChips") { allChips = !allChips; paintList(); return; }
    set((x) => { x.codes = x.codes.filter((c) => c !== b.dataset.rm); });
  });
  $("#btClear").addEventListener("click", () => set((b) => { b.codes = []; b.label = ""; shown = b.ran = ""; })); // 名單清掉了，下次來就不帶回舊的結果
  $("#btStars").addEventListener("click", () => set((b) => {
    b.codes = [...new Set([...b.codes, ...Object.keys(Store.get().stars)])];
    b.label = b.label ? `${b.label}＋我的收藏` : "我的收藏";
  }));
  $("#btAdd").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = $("#btAddQ");
    const words = input.value.split(/[\s,，、\u3000]+/u).filter(Boolean);
    const rows = App.rows(), found = [], miss = [];
    for (const w of words) {
      const r = rows.find((x) => x.c === w.toUpperCase()) || rows.find((x) => x.n.replace(/[*＊]$/, "") === w.replace(/[*＊]$/, ""));
      if (r) found.push(r.c); else miss.push(w);
    }
    if (found.length) set((b) => { b.codes = [...new Set([...b.codes, ...found])]; if (!b.label) b.label = "自己輸入"; });
    input.value = miss.join(" ");
    if (miss.length) UI.toast(`找不到：${miss.join("、")}，請輸入代號或完整名稱`, 4500);
  });

  // ---------------------------------------------------------------- 設定
  const startEl = $("#btStart"), endEl = $("#btEnd"), budgetEl = $("#btBudget"), lateEl = $("#btLate"), unitSeg = $("#btUnit");
  const capEls = { capMin: $("#btCapMin"), capMax: $("#btCapMax") };
  const condKeys = Core.CONDS.flatMap(({ k }) => [`${k}Min`, `${k}Max`]);
  $("#btConds").innerHTML = Core.CONDS.map((c) => `<div class="iv-cond"><span class="iv-cond-n">${c.name}</span>${[["Min", "以上", "下限"], ["Max", "以下", "上限"]].map(([s, t, w]) => `<span class="iv-input"><input type="number" id="bt_${c.k}${s}" inputmode="text" step="any" placeholder="不限" aria-label="${c.name}${w}"><span class="iv-unit">${c.unit}${t}</span></span>`).join("")}</div>`).join("");
  let condShown = false;
  const condEls = Object.fromEntries(condKeys.map((k) => [k, $(`#bt_${k}`)]));
  const mktEls = [...root.querySelectorAll("#btMkt input[value]")], mktAll = $("#btMktAll");
  const pickedMarkets = () => Core.marketSet(mktEls.filter((x) => x.checked).map((x) => x.value).join(""));
  let lastDay = "";
  const shift = (iso, years) => {
    const d = new Date(`${iso}T00:00:00Z`);
    d.setUTCFullYear(d.getUTCFullYear() - years);
    return d.toISOString().slice(0, 10);
  };
  function paintForm() {
    const b = cfg();
    if (document.activeElement !== startEl) startEl.value = b.start || (lastDay ? shift(lastDay, 3) : "");
    if (document.activeElement !== endEl) endEl.value = b.end || lastDay;
    if (document.activeElement !== budgetEl) budgetEl.value = b.budget;
    lateEl.checked = b.late;
    for (const k in capEls) if (document.activeElement !== capEls[k]) capEls[k].value = b[k] || "";
    for (const k of condKeys) if (document.activeElement !== condEls[k]) condEls[k].value = b[k];
    const used = Core.CONDS.filter((c) => b[`${c.k}Min`] !== "" || b[`${c.k}Max`] !== "").length;
    $("#btCondHead").textContent = used ? `營收與財報條件（用了 ${used} 項）` : "營收與財報條件：股價營收比、本益比、年增率、合約負債";
    if (used && !condShown) { condShown = true; $("#btCondBox").open = true; } // 設過條件就先展開，免得忘了有條件
    for (const x of mktEls) x.checked = b.markets.includes(x.value);
    mktAll.checked = b.markets === "loe";
    mktAll.indeterminate = b.markets !== "" && b.markets !== "loe";
    unitSeg.querySelectorAll("button").forEach((x, i) => {
      const on = Number(x.dataset.unit) === b.unit;
      x.setAttribute("aria-pressed", String(on));
      if (on) unitSeg.style.setProperty("--i", i);
    });
    for (const el of [startEl, endEl]) { el.min = FIRST_DAY; el.max = lastDay; }
    $("#btRun").disabled = !b.codes.length || running;
  }
  startEl.addEventListener("change", () => set((b) => { b.start = startEl.value; }));
  endEl.addEventListener("change", () => set((b) => { b.end = endEl.value === lastDay ? "" : endEl.value; })); // 空的＝一直用最新一天
  budgetEl.addEventListener("change", () => { const v = Math.floor(Number(budgetEl.value)); if (v > 0 && v <= 1e10) set((b) => { b.budget = v; }); budgetEl.blur(); paintForm(); });
  /** 空的、0 都是不限；填錯的字不收 */
  const capOf = (el) => { const v = Number(el.value); return v > 0 && v < 1e7 ? v : 0; };
  for (const k in capEls) {
    capEls[k].addEventListener("change", () => { set((b) => { b[k] = capOf(capEls[k]); }); });
    capEls[k].addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); capEls[k].blur(); } });
  }
  const condOf = (el) => { const v = el.value.trim(); return v !== "" && Math.abs(Number(v)) < 1e7 ? String(Number(Number(v).toFixed(4))) : ""; };
  for (const k of condKeys) {
    condEls[k].addEventListener("change", () => set((b) => { b[k] = condOf(condEls[k]); }));
    condEls[k].addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); condEls[k].blur(); } });
  }
  for (const x of mktEls) x.addEventListener("change", () => set((b) => { b.markets = pickedMarkets(); }));
  mktAll.addEventListener("change", () => { const all = mktAll.checked; set((b) => { b.markets = all ? "loe" : ""; }); });
  lateEl.addEventListener("change", () => set((b) => { b.late = lateEl.checked; }));
  unitSeg.addEventListener("click", (e) => { const x = e.target.closest("button"); if (x) set((b) => { b.unit = Number(x.dataset.unit); }); });
  $("#btQuick").addEventListener("click", (e) => {
    const x = e.target.closest("button");
    if (!x || !lastDay) return;
    const y = x.dataset.y;
    set((b) => { b.end = ""; b.start = y === "ytd" ? `${lastDay.slice(0, 4)}-01-01` : shift(lastDay, Number(y)); });
  });
  UI.mountCost($("#btCost"));

  // ---------------------------------------------------------------- 記住上次的回測
  // 存的是「上次用哪些名單和設定算的」，不存算好的數字：回來時照著重算一次，賣出日選最新一天的就會用到最新的收盤價。
  // 跟名單放在同一組資料，登入時一起同步到帳號、登出時一起清掉。
  let running = false, result = null, page = "";
  let turn = 0;   // 每次開始計算加一；較早開始的看到不同就放棄
  let shown = ""; // 畫面上（或正在算）的是哪一次
  const SPEC = ["codes", "start", "end", "budget", "unit", "late", "capMin", "capMax", "markets", ...condKeys];
  const pack = (b, cost, away) => JSON.stringify({ b: Object.fromEntries(SPEC.map((k) => [k, b[k]])), cost: { feeRate: cost.feeRate, minFee: cost.minFee, taxRate: cost.taxRate }, away });
  function unpack(text) {
    try {
      const x = JSON.parse(text), d = Store.clean({ v: 1, settings: x.cost, backtest: x.b });
      return d.backtest.codes.length && d.backtest.start ? { b: d.backtest, cost: d.settings, away: (Array.isArray(x.away) ? x.away : []).map(String) } : null;
    } catch (_) { return null; }
  }
  /** 結果被手動調整過（移除個股、拿掉線）：記住的那份跟著改 */
  const remember = (f) => set((b) => {
    if (f) f(b);
    result.spec.codes = result.b.codes;
    shown = b.ran = pack(result.spec, result.cost, [...result.away]);
  });
  /** 記住的和畫面上的不同（剛打開、剛登入或登出、別台裝置算過）：換成記住的那次 */
  function restore() {
    const text = cfg().ran;
    if (page !== "backtest" || text === shown) return;
    shown = text;
    turn++;
    running = false;
    result = null;
    $("#btResult").hidden = true;
    $("#btAgain").hidden = true;
    status("");
    if (unpack(text)) compute(text, false);
    paintForm();
  }
  /** 結果出來後又改了名單或設定：說清楚下面是改之前的 */
  function paintStale() {
    if (!result || $("#btResult").hidden) return;
    const b = cfg(), now = pack({ ...b, start: b.start || startEl.value }, Store.get().settings, []);
    status(now === pack(result.spec, result.cost, []) ? "" : "名單或設定改過了，下面是改之前的結果。按「開始回測」更新。");
  }
  $("#btAgain").addEventListener("click", (e) => { if (e.target.closest("button")) $("#btResult").scrollIntoView({ block: "start", behavior: "smooth" }); });

  // ---------------------------------------------------------------- 執行
  const status = (t) => { $("#btStatus").textContent = t; };

  const condsOf = (b) => Core.CONDS.map((c) => ({ ...c, min: b[`${c.k}Min`], max: b[`${c.k}Max`] })).filter((c) => c.min !== "" || c.max !== "");

  async function pool(items, size, work) {
    let i = 0;
    await Promise.all(Array.from({ length: Math.min(size, items.length) }, async () => {
      while (i < items.length) { const k = i++; await work(items[k], k); }
    }));
  }

  /** 按「開始回測」：檢查設定，記下來，開始算 */
  function run() {
    if (running) return;
    const b = { ...cfg(), start: startEl.value, end: endEl.value, capMin: capOf(capEls.capMin), capMax: capOf(capEls.capMax), markets: pickedMarkets(), ...Object.fromEntries(condKeys.map((k) => [k, condOf(condEls[k])])) };
    if (!b.start || !b.end) { status("請先選買進日和賣出日。"); return; }
    if (b.start < FIRST_DAY) { status(`股利資料從 ${FIRST_DAY.slice(0, 4)} 年開始才有，買進日請選 ${FIRST_DAY} 以後。`); return; }
    if (b.start >= b.end) { status("買進日要比賣出日早。"); return; }
    if (b.capMin > 0 && b.capMax > 0 && b.capMin > b.capMax) { status("市值條件的「以上」要比「以下」小。"); return; }
    const conds = condsOf(b);
    const swapped = conds.find((c) => c.min !== "" && c.max !== "" && Number(c.min) > Number(c.max));
    if (swapped) { status(`${swapped.name}的「以上」要比「以下」小。`); return; }
    if (!b.markets) { status("請至少勾選一個市場。"); return; }
    const away = [...(result ? result.away : [])].filter((k) => !/^\d/.test(k)); // 平均和大盤的線拿掉過就繼續不畫
    shown = pack({ ...b, end: b.end === lastDay ? "" : b.end }, Store.get().settings, away); // 賣出日空的＝一直用最新一天
    set((x) => { x.start = b.start; x.ran = shown; });
    compute(shown, true);
  }

  /** 照記下來的名單和設定算出結果。pressed：剛按按鈕；不是的話就是把上次的結果帶回來，不捲動畫面 */
  async function compute(text, pressed) {
    const mine = ++turn, old = () => mine !== turn;
    const say = (t) => { if (!old()) status(t); };
    const spec = unpack(text), cost = spec.cost;
    running = pressed;
    paintForm();
    say(pressed ? "讀取資料中…" : "");
    $("#btResult").hidden = true;
    $("#btAgain").hidden = pressed;
    $("#btAgain").textContent = "正在帶回上次的回測結果…";
    try {
      if (!lastDay) lastDay = (await window.KLine.index()).asOf;
      const b = { ...spec.b, end: spec.b.end || lastDay };
      const limited = b.capMin > 0 || b.capMax > 0, conds = condsOf(b);
      const [kidx, didx, evOf, sharesOf, taiex] = await Promise.all([window.KLine.index(), Data.divIndex(), Data.events(b.start),
        Data.shares().catch((e) => { if (limited) throw e; return () => null; }), Data.taiex().catch((e) => { console.error(e); return null; })]); // 沒設條件時，股數讀不到只是少一欄市值
      if (b.codes.length > MAX_FULL && b.start < `${kidx.years[0]}-01-01`) {
        say(`名單有 ${int(b.codes.length)} 檔。買進日在 ${kidx.years[0]} 年以前時一次最多 ${MAX_FULL} 檔，請先到首頁縮小搜尋範圍，或把買進日改到今年。`);
        return;
      }
      const facts = await Data.conditions(taiex ? taiex.d : []).catch((e) => { if (conds.length) throw e; return null; });
      const early = conds.map((c) => ({ ...c, day: Core.publicFrom(Core.dueOf(facts.from[c.k], "l"), taiex ? taiex.d : []) })).filter((c) => b.start < c.day).sort((x, y) => (x.day < y.day ? 1 : -1))[0];
      if (early) { say(`${early.name}的資料從 ${early.day} 起才查得到，買進日請選那天以後，或把這個條件清空。`); return; }
      const ok = [], out = [], failed = [], off = [];
      let done = 0;
      await pool(b.codes, 10, async (code) => {
        if (old()) return;
        try {
          const { rows, splits } = await Data.closes(code, b.start);
          const ev = evOf(code, splits);
          const r = Core.backtest(rows, ev, { start: b.start, end: b.end, budget: b.budget, unit: b.unit, cost, late: b.late });
          r.code = code; r.name = nameOf(code);
          if (r.buyDate) {
            const row = rows.find((x) => x.d === r.buyDate), n = sharesOf(code, r.buyDate, row.m);
            r.market = row.m;
            if (!b.markets.includes(row.m)) { r.offBy = "market"; off.push(r); return; }
            r.cap = n ? n * row.c : null;
            if (limited && r.cap == null) { out.push({ ok: false, why: "nocap", code, name: r.name, buyDate: r.buyDate }); return; }
            if (limited && !Core.capFits(r.cap, b.capMin, b.capMax)) { r.offBy = "cap"; off.push(r); return; }
            const x = facts && await facts(code, r.buyDate, row.m);
            if (x) r.at = { ...x, v: Core.condValues(r.cap, x.r, x.f) };
            const none = conds.find((c) => r.at.v[c.k].none);
            if (none) { out.push({ ok: false, why: "nodata", text: `${none.name}：${r.at.v[none.k].none}`, code, name: r.name }); return; }
            r.miss = conds.find((c) => r.at.v[c.k].why || !Core.inRange(r.at.v[c.k].v, c.min, c.max));
            if (r.miss) { r.offBy = "cond"; off.push(r); return; }
          }
          const jumps = r.ok ? Core.breaks(rows, ev, r.buyDate, r.sellDate, didx.redFrom) : [];
          const bad = jumps.find((j) => j.bad);
          if (bad) out.push({ ok: false, why: bad.kind, j: bad, code, name: r.name }); // 股數變動查不到，報酬不能信，不參加排名
          else if (r.ok) {
            r.rows = rows; r.ev = ev; r.jumps = jumps;
            r.gaps = missing(didx, rows, r);
            r.doubt = ((didx.doubt || {})[code] || []).filter(([d]) => d > r.buyDate && d <= r.sellDate);
            ok.push(r);
          } else out.push(r);
        } catch (err) { console.error(code, err); failed.push({ code, name: nameOf(code), why: "load" }); }
        finally { if (++done % 5 === 0 || done === b.codes.length) say(`計算中… ${done} / ${b.codes.length} 檔`); }
      });
      if (old()) return;
      result = { b, spec: spec.b, conds, cost, taiex, hide: new Set(["t"]), away: new Set(spec.away), ok, off, out: [...out, ...failed], gone: [], tint: new Map(), sort: { k: "total", dir: -1 }, open: null, shown: 100 };
      status("");
      $("#btResult").hidden = false; // 先顯示再畫：藏著的時候量不到寬度，走勢圖會畫不出來
      paintResult();
      if (pressed) $("#btResult").scrollIntoView({ block: "start", behavior: "smooth" });
      else $("#btAgain").innerHTML = '上次的回測結果已經帶回來了。<button type="button" class="iv-link">看結果</button>';
      paintStale();
    } catch (err) {
      console.error(err);
      say("資料讀取失敗，請檢查網路後再按一次。");
    } finally {
      if (!old()) {
        running = false;
        if ($("#btResult").hidden) $("#btAgain").hidden = true;
        paintForm();
      }
    }
  }
  $("#btForm").addEventListener("submit", (e) => { e.preventDefault(); run(); });

  /** 持有期間落在查不到股利的市場與年份 */
  function missing(didx, rows, r) {
    const out = [];
    for (const [m, from, to] of didx.missing || []) {
      if (r.sellDate < from || r.buyDate > to) continue;
      const a = r.buyDate > from ? r.buyDate : from, z = r.sellDate < to ? r.sellDate : to;
      if (rows.some((x) => x.m === m && x.d >= a && x.d <= z)) out.push([a, z]);
    }
    return out;
  }

  // ---------------------------------------------------------------- 結果
  const WHY = {
    none: () => "沒有這檔的價格資料",
    nocap: (r) => `查不到 ${r.buyDate} 當時的發行股數，算不出市值，沒辦法判斷符不符合條件`,
    nodata: (r) => r.text,
    load: () => "資料讀取失敗，請再按一次開始回測",
    ended: (r) => `買進日之後沒有成交，最後一次成交是 ${r.last}`,
    early: (r) => `買進日還沒有價格，站上最早是 ${r.first}`,
    halt: (r) => `買進日前後停止買賣，${r.first} 才恢復成交`,
    short: (r) => `期間內只有 ${r.first} 一天有成交，算不出報酬`,
    budget: (r) => `每檔的金額買不到 1 ${result.b.unit === 1000 ? "張" : "股"}（${r.buyDate} 收盤 ${px(r.price)} 元）`,
    gone: (r) => `${r.j.last} 到 ${r.j.d} 有 ${(r.j.gap / 365).toFixed(1)} 年沒有交易，中間的股本變動查不到，報酬算不準`,
    red: (r) => `${r.j.d} 恢復買賣時股價從 ${px(r.j.before)} 變成 ${px(r.j.after)}，像是減資換發新股，但查不到換發比例，報酬算不準`,
    jump: (r) => `${r.j.d} 股價從 ${px(r.j.before)} 變成 ${px(r.j.after)}，遠超過漲跌幅限制，查不到原因，報酬算不準`,
  };
  const OFF_ORDER = ["market", "cap", "cond"];
  const SORTS = { name: (r) => r.code, total: (r) => r.total, ret: (r) => r.ret, price: (r) => r.price, cash: (r) => r.cash, cap: (r) => r.cap ?? -1, buyDate: (r) => r.buyDate, sellDate: (r) => r.sellDate };

  const yi = (v) => `${(v / 1e8).toLocaleString("en-US", { maximumFractionDigits: v < 1e10 ? 1 : 0, minimumFractionDigits: v < 1e10 ? 1 : 0 })} 億`;
  const capText = (b) => [b.capMin > 0 ? `${b.capMin.toLocaleString("en-US")} 億以上` : "", b.capMax > 0 ? `${b.capMax.toLocaleString("en-US")} 億以下` : ""].filter(Boolean).join("、");

  const condNum = (c, v) => (c.unit === "%" ? pctText(v) : `${v.toLocaleString("en-US", { maximumFractionDigits: 2 })} 倍`);
  const pctText = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%`;
  const condText = (c) => `${c.name} ${[c.min !== "" ? `${c.min.replace("-", "−")}${c.unit === "%" ? "% " : ` ${c.unit}`}以上` : "", c.max !== "" ? `${c.max.replace("-", "−")}${c.unit === "%" ? "% " : ` ${c.unit}`}以下` : ""].filter(Boolean).join("、")}`;
  const condCell = (r, k) => { const c = Core.CONDS.find((x) => x.k === k), x = r.at && r.at.v[k]; return x && x.v != null ? condNum(c, x.v) : "—"; };
  const condSort = (k) => (r) => (r.at && r.at.v[k].v != null ? r.at.v[k].v : -Infinity);
  const periodText = (p) => (p[4] === "-" ? `${p.slice(0, 4)} 年 ${Number(p.slice(5))} 月營收` : `${p.slice(0, 4)} 年${p[5] === "4" ? "全年" : `第 ${p[5]} 季`}財報`);
  /** 這次用了哪些條件；三個市場都選就不提市場 */
  const ruleText = (b) => [b.markets !== "loe" ? `買進日在${Core.marketText(b.markets)}` : "", capText(b) ? `市值 ${capText(b)}` : "", ...result.conds.map(condText)].filter(Boolean).join("，");

  function paintResult() {
    const { ok, out, off, gone, b } = result;
    const best = [...ok].sort((x, y) => y.total - x.total);
    const sum = (f) => ok.reduce((a, r) => a + f(r), 0);
    const cost = sum((r) => r.paid + r.buyFee), total = sum((r) => r.total), win = ok.filter((r) => r.total > 0).length;
    $("#btNone").hidden = ok.length > 0;
    $("#btNone").textContent = gone.length ? "買進的個股都移除了，可以在下面加回來。" : off.length && !out.length ? `名單裡沒有一檔符合條件：${ruleText(b)}。` : "名單裡沒有一檔算得出來，原因列在下面。";
    $("#btHas").hidden = !ok.length;
    if (ok.length) {
      const top = best[0];
      $("#btTop").innerHTML = top.total > 0
        ? `賺最多的是 <button type="button" class="iv-link" data-open="${esc(top.code)}">${esc(top.name)}（${esc(top.code)}）</button>，賺 ${signed(top.total)} 元，報酬率 ${pct(top.ret)}`
        : `這段期間沒有一檔賺錢，賠最少的是 <button type="button" class="iv-link" data-open="${esc(top.code)}">${esc(top.name)}（${esc(top.code)}）</button>，${signed(top.total)} 元，報酬率 ${pct(top.ret)}`;
      const count = {};
      for (const r of ok) count[r.buyDate] = (count[r.buyDate] || 0) + 1;
      const usual = Object.entries(count).sort((x, y) => y[1] - x[1])[0][0];
      const end = ok.map((r) => r.sellDate).sort().pop();
      $("#btDates").textContent = `多數個股實際在 ${usual} 收盤買進${usual !== b.start ? `（${b.start} 沒有開市）` : ""}，用 ${end} 收盤計算賣出${end !== b.end ? `（${b.end} 沒有開市）` : ""}。日期不同的個股，表格裡會標出來。`
        + (ruleText(b) ? `條件：${ruleText(b)}。名單 ${int(b.codes.length)} 檔中買進 ${int(ok.length)} 檔。` : "");
      result.usual = usual; result.end = end;
      const kpi = (k, v, s = "") => `<div><div class="k">${k}</div><div class="v">${v}</div>${s ? `<div class="s">${s}</div>` : ""}</div>`;
      $("#btKpi").innerHTML = kpi("全部投入", money(cost), `${int(ok.length)} 檔，含買進手續費`) + kpi("價差", signed(sum((r) => r.price))) + kpi("股息", signed(sum((r) => r.cash)))
        + kpi("手續費與證交稅", money(sum((r) => r.fees))) + kpi("合計損益", signed(total), pct(total / cost * 100)) + kpi("賺錢的檔數", `${win} / ${ok.length}`);
      const flagged = ok.filter((r) => r.jumps.length || r.gaps.length || r.doubt.length).length;
      $("#btFlag").hidden = !flagged;
      $("#btFlag").textContent = `有 ${flagged} 檔標了「待確認」：持有期間有查不到或對不上的股利、減資，報酬可能不準。點開該列看原因。`;
      paintRows();
      paintChart(best, total / cost * 100);
      paintVs(total / cost * 100);
    }
    $("#btGoneBox").hidden = !gone.length;
    $("#btGoneHead").textContent = `手動移除的 ${int(gone.length)} 檔`;
    $("#btGone").innerHTML = gone.map(({ r }) => `<li><b>${esc(r.code)} ${esc(r.name)}</b><span>${pct(r.ret)}</span><button type="button" class="iv-link" data-back="${esc(r.code)}" aria-label="加回 ${esc(r.name)}">加回</button></li>`).join("");
    $("#btCapBox").hidden = !off.length;
    const kinds = [["market", () => "市場"], ["cap", () => "市值"], ["cond", (r) => r.miss.name]].flatMap(([k, f]) => off.filter((r) => r.offBy === k).map(f)).filter((t, i, a) => a.indexOf(t) === i);
    $("#btCapHead").textContent = `${kinds.length > 2 ? "條件" : kinds.join("或")}不符合、沒有買進的 ${int(off.length)} 檔`;
    $("#btCapOut").innerHTML = [...off].sort((x, y) => OFF_ORDER.indexOf(x.offBy) - OFF_ORDER.indexOf(y.offBy) || (x.miss && y.miss ? Core.CONDS.findIndex((c) => c.k === x.miss.k) - Core.CONDS.findIndex((c) => c.k === y.miss.k) : 0) || (y.cap || 0) - (x.cap || 0)).map((r) => `<li><b>${esc(r.code)} ${esc(r.name)}</b><span>${r.buyDate} ${r.offBy === "market" ? `在${Core.MARKETS[r.market]}` : r.offBy === "cap" ? `市值 ${yi(r.cap)}` : r.at.v[r.miss.k].why ? esc(r.at.v[r.miss.k].why) : `${r.miss.name} ${condNum(r.miss, r.at.v[r.miss.k].v)}`}</span></li>`).join("");
    $("#btOutBox").hidden = !out.length;
    $("#btOutHead").textContent = `沒有算進去的 ${out.length} 檔`;
    $("#btOut").innerHTML = out.map((r) => `<li><b>${esc(r.code)} ${esc(r.name)}</b><span>${esc(WHY[r.why](r))}</span></li>`).join("");
  }

  /** 大盤比較：用含股息的指數比，因為名單的報酬也算了股息 */
  function paintVs(mine) {
    const x = result.vs, el = $("#btVs");
    el.hidden = !x;
    if (!x) return;
    const gap = mine - x.t, w = Math.abs(gap).toFixed(2);
    el.innerHTML = `<strong>${gap >= 0.005 ? `贏大盤 ${w} 個百分點` : gap <= -0.005 ? `輸大盤 ${w} 個百分點` : "和大盤一樣"}</strong>。名單全部平均 ${pct(mine)}，同一段期間加權指數含股息 ${pct(x.t)}，不含股息 ${pct(x.p)}。`;
  }

  function paintRows() {
    const { ok, sort } = result;
    const f = SORTS[sort.k] || condSort(sort.k);
    const rank = new Map([...ok].sort((a, b) => b.total - a.total).map((r, i) => [r.code, i + 1]));
    const rows = [...ok].sort((a, b) => { const x = f(a), y = f(b); return (x < y ? -1 : x > y ? 1 : 0) * sort.dir || rank.get(a.code) - rank.get(b.code); });
    const H = [["", '<span class="sr-only">移除</span>'], ["", "名次"], ["name", "個股"], ["total", "合計損益"], ["ret", "報酬率"], ["price", "價差"], ["cash", "股息"], ["", "費用"], ["cap", "買進時市值"], ...result.conds.map((c) => [c.k, c.name]), ["buyDate", "買進"], ["sellDate", "賣出"], ["", "股數"]];
    $("#btHead").innerHTML = H.map(([k, t]) => (k ? `<th scope="col" aria-sort="${sort.k === k ? (sort.dir > 0 ? "ascending" : "descending") : "none"}"><button type="button" data-sort="${k}">${t}${sort.k === k ? (sort.dir > 0 ? " ↑" : " ↓") : ""}</button></th>` : `<th scope="col">${t}</th>`)).join("");
    const sel = $("#btSort");
    sel.querySelectorAll("[data-cond]").forEach((o) => o.remove());
    sel.insertAdjacentHTML("beforeend", result.conds.map((c) => `<option data-cond value="${c.k}:-1">${c.name} 高到低</option><option data-cond value="${c.k}:1">${c.name} 低到高</option>`).join(""));
    sel.value = `${sort.k}:${sort.dir}`;
    $("#btBody").innerHTML = rows.slice(0, result.shown).map((r) => {
      const flag = r.jumps.length || r.gaps.length || r.doubt.length ? ' <span class="iv-flag">待確認</span>' : "";
      const open = result.open === r.code;
      const main = `<tr class="iv-row${open ? " is-open" : ""}" data-row="${esc(r.code)}">
        <td data-t="移除"><button type="button" class="iv-x" data-drop="${esc(r.code)}" aria-label="移除 ${esc(r.name)}" title="移除這檔，其他的重算">×</button></td>
        <td data-t="名次">${rank.get(r.code)}</td>
        <td data-t="個股"><button type="button" class="iv-name" data-more="${esc(r.code)}" aria-expanded="${open}"><b>${esc(r.name)}</b><span>${esc(r.code)}</span></button>${flag}</td>
        <td data-t="合計損益">${signed(r.total)}</td><td data-t="報酬率">${pct(r.ret)}</td>
        <td data-t="價差">${signed(r.price)}</td><td data-t="股息">${signed(r.cash)}</td><td data-t="費用">${money(r.fees)}</td><td data-t="買進時市值">${r.cap == null ? "—" : yi(r.cap)}<small>${Core.MARKETS[r.market]}</small></td>${result.conds.map((c, i) => `<td data-t="${c.name}"${i % 3 ? "" : ' class="is-first"'}>${condCell(r, c.k)}</td>`).join("")}
        <td data-t="買進">${px(r.buyPrice)}<small${r.buyDate !== result.usual ? ' class="is-diff"' : ""}>${r.buyDate}</small></td>
        <td data-t="賣出">${px(r.sellPrice)}<small${r.sellDate !== result.end ? ' class="is-diff"' : ""}>${r.sellDate}</small></td>
        <td data-t="股數">${int(r.shares0)}${r.shares !== r.shares0 ? `<small>賣出時 ${int(r.shares)}</small>` : ""}</td></tr>`;
      return main + (open ? `<tr class="iv-detail"><td colspan="${H.length}">${detail(r)}</td></tr>` : "");
    }).join("");
    $("#btMore").hidden = rows.length <= result.shown;
  }

  /** 手動調整：從結果和名單一起拿掉（或加回），排名、平均、走勢圖和大盤比較都重算。不用重新下載 */
  function repaint(work) {
    const body = $("#btBody"), y = body.getBoundingClientRect().top;
    work();
    paintResult();
    if (result.ok.length && y) window.scrollBy({ top: body.getBoundingClientRect().top - y, behavior: "instant" }); // 上面的名單會變矮，讓表格留在原地
  }
  function drop(code) {
    const at = result.ok.findIndex((r) => r.code === code);
    if (at < 0) return;
    const order = [...root.querySelectorAll("[data-drop]")].map((x) => x.dataset.drop), next = order[order.indexOf(code) + 1] || order[order.indexOf(code) - 1];
    repaint(() => {
      const [r] = result.ok.splice(at, 1);
      result.gone.unshift({ r, at: result.b.codes.indexOf(code) });
      result.b.codes = result.b.codes.filter((c) => c !== code);
      if (result.open === code) result.open = null;
      remember((b) => { b.codes = b.codes.filter((c) => c !== code); });
    });
    UI.toast(`已移除 ${nameOf(code)}，其他的重算好了`);
    (next ? root.querySelector(`[data-drop="${next}"]`) : root.querySelector("#btGoneHead"))?.focus({ preventScroll: true });
  }
  function back(code) {
    const i = result.gone.findIndex((x) => x.r.code === code);
    if (i < 0) return;
    const put = (list, at) => { const a = list.filter((c) => c !== code); a.splice(at, 0, code); return a; };
    repaint(() => {
      const [{ r, at }] = result.gone.splice(i, 1);
      result.ok.push(r);
      result.b.codes = put(result.b.codes, at);
      remember((b) => { if (!b.codes.includes(code)) b.codes = put(b.codes, at); });
    });
    UI.toast(`已加回 ${nameOf(code)}`);
    root.querySelector(`[data-drop="${code}"]`)?.focus({ preventScroll: true });
  }

  /** 買進當時的估值與成長，附上用的是哪一期 */
  function atBuy(r) {
    if (!r.at) return "";
    return `<p class="iv-line">買進時：${Core.CONDS.map((c) => { const x = r.at.v[c.k]; return `${c.name} ${x.v != null ? condNum(c, x.v) : `—（${esc(x.why || x.none)}）`}`; }).join("；")}。用 ${periodText(r.at.rev)}和 ${periodText(r.at.fin)}，都是買進日已經公布的。</p>`;
  }

  /** 展開一檔：買進到賣出的每一步，可以照著驗算 */
  function detail(r) {
    const f = (n, d = 4) => Number(n.toFixed(d)).toLocaleString("en-US", { maximumFractionDigits: d });
    const li = [`<li><time>${r.buyDate}</time>買進 ${int(r.shares0)} 股 × ${px(r.buyPrice)} ＝ ${money(r.paid)} 元，手續費 ${money(r.buyFee)} 元</li>`];
    for (const e of r.log) {
      const p = [];
      if (e.cash) p.push(`除息，每股 ${f(e.cash, 8)} 元 × ${int(e.before)} 股 ＝ 股息 ${money(e.got)} 元`);
      if (e.stk) p.push(`除權，每股配 ${f(e.stk, 6)} 股`);
      if (e.ratio) p.push(`減資，每 1,000 股換 ${f(e.ratio * 1000)} 股${e.refund ? `，退回 ${money(e.refund)} 元` : ""}`);
      if (e.split) p.push(`面額變更，1 股換 ${f(e.split)} 股`);
      if (e.after !== e.before) p.push(`股數變成 ${int(e.after)} 股`);
      if (e.odd >= 0.5) p.push(`不足 1 股折現 ${money(e.odd)} 元`);
      li.push(`<li><time>${e.d}</time>${p.join("；")}</li>`);
    }
    li.push(`<li><time>${r.sellDate}</time>賣出 ${int(r.shares)} 股 × ${px(r.sellPrice)} ＝ ${money(r.gross)} 元，手續費 ${money(r.sellFee)} 元、證交稅 ${money(r.tax)} 元</li>`);
    const warn = [
      ...r.gaps.map(([a, z]) => `${a} 到 ${z} 查不到股利資料，這段期間的股息沒有算進去。`),
      ...r.doubt.map(([d, note]) => `${d}：${note}`),
      ...r.jumps.map((j) => `${j.d} 股價從 ${px(j.before)} 變成 ${px(j.after)}，變動很大，沒有對應的除權息或減資紀錄。可能是正常漲跌，也可能是有查不到的股本變動。`),
    ];
    return `${warn.length ? `<ul class="iv-warns">${warn.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}<ol class="iv-steps">${li.join("")}</ol>${atBuy(r)}
      <p class="iv-line">價差 ${signed(r.price)} ＋ 股息 ${signed(r.cash)} － 費用 ${money(r.fees)} ＝ ${signed(r.total)} 元 <button type="button" class="iv-link" data-open="${esc(r.code)}">看個股詳細頁</button></p>`;
  }

  root.addEventListener("click", (e) => {
    const t = e.target.closest("button");
    if (t?.dataset.open) { App.openStock(t.dataset.open); return; }
    if (t?.dataset.drop) { drop(t.dataset.drop); return; }
    if (t?.dataset.back) { back(t.dataset.back); return; }
    if (t?.dataset.sort) {
      const k = t.dataset.sort, s = result.sort;
      result.sort = { k, dir: s.k === k ? -s.dir : k === "name" ? 1 : -1 };
      paintRows();
      root.querySelector(`[data-sort="${k}"]`)?.focus();
      return;
    }
    const row = e.target.closest("tr[data-row]");
    if (row) {
      const code = row.dataset.row;
      result.open = result.open === code ? null : code;
      paintRows();
      if (t) root.querySelector(`[data-more="${code}"]`)?.focus();
    }
  });
  $("#btSort").addEventListener("change", (e) => { const [k, dir] = e.target.value.split(":"); result.sort = { k, dir: Number(dir) }; paintRows(); });
  $("#btMore").addEventListener("click", () => { result.shown += 200; paintRows(); });

  // ---------------------------------------------------------------- 走勢圖
  const COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)"];
  function paintChart(best, mine) {
    const { ok } = result;
    const days = [...new Set(ok.flatMap((r) => r.rows.slice(r.i, r.j + 1).map((x) => x.d)))].sort();
    const step = Math.max(1, Math.ceil(days.length / 320));
    const pick = days.filter((_, i) => i % step === 0 || i === days.length - 1);
    const line = (r) => Core.valueLine(r.rows, r.ev, r, pick);
    const all = new Array(pick.length).fill(0);
    let cost = 0;
    for (const r of ok) {
      const c = r.paid + r.buyFee;
      cost += c;
      line(r).forEach((v, i) => { all[i] += v == null ? c : v; }); // 還沒買進前算現金
    }
    const ret = (v) => (x) => (x == null ? null : (x / v - 1) * 100);
    const series = ok.length > 1 ? [{ k: "all", name: "全部平均", ret: mine, color: "var(--color-ink)", v: all.map(ret(cost)) }] : [];
    // 大盤：每檔的投入金額在同樣的買賣日改買指數。名單用實線，指數一條虛線、一條點線
    const ix = result.taiex, lots = ok.map((r) => ({ buyDate: r.buyDate, sellDate: r.sellDate, cost: r.paid + r.buyFee }));
    result.vs = null;
    const p = ix && Core.indexLine(ix.d, ix.p, lots, pick), t = ix && Core.indexLine(ix.d, ix.t, lots, pick);
    if (p && t) {
      const end = (v) => ret(cost)(v[v.length - 1]);
      result.vs = { p: end(p), t: end(t) };
      series.push({ k: "p", name: "加權指數", ret: result.vs.p, color: "var(--color-muted)", dash: "is-dash", v: p.map(ret(cost)) },
        { k: "t", name: "加權指數含股息", ret: result.vs.t, color: "var(--color-muted)", dash: "is-dot", v: t.map(ret(cost)) });
    }
    // 移除個股後，還在前三名的線不換顏色
    const top = best.slice(0, 3), keep = result.tint, tint = new Map(top.filter((r) => keep.has(r.code)).map((r) => [r.code, keep.get(r.code)]));
    for (const r of top) if (!tint.has(r.code)) tint.set(r.code, COLORS.find((c) => ![...tint.values()].includes(c)));
    result.tint = tint;
    top.forEach((r) => { series.push({ k: r.code, name: r.name, ret: r.ret, color: tint.get(r.code), v: line(r).map(ret(r.paid + r.buyFee)) }); });
    result.chart = { days: pick, series };
    paintLegend();
    drawChart();
  }
  /** 圖例也是開關：漲太多的那檔會把其他線壓扁，關掉它刻度就會重算 */
  function paintLegend() {
    const { hide, away, chart } = result;
    if (chart.series.every((s) => away.has(s.k))) away.clear(); // 個股移除後剩下的線剛好都拿掉過，就全部放回來
    const on = chart.series.filter((s) => !away.has(s.k)), off = chart.series.filter((s) => away.has(s.k));
    if (on.every((s) => hide.has(s.k))) hide.delete(on[0].k); // 至少留一條看得到
    $("#btLegend").innerHTML = on.map((s) => `<span class="iv-lg${hide.has(s.k) ? " is-off" : ""}"><button type="button" data-line="${esc(s.k)}" aria-pressed="${!hide.has(s.k)}"><i class="${s.dash || ""}" style="color:${s.color}"></i>${esc(s.name)} <b>${pct(s.ret)}</b></button>${on.length > 1 ? `<button type="button" class="iv-lg-x" data-away="${esc(s.k)}" aria-label="從圖上拿掉 ${esc(s.name)}" title="從圖上拿掉這條線">×</button>` : ""}</span>`).join("")
      + (off.length ? `<select id="btLineBack" aria-label="把拿掉的線加回來"><option value="">加回拿掉的線（${off.length}）</option>${off.map((s) => `<option value="${esc(s.k)}">${esc(s.name)}</option>`).join("")}${off.length > 1 ? '<option value="*">全部加回</option>' : ""}</select>` : "");
  }
  function redrawLines() {
    paintLegend();
    tip.hidden = true;
    drawChart();
  }
  $("#btLegend").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const { hide, away, chart } = result, k = b.dataset.line, gone = b.dataset.away;
    if (gone) { // 只動這張圖：不影響平均、排名和名單
      const on = chart.series.filter((s) => !away.has(s.k)).map((s) => s.k), i = on.indexOf(gone);
      away.add(gone);
      redrawLines();
      remember();
      $("#btLegend").querySelector(`[data-line="${CSS.escape(on[i + 1] || on[i - 1])}"]`)?.focus({ preventScroll: true });
      return;
    }
    if (hide.has(k)) hide.delete(k);
    else if (chart.series.filter((s) => !hide.has(s.k) && !away.has(s.k)).length > 1) hide.add(k); // 至少留一條
    redrawLines();
    $("#btLegend").querySelector(`[data-line="${CSS.escape(k)}"]`)?.focus();
  });
  $("#btLegend").addEventListener("change", (e) => {
    if (e.target.id !== "btLineBack" || !e.target.value) return;
    const v = e.target.value, { hide, away } = result;
    for (const k of v === "*" ? [...away] : [v]) { away.delete(k); hide.delete(k); }
    redrawLines();
    remember();
    if (v !== "*") $("#btLegend").querySelector(`[data-line="${CSS.escape(v)}"]`)?.focus({ preventScroll: true });
  });
  const box = $("#btChart"), tip = $("#btTip");
  let drawn = 0; // 目前這張圖是照多寬畫的，0 是還沒畫（畫面藏著）
  function drawChart() {
    drawn = result && result.chart ? box.clientWidth : 0;
    if (!drawn) return;
    const { days } = result.chart, series = result.chart.series.filter((s) => !result.hide.has(s.k) && !result.away.has(s.k));
    const W = box.clientWidth, H = W < 600 ? 230 : 300, M = { t: 12, r: 12, b: 26, l: 56 };
    const vals = series.flatMap((s) => s.v).filter((v) => v != null);
    let lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
    if (hi - lo < 1) { hi += 1; lo -= 1; }
    const raw = (hi - lo) / 5, mag = 10 ** Math.floor(Math.log10(raw)), tick = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw);
    lo = Math.max(-100, Math.floor(lo / tick) * tick); hi = Math.ceil(hi / tick) * tick;
    const X = (i) => M.l + (days.length < 2 ? 0 : i * (W - M.l - M.r) / (days.length - 1));
    const Y = (v) => H - M.b - (v - lo) / (hi - lo) * (H - M.t - M.b);
    let g = "";
    for (let v = Math.ceil(lo / tick - 1e-9) * tick + 0; v <= hi + tick / 2; v += tick) { // 最多賠光，刻度不低於 −100%
      const y = Y(v);
      g += `<line class="${Math.abs(v) < tick / 2 ? "axis" : "gridline"}" x1="${M.l}" x2="${W - M.r}" y1="${y}" y2="${y}"/><text class="tick" x="${M.l - 8}" y="${y + 4}" text-anchor="end">${int(v)}%</text>`;
    }
    const years = new Set(days.map((d) => d.slice(0, 4))).size;
    const every = years > 2 ? Math.ceil(44 / ((W - M.l - M.r) / years)) : 1; // 放不下時固定隔幾年標一次
    let prev = "", lastX = -99;
    days.forEach((d, i) => {
      const k = years > 2 ? d.slice(0, 4) : d.slice(0, 7);
      if (k === prev) return;
      prev = k;
      if (!i && days.length > 30) return;
      if (years > 2 && Number(k) % every) return;
      const x = X(i);
      if (x - lastX < (years > 2 ? 30 : 60) || x > W - 24) return;
      lastX = x;
      g += `<text class="tick" x="${x}" y="${H - 6}" text-anchor="middle">${k}</text>`;
    });
    const path = (v) => { let on = false; return v.map((y, i) => { if (y == null) { on = false; return ""; } const c = on ? "L" : "M"; on = true; return `${c}${X(i).toFixed(1)},${Y(y).toFixed(1)}`; }).join(""); };
    // 全部平均畫在最上面
    for (const s of [...series].reverse()) g += `<path class="line${s.dash ? ` ${s.dash}` : ""}" d="${path(s.v)}" style="stroke:${s.color}"/>`;
    box.innerHTML = `<svg class="chart" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="報酬率走勢：${esc(series.map((s) => s.name).join("、"))}">${g}<line class="crosshair" y1="${M.t}" y2="${H - M.b}" visibility="hidden"/></svg>`;
    const svg = box.querySelector("svg"), cross = svg.querySelector(".crosshair");
    const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
    svg.onpointermove = svg.onpointerdown = (e) => {
      const r = svg.getBoundingClientRect();
      const i = Math.max(0, Math.min(days.length - 1, Math.round((e.clientX - r.left - M.l) / (W - M.l - M.r) * (days.length - 1))));
      cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
      tip.innerHTML = `<div class="tt-h">${days[i]}</div>${series.map((s) => `<div class="tt-r"><span><i class="${s.dash || ""}" style="color:${s.color}"></i>${esc(s.name)}</span><b>${s.v[i] == null ? "還沒買進" : pct(s.v[i])}</b></div>`).join("")}`;
      tip.hidden = false;
      const w = tip.offsetWidth, x = X(i);
      tip.style.left = `${Math.max(0, Math.min(W - w, x + (x > W / 2 ? -w - 12 : 12)))}px`;
      tip.style.top = `${M.t}px`;
    };
    svg.onpointerleave = hide;
  }
  if (window.ResizeObserver) {
    new ResizeObserver(() => { if (box.clientWidth && box.clientWidth !== drawn) { tip.hidden = true; drawChart(); } }).observe(box);
  }

  // ---------------------------------------------------------------- 換頁
  Store.subscribe(() => { paintList(); paintForm(); restore(); paintStale(); });
  App.onPage(async (name) => {
    page = name;
    if (page !== "backtest") return;
    paintList();
    paintForm();
    restore();
    if (!lastDay) {
      try { lastDay = (await window.KLine.index()).asOf; paintForm(); } catch (_) { status("價格資料讀取失敗，請重新整理。"); }
    }
  });
})();
