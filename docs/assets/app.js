/* 台股估值追蹤 — 前端 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const MARKETS = ["listed", "otc", "esb"];
  const LABEL = { listed: "上市", otc: "上櫃", esb: "興櫃" };
  const SERIES = { listed: "var(--series-1)", otc: "var(--series-2)", esb: "var(--series-3)" };

  // 平板以下改用卡片列表；桌機用完整表格。斷點與 style.css 的 860px 一致。
  const MOBILE = window.matchMedia("(max-width: 860px)");

  // 公開資訊觀測站的市場代碼
  const MOPS_TYPE = { listed: "sii", otc: "otc", esb: "rotc" };

  // 官方開放資料的「產業別」→ 產業價值鏈資訊平台對應的產業鏈說明頁。
  // 只是連結，不是把對方的分類抄過來：他們的使用條款禁止重製與散布其內容。
  const CHAIN = {
    半導體業: "D000", 電腦及週邊設備業: "F000", 光電業: "G000", 通信網路業: "I000",
    電子零組件業: "J000", 資訊服務業: "R000", 其他電子業: "X000",
    生技醫療業: "C100", 農業科技: "C300",
    水泥工業: "1000", 食品工業: "M000", 塑膠工業: "N000", 化學工業: "N000",
    橡膠工業: "N000", 紡織纖維: "O000", 電機機械: "P000", 電器電纜: "P000",
    造紙工業: "2000", 鋼鐵工業: "Q000", 汽車工業: "3000",
    建材營造業: "S000", 航運業: "T000", 觀光餐旅: "B000", 觀光事業: "B000",
    金融保險業: "U000", 貿易百貨業: "V000", 油電燃氣業: "W000",
    文化創意業: "Y000", 電子商務: "R300", 數位雲端: "5400", 運動休閒: "5800",
    居家生活: "V000", 玻璃陶瓷: "X000", 綜合: "X000", 其他業: "X000", 其他: "X000",
  };

  const chainUrl = (ind) => (CHAIN[ind] ? `https://ic.tpex.org.tw/introduce.php?ic=${CHAIN[ind]}` : null);
  const mopsUrl = (r) => `https://mopsov.twse.com.tw/mops/web/t05st03?TYPEK=${MOPS_TYPE[r.m] || "sii"}&co_id=${r.c}`;

  const state = {
    rows: [], view: [], meta: null, market: null, tags: {}, relTags: {}, movers: null, history: null,
    tdcc: { date: null, base: null, d: {} },
    capital: { d: {} },
    performance: { stocks: {} }, returnPeriod: "d1", revenueNotes: {}, profitGrowth: {stocks:{}}, fxGains: {stocks:{}}, operating: {stocks:{}}, insider: {stocks:{}}, selectedColumns: ["p", "cap", "capital", "priceReturn", "pe", "ps", "rev_yoy", "rev_cum", "contract_yoy", "customer_receipts_yoy", "net_yoy", "rev_note"],
    // sorts: [{k, dir}]，最多 3 個，陣列順序就是優先序（索引 0 最優先）
    // 空陣列代表沒設任何條件，套用 DEFAULT_SORTS
    sorts: [], filterMarket: "", industry: "", tag: "", q: "", searchMode: "or",
    shown: 200, period: "d1", moverMarket: "listed", moverDir: "up", moverGroupVer: "old", records: null, recordKind: "price_high", recordMarket: "", recordShown: 50, recordSort: null, recordReturn: "d1", recordExtra: ["p", "cap", "ret", "pe", "ps", "rev_yoy", "rev_cum", "contract_yoy", "net_yoy", "rev_note"],
  };

  const tagsOf = (code) => state.tags[code] || [];
  // 集團／入股／共同人物標籤（data/relation_tags.json，由官方持股申報算出）：[{t 文字, k 類別, m 媒體報導, d 說明}]
  // 另外放，不併進業務標籤，漲跌幅排行的族群才不會被集團打散。搜尋、點標籤篩選與出現次數兩種都算。
  const relTagsOf = (code) => state.relTags[code] || [];
  const allTagsOf = (code) => [...tagsOf(code), ...relTagsOf(code).map((x) => x.t)];
  const relTagHtml = (code) => relTagsOf(code).map((x) =>
    `<button type="button" class="tag rel-tag${x.m ? " rel-media" : ""}${state.tag === x.t ? " is-active" : ""}" data-tag="${esc(x.t)}" title="${esc(x.d)}">${esc(x.t)}</button>`);

  // 搜尋也比對個股面板「法說會重點」的文字：索引檔 data/research/captain_search.json（{代號: 文字}，
  // 由 scripts/import_research.py 產生），第一次輸入搜尋字時才載入；載入完成後再套用篩選。
  // capHits：本次搜尋靠法說會重點才命中的代號，名稱旁加註「法說會」。
  let capIndex = null, capIndexP = null, capHits = new Set();
  function ensureCapIndex() {
    return capIndexP || (capIndexP = getJSON("data/research/captain_search.json", {}).then((v) => {
      capIndex = {};
      if (v && typeof v === "object") {
        for (const [c, t] of Object.entries(v)) capIndex[c] = String(t).toLowerCase();
      }
      if (state.q.trim()) applyFilters();
      return capIndex;
    }));
  }
  // hitCounts：本次搜尋各檔的關鍵字出現次數 代號 → { each: [每個關鍵字的次數], total }；沒有搜尋時為 null。
  // 計數範圍與搜尋比對的文字相同：代號、名稱、業務標籤、法說會重點（純代號搜尋不含法說會重點）。
  let hitCounts = null, hitTerms = [];
  const timesIn = (text, q) => text.split(q).length - 1;
  // picked：搜尋結果裡勾選、準備加入策略回測的代號。換關鍵字就清掉；切市場、產業或排序時保留，但只算目前列出的。
  const picked = new Set();
  const pickedCodes = () => state.view.filter((r) => picked.has(r.c)).map((r) => r.c);
  const capHitMark = (c) => (capHits.has(c) ? ` <span class="cap-hit" title="搜尋字出現在法說會重點">法說會</span>` : "");

  const RETURN_PERIODS = { d1: "1日", w1: "1週", m1: "30天", m3: "3個月", ytd: "今年迄今", y1: "1年", y3: "3年", y5: "5年" };
  const performanceOf = (code) => state.performance.stocks[code] || {};
  const operatingOf = (code) => state.operating.stocks[code] || {};
  const insiderOf = (code) => state.insider.stocks[code] || {};
  const returnOf = (code) => (performanceOf(code).returns || {})[state.returnPeriod] ?? null;
  const insiderTransferValue = (code) => insiderOf(code).transfer?.latestLots ?? null;
  const insiderTransferDate = (code) => insiderOf(code).transfer?.latestDate || "";
  const insiderHoldingChange = (code) => insiderOf(code).holding?.monthlyChange ?? null;
  const insiderHoldingMonth = (code) => insiderOf(code).holding?.latestMonth || "";
  const periodOptions = () => Object.entries(RETURN_PERIODS).map(([k, t]) =>
    `<option value="${k}"${state.returnPeriod === k ? " selected" : ""}>${t}</option>`).join("");
  function changeReturnPeriod(value) {
    if (!Object.hasOwn(RETURN_PERIODS, value)) return;
    state.returnPeriod = value;
    state.shown = 200;
    applyFilters();
    paintHead();
    const mobile = $("returnPeriodMobile");
    if (mobile) mobile.value = value;
  }

  // 集保「400 張以上」大股東：[占集保庫存比例%, 與四週前的差(百分點)]
  const tdccOf = (code) => state.tdcc.d[code] || [null, null];

  // ---------------------------------------------------------------- 工具（與個股面板 stock-panel.js 共用）
  const SP = window.StockPanel;
  const { fmt, human, esc, cell, getJSON, priceDay } = SP.util;

  const insiderTransferCell = (code) => {
    const v = insiderTransferValue(code), d = insiderTransferDate(code);
    if (v == null) return `<span class="na">—</span>${d ? `<small class="profit-period">${esc(d)}</small>` : ""}`;
    return `<span title="${esc(d)} 轉讓事前申報：預定轉讓 ${fmt(v, 0)} 張，不代表已成交，也不計入持股增減">${fmt(v, v >= 100 ? 0 : 2)} 張</span><small class="profit-period">${esc(d)} 申報</small>`;
  };
  // 內部人持股增減：IRB110 為總額依據；單月增減只計集中市場買賣＋員工股/RSU
  const insiderHoldingCell = (code) => {
    const h = insiderOf(code).holding || {};
    const v = h.monthlyChange ?? null, month = h.latestMonth || "";
    const small = month ? `<small class="profit-period">${esc(month)}</small>` : "";
    if (v == null) return `<span class="na">—</span>${small}`;
    const lotsTxt = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${fmt(x, Math.abs(x) >= 100 ? 0 : 2)} 張`);
    const tip = [
      `${month} 內部人總持股 ${fmt(h.latestLots, 0)} 張`,
      `本月增減 ${lotsTxt(v)}（集中市場買賣＋員工股/RSU）`,
      h.rsu ? `其中員工股/RSU ${lotsTxt(h.rsu)}` : "",
      h.verified === false ? "注意：申報明細加總與月報總額不符" : "",
    ].filter(Boolean).join("\n");
    const rsu = h.rsu ? ' <span class="est" title="含員工股/RSU">RSU</span>' : "";
    return `<span title="${esc(tip)}">${cell(v, 2, true)}</span>${rsu}${small}`;
  };

  const revenueCell = (r, field) => {
    const rev = r.rev || {};
    return `${cell(rev[field], 2, true)}<small class="profit-period">${esc(rev.ym || "尚無營收月份")}</small>`;
  };

  // ---------------------------------------------------------------- 主題
  const SUN = '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="3.6" stroke="currentColor" stroke-width="1.7"/><path d="M10 1.6v2M10 16.4v2M18.4 10h-2M3.6 10h-2M15.9 4.1l-1.4 1.4M5.5 14.5l-1.4 1.4M15.9 15.9l-1.4-1.4M5.5 5.5 4.1 4.1" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>';
  const MOON = '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M17 12.2A7.4 7.4 0 0 1 7.8 3a7.4 7.4 0 1 0 9.2 9.2Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>';

  const themeBtn = $("themeToggle");
  const isDarkNow = () => {
    const cur = document.documentElement.getAttribute("data-theme");
    return cur === "dark" || (!cur && window.matchMedia("(prefers-color-scheme: dark)").matches);
  };
  const paintToggle = () => {
    const dark = isDarkNow();
    themeBtn.innerHTML = dark ? SUN : MOON;
    themeBtn.setAttribute("aria-label", dark ? "切換為淺色" : "切換為深色");
  };
  // 瀏覽器列顏色與表單控制項的 color-scheme 跟著主題走（色值與 tokens.css 的 --color-paper 一致）
  const THEME_COLOR = { light: "#f7f8fb", dark: "#0e1118" };
  const syncThemeMeta = (t) => {
    document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", t || "light dark");
    document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {
      const own = (m.getAttribute("media") || "").includes("dark") ? THEME_COLOR.dark : THEME_COLOR.light;
      m.setAttribute("content", t ? THEME_COLOR[t] : own);
    });
  };
  const applyTheme = (t) => {
    if (t !== "light" && t !== "dark") t = null;
    if (t) document.documentElement.setAttribute("data-theme", t);
    else document.documentElement.removeAttribute("data-theme");
    syncThemeMeta(t);
    paintToggle();
  };
  // 同頁轉場：支援 View Transitions 且未要求減少動態時才使用，否則直接更新
  const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)");
  const withTransition = (update) => {
    if (!document.startViewTransition || REDUCED_MOTION.matches || document.hidden) { update(); return; }
    document.startViewTransition(update);
  };

  // 可選欄位：預設收合讓個股清單先出現在首屏，點選或拖曳表頭時展開
  try {
    const saved = localStorage.getItem("theme");
    if (saved) applyTheme(saved);
  } catch (_) {}
  paintToggle();
  themeBtn.addEventListener("click", () => {
    const next = isDarkNow() ? "light" : "dark";
    try { localStorage.setItem("theme", next); } catch (_) {}
    withTransition(() => { applyTheme(next); draw(); });
  });

  // ---------------------------------------------------------------- 網址
  const HOME = location.pathname.replace(/[^/]*$/, ""); // 本頁一定是從首頁網址載入，此時還沒改寫過
  /** 網址是 …/代號 時回傳代號，否則 null */
  function stockInUrl(url = location.href) {
    const path = new URL(url).pathname;
    return path.startsWith(HOME) && /^\d{4}$/.test(path.slice(HOME.length)) ? path.slice(HOME.length) : null;
  }

  // ---------------------------------------------------------------- 分頁
  // 個股指標為首頁；#movers 漲跌幅排行與族群、#records 創新高與新低榜、#shift 轉型觀察名單、#sim 模擬投資、#backtest 策略回測
  const PAGES = { stocks: "stocks", movers: "moversSection", records: "recordsSection", shift: "shiftSection", sim: "simSection", backtest: "backtestSection" };
  const pageInHash = () => {
    const key = location.hash.slice(1);
    return Object.hasOwn(PAGES, key) ? key : "stocks";
  };
  const pageListeners = []; // 模擬投資與策略回測頁（invest-*.js）在切到該頁時才動作
  let started = false;
  let shownPage = "stocks";
  function showPage() {
    const page = shownPage = pageInHash();
    for (const [name, id] of Object.entries(PAGES)) $(id).hidden = name !== page;
    document.querySelectorAll(".side-nav a[data-page]").forEach((a) => {
      if (a.dataset.page === page) a.setAttribute("aria-current", "page");
      else a.removeAttribute("aria-current");
    });
    if (page === "stocks") {
      syncOverflowHint();
      requestAnimationFrame(syncOverflowHint);
    }
    if (page === "records") loadRecords();
    if (page === "movers") renderMovers();
    started = true;
    for (const f of pageListeners) f(page);
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", (e) => {
    // 開關個股面板（網址換成 …/代號 再換回來）也會觸發 hashchange；底下的分頁沒變就不重畫、不捲回頂端
    if (stockInUrl(e.newURL)) return;
    if (stockInUrl(e.oldURL) && pageInHash() === shownPage) return;
    withTransition(showPage);
  });

  // ---------------------------------------------------------------- 頂欄與回頂端
  const topbar = $("topbar");
  const toTop = $("toTop");
  const onScroll = () => {
    const y = window.scrollY;
    topbar.classList.toggle("is-stuck", y > 8);
    toTop.classList.toggle("show", y > 900);
  };
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
  toTop.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));

  // 頂欄在窄螢幕換行時高度會改變，動態量測更新 --topbar-h，避免篩選列滑到頂欄底下
  if (topbar) {
    const measureTopbar = () =>
      document.documentElement.style.setProperty("--topbar-h", topbar.offsetHeight + "px");
    measureTopbar();
    if (window.ResizeObserver) new ResizeObserver(measureTopbar).observe(topbar);
    else window.addEventListener("resize", measureTopbar);
  }

  // 釘住的篩選列高度會隨換行改變，量出來給表頭的 sticky top 用
  const stockBar = document.querySelector(".stock-bar");
  if (stockBar) {
    const measure = () =>
      document.documentElement.style.setProperty("--stickbar-h", stockBar.offsetHeight + "px");
    measure();
    if (window.ResizeObserver) new ResizeObserver(measure).observe(stockBar);
    else window.addEventListener("resize", measure);
  }

  // ---------------------------------------------------------------- 迷你走勢線
  /** 近三年的月本益比，畫成卡片下方的小走勢線。沒有歷史（興櫃）就不畫。 */
  function sparkline(marketKey) {
    const monthly = state.history && state.history.monthly;
    if (!monthly) return "";
    const keys = Object.keys(monthly).sort().slice(-36);
    const pts = keys
      .map((k) => {
        const m = monthly[k] && monthly[k].m && monthly[k].m[marketKey];
        return m && m.pe != null ? [k, m.pe] : null;
      })
      .filter(Boolean);
    if (pts.length < 6) {
      return '<div class="spark spark-empty"><div class="spark-lbl">官方未發布這個板塊的歷史本益比，無走勢可畫。</div></div>';
    }

    const W = 260, H = 40;
    const vals = pts.map((p) => p[1]);
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (hi === lo) { hi += 1; lo -= 1; }
    const pad = (hi - lo) * 0.16;
    lo -= pad; hi += pad;
    const X = (i) => (i * W) / (pts.length - 1);
    const Y = (v) => H - ((v - lo) / (hi - lo)) * H;

    const d = pts.map((p, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ");
    const area = `${d} L${W},${H} L0,${H} Z`;
    const gid = `sg-${marketKey}`;
    const first = pts[0][1], last = pts[pts.length - 1][1];
    const diff = last - first;
    const since = pts[0][0];

    return `<div class="spark">
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${LABEL[marketKey]}近三年本益比走勢">
        <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${SERIES[marketKey]}" stop-opacity="0.26"/>
          <stop offset="100%" stop-color="${SERIES[marketKey]}" stop-opacity="0"/>
        </linearGradient></defs>
        <path d="${area}" fill="url(#${gid})" stroke="none"/>
        <path d="${d}" stroke="${SERIES[marketKey]}" vector-effect="non-scaling-stroke"/>
      </svg>
      <div class="spark-lbl">本益比走勢 ${since} 起　<span class="${diff >= 0 ? "pos" : "neg"}">${diff >= 0 ? "+" : ""}${diff.toFixed(1)}</span></div>
    </div>`;
  }

  // ---------------------------------------------------------------- 表格欄位
  function revenueNote(r) {
    const rev = r.rev || {}, fallback = state.revenueNotes[r.c];
    const note = Object.prototype.hasOwnProperty.call(rev, "note") ? rev.note
      : fallback && fallback.ym === rev.ym ? fallback.note : null;
    if (note == null) return "";
    const clean = String(note).trim();
    const text = !clean || /^[—–－-]+$/.test(clean) ? "公司未填寫原因" : clean;
    return `<div class="revenue-note"><span>${esc(text)}</span><small>${esc(rev.ym || "")}</small></div>`;
  }

  function profitRecord(r) {
    const d = state.profitGrowth.stocks[r.c];
    if (!d || (r.fin && (d.year !== r.fin.y || d.quarter !== r.fin.q))) return null;
    return d;
  }
  function profitCell(r) {
    const d = profitRecord(r);
    if (!d || d.status === "missing") return cell(null);
    const basis = d.basis === "parent" ? "歸屬母公司淨利" : "本期稅後淨利";
    const label = d.yoy == null ? esc(d.status) : cell(d.yoy, 1, true);
    return `<span title="${d.year} Q${d.quarter} 年初至今累計，對比去年同期；${basis}">${label}</span><small class="profit-period">${d.year} Q${d.quarter} 累計</small>`;
  }

  // 業外占比：分母（稅前淨利／營業利益）為正時才有值，來自綜合損益表年初至今累計。
  function nonopCell(r, field, label) {
    const fin = r.fin || {};
    const v = fin[field];
    const period = fin.y ? `${fin.y} Q${fin.q} 累計` : "";
    if (v == null) {
      const why = fin.y ? `${period}：${label}為負或為零、或損益表未提供業外收支，比例不適用` : "尚無財報資料";
      return `<span class="na" title="${esc(why)}">—</span>${period ? `<small class="profit-period">${esc(period)}</small>` : ""}`;
    }
    return `<span title="${esc(period)}；業外收支 ÷ ${esc(label)}">${cell(v, 1, true)}</span><small class="profit-period">${esc(period)}</small>`;
  }
  // 外匯損益占淨利：計算在 stock-panel.js，與面板同一份 fx_gains（init 時以 setData 交給面板）
  const fxRecord = (r) => SP.fxRecord(r);
  const fxValue = (r) => SP.fxValue(r);
  function fxCell(r) {
    const fin = r.fin || {}, d = fxRecord(r), v = fxValue(r);
    const period = fin.y ? `${fin.y} Q${fin.q} 累計` : "";
    const small = period ? `<small class="profit-period">${esc(period)}</small>` : "";
    if (v == null) {
      const raw = state.fxGains.stocks[r.c];
      const why = !fin.y ? "尚無財報資料"
        : d ? "淨利為負或為零，比例不適用"
        : raw && raw.status === "not_disclosed" && raw.year === fin.y && raw.quarter === fin.q ? "財報附註未揭露外幣兌換損益"
        : "財報附註尚未讀取";
      return `<span class="na" title="${esc(why)}">—</span>${small}`;
    }
    return `<span title="${esc(period)}；外幣兌換損益 ${esc(human(d.fx))} ÷ 歸屬母公司淨利">${cell(v, 1, true)}</span>${small}`;
  }

  function operatingAmountCell(r, field, periodField) {
    const d = operatingOf(r.c), value = d[field], period = d[periodField];
    if (value == null) return cell(null);
    return `<span title="${esc(period || "")}">${human(value)}</span><small class="profit-period">${esc(period || "")}</small>`;
  }
  function operatingChangeValue(r, changeField, kind) {
    const d = operatingOf(r.c), change = d[changeField] || {};
    return change[kind] ?? null;
  }
  function operatingChangeCell(r, changeField, kind) {
    return cell(operatingChangeValue(r, changeField, kind), 1, true);
  }

  // 合約負債：預設流動部分；財報沒有分流動與非流動時改用總額，只有非流動時顯示非流動，都會標明
  // 空白的原因：[格子裡的小字, 說明]
  const CONTRACT_WHY = {
    not_mentioned: ["未揭露", "財報沒有揭露合約負債餘額"], stated_none: ["沒有", "公司在財報寫明沒有合約負債"],
    nil: ["沒有", "財報上這一期的餘額是「-」"], unreadable: ["讀不到", "財報有提到，但讀不出金額"], unchecked: ["還沒查", "還沒查到財報附註，不代表沒有"],
    review: ["待確認", "附註讀到的金額沒通過自動檢查，對過財報原文前先不顯示"],
  };
  const holdText = (h, period) => h.why === "same" ? `${period} 附註讀到 ${human(h.value)}，和待確認的 ${h.refPeriod} 出自同一份財報` : h.why === "over"
    ? `${period} 附註讀到 ${human(h.value)}，超過${h.refName} ${human(h.ref)}`
    : `${period} 附註讀到 ${human(h.value)}，和 ${h.refPeriod} 的 ${human(h.ref)} 差太多`;
  function contractOf(r) {
    const d = operatingOf(r.c);
    if (d.contractWhy) return { v: null, change: {}, why: CONTRACT_WHY[d.contractWhy], whyPeriod: d.contractWhyPeriod };   // 最近一份財報沒有餘額，不拿舊的數字頂替
    const k = ["contractCurrent", "contractTotal", "contractNoncurrent"].find((x) => d[x] != null) || "contractCurrent";
    return { v: d[k] ?? null, period: d[`${k}Period`] || "", change: d[`${k}Change`] || {}, basis: { contractTotal: "總額", contractNoncurrent: "非流動" }[k] || "", why: CONTRACT_WHY.unchecked };
  }
  const blankCell = (small, why) => `<span class="na" title="${esc(why)}">—</span><small class="profit-period">${esc(small)}</small>`;
  const contractBlank = (x) => blankCell(x.why[0], `${x.whyPeriod ? `${x.whyPeriod} ` : ""}${x.why[1]}`);
  function contractChangeCell(r, kind) {
    const x = contractOf(r), v = x.change[kind];
    if (v != null) return cell(v, 1, true);
    if (x.v == null) return contractBlank(x);
    return blankCell("無法比較", `${x.period} 有金額，但${kind === "yoy" ? "去年同期" : "上一季"}沒有金額或是 0`);
  }
  function contractCell(r) {
    const x = contractOf(r);
    if (x.v == null) return contractBlank(x);
    return `<span title="${esc(x.period)}；${{ 總額: "總額，財報沒有分流動與非流動", 非流動: "只有非流動部分" }[x.basis] || "流動部分"}">${human(x.v)}</span><small class="profit-period">${esc(x.period)}${x.basis && ` ${x.basis}`}</small>`;
  }

  /** 關鍵字出現次數；兩個以上關鍵字時，下方小字列出各自的次數（順序同輸入順序） */
  const hitTotal = (r) => hitCounts?.get(r.c)?.total ?? null;
  const hitDetail = (r) => hitTerms.map((q, i) => `「${q}」${hitCounts.get(r.c).each[i]} 次`).join("、");
  function hitCell(r) {
    const h = hitCounts?.get(r.c);
    if (!h) return null;
    const parts = h.each.length > 1 ? `<small class="hit-parts">${h.each.join("＋<wbr>")}</small>` : "";
    return `<span title="${esc(hitDetail(r))}">${h.total}</span>${parts}`;
  }

  const pickBox = (r) => `<input type="checkbox" data-pick="${r.c}" aria-label="勾選 ${esc(r.n)}（${r.c}）"${picked.has(r.c) ? " checked" : ""}>`;

  // 股本：官方公司基本資料的實收資本額（data/capital.json，scripts/capital.py 每日更新），單位元
  const capitalOf = (code) => state.capital.d[code] ?? null;
  function capitalCell(r) {
    const v = capitalOf(r.c);
    if (v != null) return `<span title="實收資本額 ${v.toLocaleString("en-US")} 元">${human(v)}</span>`;
    return `<span class="na" title="${state.capital.gone?.includes(r.c) ? "已不繼續公開發行，官方不再提供" : "查不到官方資料"}">—</span>`;
  }

  const COLS = [
    { k: "pick", t: "全選", cls: "pick", get: pickBox },
    { k: "hits", t: "出現次數", sel: "關鍵字出現次數", cls: "hits", get: hitCell, val: hitTotal },
    { k: "c", t: "代號", cls: "code", get: (r) => r.c },
    { k: "n", t: "名稱", cls: "name-cell", get: (r) => `${esc(r.n)} <span class="mkt">${LABEL[r.m]}</span>${capHitMark(r.c)}` },
    {
      k: "i", t: "業務標籤", cls: "ind",
      // 有業務標籤就顯示業務標籤；沒有的話退回官方產業別（樣式做區隔，一眼看得出來源不同）
      get: (r) => {
        const ts = tagsOf(r.c), rel = relTagHtml(r.c);
        if (ts.length) {
          return ts.map((t) => `<button type="button" class="tag${state.tag === t ? " is-active" : ""}" data-tag="${esc(t)}">${esc(t)}</button>`).concat(rel).join(" ");
        }
        const ind = r.i ? [`<button type="button" class="tag ind-tag${state.industry === r.i ? " is-active" : ""}" data-ind="${esc(r.i)}">${esc(r.i)}</button>`] : [];
        return ind.concat(rel).join(" ") || '<span class="na">—</span>';
      },
    },
    { k: "p", t: "股價", get: (r) => cell(r.p) + priceDay(r) },
    { k: "priceReturn", t: "漲跌幅%", get: (r) => cell(returnOf(r.c), 2, true), val: (r) => returnOf(r.c) },
    { k: "insider_transfer", t: "最新轉讓申報", sel: "內部人最新轉讓申報", get: (r) => insiderTransferCell(r.c), val: (r) => insiderTransferValue(r.c) },
    { k: "insider_holding", t: "最新持股增減", sel: "內部人最新持股增減", get: (r) => insiderHoldingCell(r.c), val: (r) => insiderHoldingChange(r.c) },
    { k: "fromLow52", t: "距52週低點%", get: (r) => cell(performanceOf(r.c).fromLow52, 2, true), val: (r) => performanceOf(r.c).fromLow52 },
    { k: "fromHigh52", t: "距52週高點%", get: (r) => cell(performanceOf(r.c).fromHigh52, 2, true), val: (r) => performanceOf(r.c).fromHigh52 },
    { k: "cap", t: "市值", get: (r) => human(r.cap) ?? '<span class="na">—</span>' },
    { k: "capital", t: "股本", tip: "公司登記的實收資本額，含特別股與私募股", get: capitalCell, val: (r) => capitalOf(r.c) },
    { k: "pe", t: "本益比", get: (r) => cell(r.pe) },
    { k: "ps", t: "股價營收比", get: (r) => (r.ps == null ? '<span class="na">—</span>' : cell(r.ps) + (r.ps_basis === "估算" ? '<span class="est">估</span>' : "")) },
    { k: "pb", t: "淨值比", get: (r) => cell(r.pb) },
    { k: "dy", t: "殖利率%", get: (r) => cell(r.dy) },
    { k: "rev_yoy", t: "月營收年增%", get: (r) => revenueCell(r, "yoy"), val: (r) => r.rev && r.rev.yoy },
    { k: "rev_note", t: "營收變動說明", cls: "revenue-note-cell", get: revenueNote },
    { k: "rev_cum", t: "累計年增%", get: (r) => revenueCell(r, "cum_yoy"), val: (r) => r.rev && r.rev.cum_yoy },
    { k: "contract", t: "合約負債", sel: "合約負債－流動", get: contractCell, val: (r) => contractOf(r).v },
    { k: "contract_qoq", t: "合約負債QoQ%", get: (r) => contractChangeCell(r, "qoq"), val: (r) => contractOf(r).change.qoq ?? null },
    { k: "contract_yoy", t: "合約負債YoY%", get: (r) => contractChangeCell(r, "yoy"), val: (r) => contractOf(r).change.yoy ?? null },
    { k: "customer_receipts", t: "客戶暫收款", sel: "客戶暫收款", get: (r) => operatingAmountCell(r, "customerReceiptsTotal", "customerReceiptsPeriod"), val: (r) => operatingOf(r.c).customerReceiptsTotal ?? null },
    { k: "customer_receipts_qoq", t: "客戶暫收款QoQ%", get: (r) => operatingChangeCell(r, "customerReceiptsChange", "qoq"), val: (r) => operatingChangeValue(r, "customerReceiptsChange", "qoq") },
    { k: "customer_receipts_yoy", t: "客戶暫收款YoY%", get: (r) => operatingChangeCell(r, "customerReceiptsChange", "yoy"), val: (r) => operatingChangeValue(r, "customerReceiptsChange", "yoy") },
    { k: "inventory", t: "存貨", get: (r) => operatingAmountCell(r, "inventory", "inventoryPeriod"), val: (r) => operatingOf(r.c).inventory ?? null },
    { k: "inventory_qoq", t: "存貨QoQ%", get: (r) => operatingChangeCell(r, "inventoryChange", "qoq"), val: (r) => operatingChangeValue(r, "inventoryChange", "qoq") },
    { k: "inventory_yoy", t: "存貨YoY%", get: (r) => operatingChangeCell(r, "inventoryChange", "yoy"), val: (r) => operatingChangeValue(r, "inventoryChange", "yoy") },
    { k: "qrev", t: "季營收", sel: "財報期營收", get: (r) => operatingAmountCell(r, "revenue", "revenuePeriod"), val: (r) => operatingOf(r.c).revenue ?? null },
    { k: "qrev_qoq", t: "季營收QoQ%", get: (r) => operatingChangeCell(r, "revenueChange", "qoq"), val: (r) => operatingChangeValue(r, "revenueChange", "qoq") },
    { k: "qrev_yoy", t: "季營收YoY%", get: (r) => operatingChangeCell(r, "revenueChange", "yoy"), val: (r) => operatingChangeValue(r, "revenueChange", "yoy") },
    { k: "net_yoy", t: "淨利年增%", get: profitCell, val: (r) => profitRecord(r)?.yoy ?? null },
    { k: "eps", t: "EPS", get: (r) => cell(r.fin && r.fin.eps), val: (r) => r.fin && r.fin.eps },
    { k: "nonop_pt", t: "業外占稅前淨利%", get: (r) => nonopCell(r, "nonop_pt", "稅前淨利"), val: (r) => r.fin?.nonop_pt ?? null },
    { k: "nonop_op", t: "業外占營業利益%", get: (r) => nonopCell(r, "nonop_op", "營業利益"), val: (r) => r.fin?.nonop_op ?? null },
    { k: "fx_net", t: "外匯損益占淨利%", get: fxCell, val: fxValue },
    // 籌碼面：集保股權分散表，一張 = 1,000 股，所以「400 張以上」= 400,000 股以上
    { k: "big", t: "大戶持股%", sel: "400張以上大戶持股%", get: (r) => cell(tdccOf(r.c)[0]), val: (r) => tdccOf(r.c)[0] },
    { k: "big_chg", t: "月增減", sel: "大戶持股月增減", get: (r) => cell(tdccOf(r.c)[1], 2, true), val: (r) => tdccOf(r.c)[1] },
  ];

  const FIXED_COLUMNS = ["pick", "hits", "c", "n", "i"];
  const SEARCH_COLUMNS = ["pick", "hits"];   // 只在有輸入搜尋字時出現
  const visibleCols = () => [...FIXED_COLUMNS.filter(k => hitCounts || !SEARCH_COLUMNS.includes(k)), ...state.selectedColumns].map(k => COLS.find(c => c.k === k));
  const columnLabel = c => c.k === "priceReturn" ? "漲跌幅（可選期間）" : (c.sel || c.t);
  let draggedColumn = null;

  function changeColumn(key, before = null, remove = false) {
    if (FIXED_COLUMNS.includes(key) || !COLS.some(c => c.k === key)) return;
    if (key === before) return;
    const next = state.selectedColumns.filter(k => k !== key);
    if (!remove) {
      const at = next.indexOf(before);
      next.splice(at < 0 ? next.length : at, 0, key);
    }
    state.selectedColumns = next;
    if (remove) state.sorts = state.sorts.filter(s => s.k !== key);
    saveSorts();
    syncSortUI();
    renderColumnPicker();
    applyFilters();
    $("columnStatus").textContent = `${columnLabel(COLS.find(c => c.k === key))}已${remove ? "移回可選欄位" : "放入表格"}`;
  }

  function bindColumnDrag(el, key) {
    el.addEventListener("dragstart", e => {
      if (e.target.closest("select")) { e.preventDefault(); return; }
      draggedColumn = key;
      e.dataTransfer.setData("text/plain", key);
      e.dataTransfer.effectAllowed = "move";
      const picker = $("columnPicker");
      if (picker) { picker.open = true; picker.classList.add("is-dragging"); }
    });
    el.addEventListener("dragend", () => {
      draggedColumn = null;
      $("columnPicker")?.classList.remove("is-dragging");
      document.querySelectorAll(".drop-active").forEach(n => n.classList.remove("drop-active"));
    });
  }

  function bindColumnDrop(el, remove = false, before = null) {
    if (!el) return;
    el.addEventListener("dragover", e => {
      if (!draggedColumn) return;
      e.preventDefault(); e.stopPropagation();
      e.dataTransfer.dropEffect = "move";
      el.classList.add("drop-active");
    });
    el.addEventListener("dragleave", e => {
      if (!el.contains(e.relatedTarget)) el.classList.remove("drop-active");
    });
    el.addEventListener("drop", e => {
      if (!draggedColumn) return;
      e.preventDefault(); e.stopPropagation();
      const key = draggedColumn;
      draggedColumn = null;
      document.querySelectorAll(".drop-active, .is-dragging").forEach(n => n.classList.remove("drop-active", "is-dragging"));
      changeColumn(key, before, remove);
    });
  }

  function renderColumnPicker() {
    const pool = $("columnPool");
    if (!pool) return;
    const available = COLS.filter(c => !FIXED_COLUMNS.includes(c.k) && !state.selectedColumns.includes(c.k));
    const meta = $("columnPoolMeta");
    if (meta) meta.textContent = available.length ? `${available.length} 項可加入` : "已全部加入";
    if (MOBILE.matches) {
      return mobilePicker(pool, COLS.filter(c => !FIXED_COLUMNS.includes(c.k)), state.selectedColumns,
        columnLabel, (key, remove) => changeColumn(key, null, remove));
    }
    pool.innerHTML = available.map(c => `<button type="button" class="column-chip" draggable="true" data-column="${c.k}" aria-label="加入${columnLabel(c)}">＋ ${columnLabel(c)}</button>`).join("") || '<span class="column-empty">所有欄位都已加入；拖曳表頭到此處即可移除</span>';
    pool.querySelectorAll("[data-column]").forEach(el => {
      const key = el.dataset.column;
      bindColumnDrag(el, key);
      el.addEventListener("click", () => {
        changeColumn(key);
        pool.querySelector("[data-column]")?.focus();
      });
    });
  }

  // 手機排序選單只放有意義的數值欄位
  const SORTABLE = ["priceReturn", "insider_transfer", "insider_holding", "fromLow52", "fromHigh52", "cap", "capital", "p", "pe", "ps", "pb", "dy", "rev_yoy", "rev_cum",
                    "contract", "contract_qoq", "contract_yoy",
                    "customer_receipts", "customer_receipts_qoq", "customer_receipts_yoy",
                    "inventory", "inventory_qoq", "inventory_yoy",
                    "qrev", "qrev_qoq", "qrev_yoy", "net_yoy", "eps", "nonop_pt", "nonop_op", "fx_net", "big", "big_chg"];

  // ------------------------------------------------------------ 多欄排序
  const DEFAULT_SORTS = [{ k: "cap", dir: -1 }];   // 沒設條件時：市值由大到小
  const MAX_SORTS = 3;
  // 文字欄位第一次點由小到大比較直覺；數值欄位習慣先看大的
  const FIRST_DIR = { c: 1, n: 1, i: 1 };
  const firstDir = (k) => FIRST_DIR[k] || -1;
  // 出現次數同分的很多，所以固定排在最前面，其他條件（沒設就用預設）接著分先後；不占 MAX_SORTS 的名額。
  // 清空搜尋時欄位收起、條件先不套用，下次搜尋再接著用。
  const usableSorts = () => state.sorts.filter((s) => s.k !== "hits" || hitCounts);
  const activeSorts = () => {
    const set = usableSorts();
    return set.some((s) => s.k !== "hits") ? set
      : [...set, ...(state.selectedColumns.includes("cap") ? DEFAULT_SORTS : [{ k: "c", dir: 1 }])];
  };

  const valueOf = (r, k) => {
    const col = COLS.find((c) => c.k === k);
    const v = col && col.val ? col.val(r) : r[k];
    return v === undefined ? null : v;
  };

  const HEAD_HINT = `點一次由大到小、再點一次由小到大、第三次移除；最多同時 ${MAX_SORTS} 欄，數字越小越優先`;
  const HITS_HINT = "關鍵字在代號、名稱、業務標籤與法說會重點出現的次數，多個關鍵字分別計算後加總｜點一次由多到少、再點一次由少到多、第三次移除";

  function thHtml(c, columnIndex) {
    const sorts = usableSorts();
    const i = sorts.findIndex((s) => s.k === c.k);
    const s = i >= 0 ? sorts[i] : null;
    const aria = s ? (s.dir > 0 ? "ascending" : "descending") : "none";
    const ind = s
      ? `<span class="sort-ind" aria-hidden="true">${s.dir > 0 ? "↑" : "↓"}<b>${i + 1}</b></span>`
      : "";

    if (c.k === "pick") return `<th class="pick" data-letter="${String.fromCharCode(65 + columnIndex)}" data-k="pick" title="勾選或取消全部搜尋結果"><label><input type="checkbox" data-pick-all>${c.t}</label></th>`;
    if (c.k === "rev_note") return `<th draggable="true" data-letter="${String.fromCharCode(65 + columnIndex)}" data-k="rev_note" title="公司申報原文；拖曳可移動或移出表格">${c.t}</th>`;
    const tip = c.k === "ps" ? `市值 ÷ 截至最新申報月的連續 12 個月營收總額，資料不足時以「估」標示推估值。｜${HEAD_HINT}` : c.k === "hits" ? HITS_HINT : c.sel || c.tip ? `${c.sel || c.tip}｜${HEAD_HINT}` : HEAD_HINT;
    if (c.k === "priceReturn") return `<th draggable="${!FIXED_COLUMNS.includes(c.k)}" data-letter="${String.fromCharCode(65 + columnIndex)}" data-k="${c.k}" aria-sort="${aria}" title="${HEAD_HINT}">
      <button type="button" class="return-sort" aria-label="排序漲跌幅">${c.t}${ind}</button>
      <select class="return-period" aria-label="選擇漲跌幅期間">${periodOptions()}</select></th>`;
    return `<th draggable="${!FIXED_COLUMNS.includes(c.k)}" data-letter="${String.fromCharCode(65 + columnIndex)}" data-k="${c.k}" aria-sort="${aria}" title="${tip}">${c.t}${ind}</th>`;
  }

  /** 只重畫表頭（排序條件變動時呼叫），innerHTML 會換掉節點所以事件要重綁 */
  function paintHead() {
    const thead = $("thead");
    thead.innerHTML = visibleCols().map(thHtml).join("");
    bindReturnPeriod();
    thead.querySelectorAll("th").forEach(th => {
      th.addEventListener("click", e => {
        if (!["rev_note", "pick"].includes(th.dataset.k) && !e.target.closest("select")) sortBy(th.dataset.k);
      });
      const key = th.dataset.k;
      if (!FIXED_COLUMNS.includes(key)) {
        bindColumnDrag(th, key);
        bindColumnDrop(th, false, key);
      }
    });
    syncPicks();
  }

  /** 全選框與「加入策略回測」按鈕跟著勾選走；沒有搜尋時不用勾，按鈕加入目前列出的全部 */
  function syncPicks() {
    const n = hitCounts ? pickedCodes().length : 0, total = state.view.length;
    document.querySelectorAll("[data-pick-all]").forEach((box) => {
      box.checked = n > 0 && n === total;
      box.indeterminate = n > 0 && n < total;
      box.disabled = !total;
    });
    $("pickAll").hidden = !hitCounts || !total;
    $("pickAllText").textContent = `全選 ${total} 檔`;
    const btn = $("toBacktest");
    btn.textContent = n ? `加入策略回測（${n} 檔）` : "加入策略回測";
    btn.title = hitCounts ? (n ? "把勾選的個股放進策略回測" : "先勾選個股，才能加入策略回測") : "把目前列出的個股全部放進策略回測";
    btn.classList.toggle("is-off", !!hitCounts && !n);
  }

  /** 勾選框：表格與手機卡片共用；全選包含「顯示更多」還沒列出來的 */
  function bindPicks() {
    $("stocks").addEventListener("change", (e) => {
      const { pick, pickAll } = e.target.dataset;
      if (pick !== undefined) picked[e.target.checked ? "add" : "delete"](pick);
      else if (pickAll !== undefined) {
        const on = e.target.checked;
        state.view.forEach((r) => picked[on ? "add" : "delete"](r.c));
        document.querySelectorAll("#stocks [data-pick]").forEach((box) => { box.checked = on; });
      } else return;
      syncPicks();
    });
  }

  function bindReturnPeriod() {
    const select = $("thead").querySelector(".return-period");
    if (select) select.addEventListener("change", (e) => {
      changeReturnPeriod(e.target.value);
      $("thead").querySelector(".return-period")?.focus();
    });
  }

  function saveSorts() {
    try { localStorage.setItem("stockSorts", JSON.stringify(state.sorts)); } catch (_) {}
  }

  function renderHead() {
    try {
      const saved = JSON.parse(localStorage.getItem("stockSorts"));
      if (Array.isArray(saved)) {
        const ok = saved.filter(s => s && COLS.some(c => c.k === s.k) && [1, -1].includes(s.dir));
        state.sorts = [...ok.filter(s => s.k === "hits").slice(0, 1), ...ok.filter(s => s.k !== "hits").slice(0, MAX_SORTS)];
      }
    } catch (_) {}

    const sel = $("sortMobile");
    fillSortMobile();
    syncSortUI();
    // 手機的下拉選單維持單欄排序：選了就取代掉整組條件
    sel.addEventListener("change", (e) => {
      const [k, dir] = e.target.value.split(":");
      state.sorts = [{ k, dir: dir === "asc" ? 1 : -1 }];
      saveSorts();
      state.shown = 200;
      applyFilters();
      syncSortUI();
    });
  }

  /** 手機排序選單；出現次數只在搜尋時列出 */
  function fillSortMobile() {
    $("sortMobile").innerHTML = (hitCounts ? ["hits", ...SORTABLE] : SORTABLE).map((k) => {
      const c = COLS.find((x) => x.k === k);
      const t = c.sel || c.t, unit = k === "hits" ? ["多", "少"] : ["大", "小"];
      return `<option value="${k}">${t}　由${unit[0]}到${unit[1]}</option><option value="${k}:asc">${t}　由${unit[1]}到${unit[0]}</option>`;
    }).join("");
  }

  /**
   * 點欄位標題：第一次加入條件、第二次反向、第三次移除。
   * 條件可以同時存在最多 MAX_SORTS 個，箭頭旁的數字就是優先序。
   */
  function sortBy(k) {
    if (!COLS.some((c) => c.k === k)) return;
    const i = state.sorts.findIndex((s) => s.k === k);
    if (i >= 0) {
      const s = state.sorts[i];
      if (s.dir === firstDir(k)) s.dir = -firstDir(k);   // 第二次：反向
      else state.sorts.splice(i, 1);                     // 第三次：移除
    } else if (k === "hits") {
      state.sorts.unshift({ k, dir: -1 });
    } else {
      if (state.sorts.filter((s) => s.k !== "hits").length >= MAX_SORTS) { toast(`最多同時排序 ${MAX_SORTS} 欄，請先取消一個`); return; }
      state.sorts.push({ k, dir: firstDir(k) });
    }
    saveSorts();
    state.shown = 200;
    applyFilters();
    syncSortUI();
  }

  function syncSortUI() {
    paintHead();
    const sel = $("sortMobile");
    const primary = activeSorts()[0];
    if (primary.k === "hits" || SORTABLE.includes(primary.k)) {
      sel.value = primary.dir > 0 ? `${primary.k}:asc` : primary.k;
    }
  }

  let toastTimer = null;
  function toast(msg, ms = 2000) {
    let el = document.querySelector(".toast");
    if (!el) {
      el = document.createElement("div");
      el.className = "toast";
      el.setAttribute("role", "status");
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add("is-on");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("is-on"), ms);
  }

  // 固定高度的表格捲動區；表頭與左右捲動共用同一個容器。
  const shell = document.querySelector("#stocks .table-shell");
  const scroller = document.querySelector("#stocks .table-scroll");
  function syncOverflowHint() {
    if (!shell || !scroller || !$("tableScrollHint")) return;
    const max = scroller.scrollWidth - scroller.clientWidth;
    const overflowing = max > 1;
    shell.classList.toggle("has-more", overflowing && max - scroller.scrollLeft > 2);
    $("tablePrev").disabled = !overflowing || scroller.scrollLeft < 2;
    $("tableNext").disabled = !overflowing || max - scroller.scrollLeft < 2;
    $("tableScrollHint").textContent = overflowing
      ? "左右捲動查看其餘欄位；代號與名稱固定在左側"
      : "上下捲動瀏覽股票；表頭固定在表格頂端";
  }
  if (scroller) {
    scroller.addEventListener("scroll", syncOverflowHint, { passive: true });
    window.addEventListener("resize", syncOverflowHint);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(syncOverflowHint);
    if (window.ResizeObserver) {
      const ro = new ResizeObserver(syncOverflowHint);
      ro.observe(scroller);
      const tbl = $("tbl");
      if (tbl) ro.observe(tbl);
    }
    for (const [id, direction] of [["tablePrev", -1], ["tableNext", 1]]) {
      $(id)?.addEventListener("click", () => scroller.scrollBy({
        left: direction * Math.max(200, scroller.clientWidth - 248),
        behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      }));
    }
  }
  const recordShell = document.querySelector("#recordsSection .table-shell");
  const recordScroller = document.querySelector("#recordsSection .table-scroll");
  function syncRecordOverflowHint() {
    if (!recordShell || !recordScroller) return;
    const max = recordScroller.scrollWidth - recordScroller.clientWidth;
    recordShell.classList.toggle("has-more", max > 1 && max - recordScroller.scrollLeft > 2);
  }
  if (recordScroller) {
    recordScroller.addEventListener("scroll", syncRecordOverflowHint, { passive: true });
    window.addEventListener("resize", syncRecordOverflowHint);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(syncRecordOverflowHint);
    if (window.ResizeObserver) {
      const ro = new ResizeObserver(syncRecordOverflowHint);
      ro.observe(recordScroller);
      const recTbl = recordScroller.querySelector("table");
      if (recTbl) ro.observe(recTbl);
    }
  }
  bindColumnDrop($("columnPool"), true);
  bindColumnDrop(scroller);
  // 只有確實放到網頁中、表格外時移除；取消拖曳不影響欄位。
  document.addEventListener("dragover", e => {
    if (!draggedColumn || e.target.closest("#stocks .table-scroll")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
  });
  document.addEventListener("drop", e => {
    if (!draggedColumn || e.target.closest("#stocks .table-scroll")) return;
    e.preventDefault();
    const key = draggedColumn;
    draggedColumn = null;
    document.querySelectorAll(".drop-active, .is-dragging").forEach(el => el.classList.remove("drop-active", "is-dragging"));
    changeColumn(key, null, true);
  });


  function applyFilters() {
    const terms = [...new Set(state.q.toLowerCase().split(/[\s\u3000]+/u).filter(Boolean))];
    capHits = new Set();
    // 純數字搜尋且已命中某支股票代號時，不再用法說會全文把其他股票加進來
    // （避免來源網址裡的數字片段誤中，例如 6875 命中迅得 6438 的 1458 新聞網址）
    const qTrim = state.q.replace(/^[\s\u3000]+|[\s\u3000]+$/gu, "");
    const skipCapForNumericCode = /^[0-9]+$/.test(qTrim) && state.rows.some((r) => r.c.includes(qTrim));
    // 非純代號搜尋且法說會索引尚未載入時，先等索引載入完成再由 ensureCapIndex 重跑篩選，避免 AND 短暫顯示 0 檔
    if (terms.length && !skipCapForNumericCode && capIndex === null) {
      $("count").textContent = "載入法說會索引中…";
      state.waiting = true;
      ensureCapIndex();
      return;
    }
    state.waiting = false;
    const isAnd = state.searchMode === "and";
    const hadHits = !!hitCounts;
    if (terms.join("\n") !== hitTerms.join("\n")) picked.clear();
    hitTerms = terms;
    hitCounts = terms.length ? new Map() : null;
    let v = state.rows.filter((r) => {
      if (state.filterMarket && r.m !== state.filterMarket) return false;
      if (state.industry && r.i !== state.industry) return false;
      if (state.tag && !allTagsOf(r.c).includes(state.tag)) return false;
      // 空白分隔的條件依 searchMode 採 OR（任一符合）或 AND（全部符合）；市場、產業與標籤篩選仍同時適用。
      if (terms.length) {
        const code = (r.c || "").toLowerCase();
        const name = (r.n || "").toLowerCase();
        const tags = allTagsOf(r.c).map((t) => t.toLowerCase());
        const hitBasic = (q) => code.includes(q) || name.includes(q) || tags.some((t) => t.includes(q));
        const basicMatched = isAnd ? terms.every(hitBasic) : terms.some(hitBasic);
        if (!basicMatched) {
          // 基礎欄位（代號、名稱、業務標籤）不足以命中時，再比對法說會重點
          if (skipCapForNumericCode) return false;
          const cap = capIndex && capIndex[r.c];
          if (!cap) return false;
          const fullMatched = isAnd
            ? terms.every((q) => hitBasic(q) || cap.includes(q))
            : terms.some((q) => cap.includes(q));
          if (!fullMatched) return false;
          capHits.add(r.c);
        }
        const texts = [code, name, ...tags, (!skipCapForNumericCode && capIndex && capIndex[r.c]) || ""];
        const each = terms.map((q) => texts.reduce((n, t) => n + timesIn(t, q), 0));
        hitCounts.set(r.c, { each, total: each.reduce((a, b) => a + b, 0) });
      }
      return true;
    });
    if (hadHits !== !!hitCounts) {   // 出現次數欄剛出現或剛收起：表頭與手機排序選單跟著換
      $("tbl").classList.toggle("has-hits", !!hitCounts);
      fillSortMobile();
      syncSortUI();
    }
    // 依序比對每個排序條件，先分出勝負的那個決定順序
    const sorts = activeSorts();
    v.sort((a, b) => {
      for (const s of sorts) {
        const x = valueOf(a, s.k), y = valueOf(b, s.k);
        if (x == null && y == null) continue;
        if (x == null) return 1;        // 無資料一律排最後
        if (y == null) return -1;
        const d = (typeof x === "string" || typeof y === "string")
          ? String(x).localeCompare(String(y), "zh-Hant") * s.dir
          : (x - y) * s.dir;
        if (d) return d;
      }
      return 0;
    });
    state.view = v;
    renderBody();
  }

  /** 手機用：一檔一張卡，重點指標直接攤開，不必左右拖 */
  function stockCard(r) {
    const ts = tagsOf(r.c);
    const tags = ts.length
      ? ts.map((t) => `<button type="button" class="tag${state.tag === t ? " is-active" : ""}" data-tag="${esc(t)}">${esc(t)}</button>`).join("")
      : (r.i ? `<button type="button" class="tag ind-tag${state.industry === r.i ? " is-active" : ""}" data-ind="${esc(r.i)}">${esc(r.i)}</button>` : "");
    const rel = relTagHtml(r.c).join("");
    const metrics = visibleCols().filter(c => !["pick", "hits", "c", "n", "i", "p", "cap"].includes(c.k))
      .map(c => [c.k === "priceReturn" ? RETURN_PERIODS[state.returnPeriod] + "漲跌幅%" : (c.sel || c.t), c.get(r)]);
    return `<div class="scard" data-c="${r.c}" role="button" tabindex="0">
      <div class="scard-top">
        ${hitCounts ? `<label class="pick">${pickBox(r)}</label>` : ""}
        <div class="scard-id">
          <div class="scard-name"><span class="nm">${esc(r.n)}</span><span class="mkt">${LABEL[r.m]}</span>${capHitMark(r.c)}</div>
          <div class="scard-code">${hitTotal(r) == null ? "" : `<span class="scard-hits" title="${esc(hitDetail(r))}">出現 ${hitTotal(r)} 次${hitTerms.length > 1 ? `（${hitCounts.get(r.c).each.join("＋")}）` : ""}</span>`}${r.c}</div>
        </div>
        <div class="scard-price">
          ${state.selectedColumns.includes("p") ? `<div class="p">${fmt(r.p) ?? "—"}${priceDay(r)}</div>` : ""}
          ${state.selectedColumns.includes("cap") ? `<div class="cap">市值 ${human(r.cap) ?? "—"}</div>` : ""}
        </div>
      </div>
      ${tags || rel ? `<div class="scard-tags">${tags}${rel}</div>` : ""}
      <div class="scard-metrics">
        ${metrics.map(([k, v]) => `<div class="m"><div class="mk">${k}</div><div class="mv">${v}</div></div>`).join("")}
      </div>
    </div>`;
  }

  function renderTagMembers() {
    const box = $("tagMembers");
    if (!box) return;
    if (!state.tag) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    const list = state.view;
    box.hidden = false;
    box.innerHTML = `<div class="tm-head">業務標籤「<strong>${esc(state.tag)}</strong>」：${list.length} 檔</div>`
      + (list.length
        ? `<div class="tm-list">${list.map((r) =>
            `<button type="button" class="tag tm-chip" data-c="${esc(r.c)}"><span class="gm-code">${esc(r.c)}</span><span class="gm-name">${esc(r.n)}</span></button>`
          ).join("")}</div>`
        : `<div class="tm-empty">目前篩選條件下沒有符合的個股。</div>`);
    box.querySelectorAll(".tm-chip").forEach((btn) =>
      btn.addEventListener("click", () => openStock(btn.dataset.c))
    );
  }

  function renderBody() {
    const slice = state.view.slice(0, state.shown);

    $("tbody").innerHTML = MOBILE.matches ? "" : slice
      .map((r, rowIndex) => `<tr data-row="${rowIndex + 1}" data-c="${r.c}">${visibleCols().map((c) => `<td data-row="${rowIndex + 1}" class="${c.cls || ""}">${c.get(r) ?? '<span class="na">—</span>'}</td>`).join("")}</tr>`)
      .join("");
    $("cards").innerHTML = MOBILE.matches ? slice.map(stockCard).join("") : "";
    const primary = activeSorts()[0];
    const label = COLS.find(c => c.k === primary.k)?.t || "";
    const summary = [state.searchMode === "and" ? "AND" : "", LABEL[state.filterMarket],
      label + (primary.dir > 0 ? " ↑" : " ↓")];
    $("stockFilters").textContent = "篩選與排序　" + summary.filter(Boolean).join(" · ");

    const active = state.tag || state.industry;
    $("count").innerHTML = active
      ? `<button type="button" class="clear-filter" id="clearFilter">${esc(active)} ✕</button> ${state.view.length} 檔`
      : `${state.view.length} 檔`;
    const cf = $("clearFilter");
    if (cf) cf.addEventListener("click", () => {
      state.tag = ""; state.industry = ""; $("industry").value = "";
      state.shown = 200; applyFilters();
    });

    renderTagMembers();
    syncPicks();

    $("more").hidden = state.view.length <= state.shown;
    syncOverflowHint();
    requestAnimationFrame(syncOverflowHint);

    // 點標籤是篩選，不是打開個股。再點一次同一個就取消。
    const onPick = (el, code) => (e) => {
      const pick = e.target.closest(".pick");   // 勾選框：不打開個股；點到框外的空白也算勾選
      if (pick) { if (e.target === pick && pick.matches("td")) pick.querySelector("input").click(); return; }
      const tag = e.target.closest(".tag");
      if (tag) {
        e.stopPropagation();
        if (tag.dataset.tag !== undefined) {
          state.tag = state.tag === tag.dataset.tag ? "" : tag.dataset.tag;
          state.industry = "";
        } else {
          state.industry = state.industry === tag.dataset.ind ? "" : tag.dataset.ind;
          state.tag = "";
        }
        $("industry").value = state.industry;
        state.shown = 200;
        applyFilters();
        return;
      }
      openStock(code);
    };

    $("tbody").querySelectorAll("tr").forEach((tr) =>
      tr.addEventListener("click", onPick(tr, tr.dataset.c)));

    $("cards").querySelectorAll(".scard").forEach((el) => {
      el.addEventListener("click", onPick(el, el.dataset.c));
      el.addEventListener("keydown", (e) => {
        if (e.target.closest(".pick")) return;
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openStock(el.dataset.c); }
      });
    });
  }

  // ---------------------------------------------------------------- 個股面板（stock-panel.js）
  // 個股網址是「首頁網址＋代號」，例如 …/tw-stock-valuation/6919。這個路徑沒有實體檔案，
  // 直接打開或重新整理時由 404.html 轉到 ?stock=代號，本頁再把網址改回 …/代號（見啟動段）。
  // 從列表點開是 pushState，所以上一頁只會關閉面板；關閉鈕、Esc、點背景則回到開面板前的那一筆歷史。
  let panel = null;   // 開著的面板 { code, drop }
  let opening = null; // 載入中的代號

  function openStock(code) {
    window.openStock = openStock;
    if (stockInUrl() !== code) history.pushState({ stock: code }, "", HOME + code);
    return showStock(code);
  }

  /** 離開 …/代號：從列表開的就回上一頁，直接開連結進來的則改寫網址 */
  function leaveStock() {
    if (!stockInUrl()) return;
    if (history.state && history.state.stock) history.back();
    else history.replaceState(null, "", HOME + (shownPage === "stocks" ? "" : `#${shownPage}`));
  }

  /** 收掉面板但不動網址 */
  function dropPanel() {
    if (panel) panel.drop();
  }

  async function showStock(code) {
    if (opening === code || (panel && panel.code === code)) return;
    dropPanel();
    opening = code;
    let h = null;
    const me = { code, drop() { if (panel === me) panel = null; me.quiet = true; h.close(); } };
    try {
      h = await SP.open(code, {
        onRecordBadge(kind) {
          state.recordKind = kind; state.recordShown = 50; state.recordSort = null;
          if ($("recordKind").options.length > 1) $("recordKind").value = kind;
          // 榜單另記一筆歷史，回上一頁會回到這個面板
          dropPanel();
          history.pushState(null, "", `${HOME}#records`);
          showPage();
        },
        onClose() {
          if (me.quiet) return;
          panel = null;
          leaveStock();
        },
      });
    } finally {
      if (opening === code) opening = null;
    }
    if (!h) { if (stockInUrl() === code) leaveStock(); return; }
    if (stockInUrl() !== code) { me.drop(); return; } // 載入期間已按上一頁或改開別檔
    panel = me;
  }

  /** 以 …/代號（經 404.html 轉來）或舊的 ?stock=代號 進站時，直接打開該股，網址統一成 …/代號 */
  function openFromUrl() {
    const code = new URLSearchParams(location.search).get("stock");
    if (!code) return;
    const known = state.rows.some((r) => r.c === code);
    history.replaceState(null, "", HOME + (known ? code : location.hash));
    if (known) showStock(code);
    else toast(`找不到股票代碼 ${code.slice(0, 12)}`, 5000);
  }

  window.addEventListener("popstate", () => {
    const code = stockInUrl();
    if (code) showStock(code);
    else dropPanel();
  });

  // ---------------------------------------------------------------- 給 invest-sim.js、invest-backtest.js 用
  window.InvestApp = {
    rows: () => state.rows,
    row: (code) => state.rowByCode && state.rowByCode.get(code),
    openStock,
    /** 首頁要放進策略回測的個股與條件說明：有搜尋時是勾選的（searched 為 true），沒搜尋時是目前列出的全部；搜尋還沒跑完回 null */
    view() {
      if (state.waiting) return null;
      const q = state.q.trim().split(/[\s\u3000]+/u).filter(Boolean);
      const label = [q.length ? `搜尋「${q.join(state.searchMode === "and" ? " 且 " : " 或 ")}」` : "",
        LABEL[state.filterMarket], state.industry, state.tag ? `標籤「${state.tag}」` : ""].filter(Boolean).join("、");
      const all = state.view.map((r) => r.c), codes = hitCounts ? pickedCodes() : all;
      return { codes, searched: !!hitCounts, label: (label || "全部個股") + (codes.length < all.length ? `勾選 ${codes.length} 檔` : "") };
    },
    /** 換到某一頁；個股面板開著就先收掉 */
    go(page) {
      dropPanel();
      if (stockInUrl() || pageInHash() !== page) history.pushState(null, "", `${HOME}#${page}`);
      showPage();
    },
    /** 換頁時呼叫 f(頁名)；資料已載入的話立刻先呼叫一次 */
    onPage(f) { pageListeners.push(f); if (started) f(shownPage); },
  };

  bindPicks();

  // ---------------------------------------------------------------- 事件
  /** attr = data-* 屬性名，key = state 上的欄位名 */
  function bindSeg(id, attr, key, after) {
    const seg = $(id);
    const buttons = [...seg.querySelectorAll("button")];
    seg.style.setProperty("--n", buttons.length);
    const paint = () => {
      const i = buttons.findIndex((b) => b.getAttribute("aria-pressed") === "true");
      seg.style.setProperty("--i", Math.max(0, i));
    };
    buttons.forEach((b) =>
      b.addEventListener("click", () => {
        buttons.forEach((x) => x.setAttribute("aria-pressed", "false"));
        b.setAttribute("aria-pressed", "true");
        paint();
        state[key] = b.dataset[attr];
        after();
      })
    );
    paint();
  }

  // ---------------------------------------------------------------- 漲跌幅排行：自訂日期區間
  // 第一次點「自訂」才載入 data/closes/；計算在 mover-range.js
  const range = { index: null, months: {}, result: null, message: "", job: 0 };

  async function openRange() {
    if (!range.index) {
      range.message = "收盤價載入中…";
      renderMovers();
      const index = await getJSON("data/closes/index.json", null);
      if (!index?.dates?.length) {
        range.message = "收盤價載入失敗，請稍後再點一次「自訂」。";
        renderMovers();
        return;
      }
      if (!range.index) {
        range.index = index;
        const { dates } = index, last = dates[dates.length - 1];
        $("rangeHint").textContent = `可選 ${dates[0]} 到 ${last}`
          + (index.esbFrom > dates[0] ? `，興櫃從 ${index.esbFrom} 開始有資料。` : "。");
        for (const id of ["rangeStart", "rangeEnd"]) {
          $(id).min = dates[0];
          $(id).max = last;
        }
        // 預設近 60 個交易日：比固定的 30 天長，三個市場都有資料
        $("rangeStart").value = dates[Math.max(0, dates.length - 61)];
        $("rangeEnd").value = last;
      }
    }
    applyRange();
  }

  async function applyRange() {
    const job = ++range.job;
    const show = (message, result = null) => {
      if (job !== range.job) return;
      range.message = message;
      range.result = result;
      renderMovers();
    };
    const { index } = range, { dates } = index;
    const from = $("rangeStart").value, to = $("rangeEnd").value;
    if (!from || !to) return show("請選擇開始和結束日期。");
    if (from >= to) return show("開始日期要早於結束日期。");
    if (from < dates[0]) return show(`開始日期最早可以選 ${dates[0]}。`);
    if (to > dates[dates.length - 1]) return show(`結束日期最晚可以選 ${dates[dates.length - 1]}。`);
    const start = MoverRange.indexOnOrBefore(dates, from), end = MoverRange.indexOnOrBefore(dates, to);
    if (start === end) return show("這段期間沒有交易日，請把區間拉長。");

    const need = MoverRange.monthsFor(dates, start, end);
    if (need.some((m) => !range.months[m])) show("收盤價載入中…");
    await Promise.all(need.filter((m) => !range.months[m]).map(async (m) => {
      const month = await getJSON(`data/closes/${m}.json?v=${index.months[m]}`, null);
      if (month?.dates) range.months[m] = month;
    }));
    if (need.some((m) => !range.months[m])) return show("收盤價載入失敗，請再選一次日期。");
    show("", MoverRange.compute({ index, months: range.months, rows: state.rows, tagsOf, start, end }));
  }

  /** 自訂區間的說明文字：實際採用的交易日、未列入的檔數。 */
  function rangeNote(p) {
    const moved = p.from !== $("rangeStart").value || p.to !== $("rangeEnd").value;
    const skipped = p.skipped[state.moverMarket];
    return `以 <strong>${p.from}</strong> 收盤為基準，比到 <strong>${p.to}</strong>，共 ${p.days} 個交易日。`
      + (moved ? "選到休市日時，改用前一個交易日。" : "")
      + "股價未還原權息。"
      + (skipped ? `另有 ${skipped} 檔${LABEL[state.moverMarket]}股票在期間內有分割、減資或除權等價格斷層，未列入。` : "");
  }

  // ---------------------------------------------------------------- 漲跌幅排行：內部人與大股東增減
  // 計算在 holder-change.js。內部人資料開站時已載入；集保近 13 週一個檔，
  // 期間更早時才另外載入畫面上那幾檔的逐週檔。
  const HC = HolderChange;
  const signed = (v, d) => (v > 0 ? "+" : "") + v.toLocaleString("zh-TW", { maximumFractionDigits: d, minimumFractionDigits: d === 2 && Math.abs(v) < 100 && !Number.isInteger(v) ? 2 : 0 });
  const signOf = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
  const NO_DATA = '<span class="na" title="沒有資料，不是沒有增減">—</span>';

  function insiderChanges(codes, from, to) {
    const latest = state.insider.irb110Latest;
    return new Map(codes.map((c) => [c, HC.insider(insiderOf(c).holding?.series, from, to, latest)]));
  }

  async function bigChanges(codes, from, to) {
    const hist = await getJSON("data/tdcc_history.json", null);
    const recent = hist?.dates?.length && from >= hist.dates[0];
    const points = await Promise.all(codes.map(async (c) => {
      if (recent) return (hist.r[c] || []).map((v, i) => [hist.dates[i], v]);
      const doc = await getJSON(`data/tdcc_weekly/${c}.json`, null);
      const at = doc?.cols?.indexOf("p400");
      return at > 0 ? doc.w.map((w) => [w[0], w[at]]) : [];
    }));
    return {
      big: new Map(codes.map((c, i) => [c, HC.big(points[i], from, to)])),
      // 多數個股的資料起點；近 13 週的檔案不是完整歷史，不能當起點
      start: recent ? null : HC.mode(points.map((ps) => ps.find((x) => x[1] != null)?.[0])),
    };
  }

  /** 和標題區間不同的個股，把自己的區間寫在數字旁邊。 */
  const ownSpan = (r, common) =>
    r.from === common.from && r.to === common.to ? "" : `<small>${HC.spanText(r)}</small>`;

  function insiderChangeHtml(r, common) {
    if (!r) return NO_DATA;
    const tip = `${HC.spanText(r)}內部人增減 ${signed(r.v, 3)} 張（集中市場買賣＋員工股/RSU）`
      + (r.rsu ? `\n其中員工股/RSU ${signed(r.rsu, 3)} 張` : "")
      + (r.unverified ? "\n注意：申報明細加總與月報總額不符" : "");
    return `<span class="${signOf(r.v)}" title="${esc(tip)}">${signed(r.v, Math.abs(r.v) >= 100 ? 0 : 2)}${r.unverified ? "＊" : ""}</span>`
      + ownSpan(r, common) + (r.rsu ? "<small>含員工股</small>" : "");
  }

  function bigChangeHtml(r, common) {
    if (!r) return NO_DATA;
    const tip = `400 張以上持股：${r.from} ${fmt(r.a)}% → ${r.to} ${fmt(r.b)}%`;
    return `<span class="${signOf(r.v)}" title="${esc(tip)}">${r.v > 0 ? "+" : ""}${fmt(r.v)}</span>` + ownSpan(r, common);
  }

  const holderCells = (code) =>
    `<span class="holds"><span class="hold"><i>內部人</i><span class="hchg" data-ins="${esc(code)}"></span></span>`
    + `<span class="hold"><i>大股東</i><span class="hchg" data-big="${esc(code)}"></span></span></span>`;

  /** 填入清單裡的兩種增減，回傳標題要用的比較區間；清單在載入途中被重畫時回傳 null。 */
  async function fillHolders(box, codes, from, to) {
    const cells = (kind) => [...box.querySelectorAll(`[data-${kind}]`)];
    const insCells = cells("ins"), bigCells = cells("big");
    const ins = insiderChanges(codes, from, to);
    const insSpan = HC.commonSpan(ins.values());
    insCells.forEach((el) => { el.innerHTML = insiderChangeHtml(ins.get(el.dataset.ins), insSpan); });
    const { big, start } = await bigChanges(codes, from, to);
    if (bigCells[0] && !bigCells[0].isConnected) return null;
    const bigSpan = HC.commonSpan(big.values());
    bigCells.forEach((el) => { el.innerHTML = bigChangeHtml(big.get(el.dataset.big), bigSpan); });
    return { ins, big, start, insSpan, bigSpan };
  }

  let insiderFirst;   // 內部人單月增減最早的月份（全站）
  function insiderStart() {
    if (insiderFirst === undefined) {
      insiderFirst = null;
      for (const s of Object.values(state.insider.stocks)) {
        const m = (s.holding?.series || []).find((x) => x[2] != null)?.[0];
        if (m && (!insiderFirst || m < insiderFirst)) insiderFirst = m;
      }
    }
    return insiderFirst;
  }

  /** 排行與族群成分股下方的說明：兩個數字的意思，以及這段期間實際用到哪些資料。 */
  function holderNote({ ins, big, start: weekStart, bigSpan }, from, to) {
    const latest = state.insider.irb110Latest, start = insiderStart();
    const [first, last] = HC.monthSpan(from, to);
    const out = ["內部人是董監事與經理人的市場買賣加員工股，只有整月合計，會含所選期間以外的日子；大股東是 400 張以上持股占集保庫存的比例，每週一筆。"];
    if (!latest || !start) out.push("內部人資料目前載入不到。");
    else if (first > latest) out.push(`這段期間的內部人月報還沒公布，先列最近公布的 ${HC.short(latest, to)}。`);
    else if (last < start) out.push(`內部人增減從 ${start} 開始才有，這段期間沒有數字。`);
    else {
      if (first < start) out.push(`內部人增減從 ${start} 開始才有，更早的月份沒有算進去。`);
      if (last > latest) out.push(`${HC.short(last)}的內部人月報還沒公布，只算到 ${HC.short(latest)}。`);
    }
    const bigs = [...big.values()].filter(Boolean);
    if (weekStart && weekStart > from) {
      out.push(`大股東資料多數個股從 ${weekStart} 開始，${weekStart < to ? "更早的沒有算進去" : "這段期間沒有數字"}。`);
    }
    if (bigs.some((r) => r.outside)) out.push("這段期間沒有新一週的集保資料，先列最近一週。");
    if (bigs.some((r) => r.from !== bigSpan.from || r.to !== bigSpan.to)) out.push("大股東數字旁標了日期的個股，資料起訖和其他個股不同。");
    if ([...ins.values()].some((r) => r?.unverified)) out.push("＊申報明細與月報總額不符，請以官方為準。");
    if ([...ins.values(), ...big.values()].some((r) => !r)) out.push("「—」是沒有資料，不是沒有增減。");
    return out.join("");
  }

  const insHead = (span) => (span ? HC.spanText(span) : "無資料");

  // 排行的內部人、大股東兩欄預設收合，按標題的箭頭一起展開；展開時才載入集保資料
  let rankHoldsShown = false;
  let loadRankHolds = null;   // 目前這份排行還沒填的兩欄；填過或沒有排行時是 null

  function showRankHolds() {
    const btn = $("rankHoldsBtn");
    $("rankCard").classList.toggle("holds-shown", rankHoldsShown);
    btn.setAttribute("aria-expanded", String(rankHoldsShown));
    btn.title = `${rankHoldsShown ? "隱藏" : "顯示"}內部人與大股東增減`;
    if (!rankHoldsShown || !loadRankHolds) return;
    const load = loadRankHolds;
    loadRankHolds = null;
    load();
  }

  // ---------------------------------------------------------------- 漲跌幅排行
  function renderMovers() {
    const mv = state.movers;
    const note = $("moversNote");
    const custom = state.period === "custom";
    $("rangeBox").hidden = !custom || !range.index;
    $("rankHead").hidden = true;
    $("rankNote").textContent = $("rankHeadIns").textContent = $("rankHeadBig").textContent = "";
    loadRankHolds = null;
    if (custom && !range.result) {
      note.textContent = range.message;
      $("groupBars").innerHTML = "";
      $("rankList").innerHTML = "";
      return;
    }
    if (!custom && (!mv || !mv.periods || !Object.keys(mv.periods).length)) {
      note.textContent = "漲跌幅資料尚未產生 —— 到 GitHub 的 Actions 頁執行一次「每日更新」即可。";
      $("groupBars").innerHTML = "";
      $("rankList").innerHTML = "";
      return;
    }
    if (!custom && !mv.periods[state.period]) state.period = Object.keys(mv.periods)[0];
    const p = custom ? range.result : mv.periods[state.period];
    const from = p.from, to = custom ? p.to : mv.asOf;
    const down = state.moverDir === "down";
    const isNew = state.moverGroupVer === "new";
    const word = down ? "跌幅" : "漲幅";
    const marketGroups = p.groupsByMarket && p.groupsByMarket[state.moverMarket];
    const groupSrc = marketGroups || p;
    const marketLabel = LABEL[state.moverMarket] || "";
    const baseGroupTitle = `${custom ? "這段期間" : "最近"}在${down ? "跌" : "漲"}什麼`;
    $("groupTitle").textContent = marketGroups && marketLabel
      ? `${baseGroupTitle} · ${marketLabel}`
      : baseGroupTitle;
    $("groupNote").textContent = isNew
      ? (down
          ? "依法說會重點的新領域主題分組，取成分股漲跌幅的後 25% 分位（P25）由低到高排序。"
          : "依法說會重點的新領域主題分組，取成分股漲跌幅的前 25% 分位（P75）由高到低排序。")
      : (down
          ? "依業務標籤分組，取組內漲跌幅中位數由低到高排序。中位數要多數成員一起跌才會低，一檔重挫拉不動。"
          : "依業務標籤分組，取組內漲跌幅中位數由高到低排序。中位數要多數成員一起漲才會高，一檔飆股拉不動。");

    note.innerHTML = custom ? rangeNote(p) : `以 <strong>${p.from}</strong> 收盤為基準，比到 <strong>${mv.asOf}</strong>，`
      + `共 ${p.days} 個交易日。`
      + (p.counts.esb ? "" : "<strong>興櫃的中長天期漲跌幅要等資料累積</strong>——官方沒有整批的興櫃歷史每日行情端點，只能從本站開始逐日收集。");

    // 自訂區間選到興櫃資料起始日之前：說清楚是沒有資料，不是沒有漲跌
    const noEsb = custom && state.moverMarket === "esb" && !p.counts.esb
      ? `興櫃收盤價從 ${range.index.esbFrom} 開始才有，請把開始日期改到這天或之後。` : "";

    // ---- 族群長條（手風琴展開成員股票） ----
    if (!state.rowByCode || state.rowByCode.size !== state.rows.length) {
      state.rowByCode = new Map(state.rows.map((r) => [r.c, r]));
    }
    const rawGroups = isNew
      ? (down ? groupSrc.newAreaGroupsDown : groupSrc.newAreaGroups)
      : (down ? groupSrc.groupsDown : groupSrc.groups);
    const metricOf = (g) => (isNew ? (g.q ?? g.med) : g.med);
    const filteredGroups = (Array.isArray(rawGroups) ? rawGroups : [])
      .filter(g => metricOf(g) != null && (!isNew || (g.n ?? g.members?.length) >= 3));
    const gs = isNew ? filteredGroups : filteredGroups.slice(0, 12);
    const maxAbs = Math.max(...gs.map((g) => Math.abs(metricOf(g))), 1);
    const groupMembersOf = (g) => {
      if (Array.isArray(g.members)) {
        return g.members.map(([code, r]) => ({
          code: String(code),
          name: state.rowByCode.get(String(code))?.n || "",
          r: typeof r === "number" ? r : null,
        }));
      }
      // 舊版 movers.json 無 members 時，退回使用已載入標籤（含新領域）且屬於目前市場的股票
      return state.rows
        .filter((row) => row.m === state.moverMarket && tagsOf(row.c).includes(g.tag))
        .map((row) => ({ code: row.c, name: row.n || "", r: null }));
    };

    const scopePrefix = marketGroups && marketLabel ? `${marketLabel}在` : "";
    const emptyGroupMsg = noEsb || (isNew
      ? (!Array.isArray(rawGroups)
          ? "新領域族群資料要等下一次每日更新產生。"
          : (down
              ? `${scopePrefix}這個期間沒有後 25% 分位下跌的新領域族群。`
              : `${scopePrefix}這個期間沒有前 25% 分位上漲的新領域族群。`))
      : (down && !Array.isArray(groupSrc.groupsDown)
          ? "跌幅族群要等下一次每日更新產生。"
          : `${scopePrefix}這個期間沒有中位數${down ? "下跌" : "上漲"}的族群。`));

    const qTag = down ? "後25%" : "前25%";
    const qTip = down
      ? "成分股漲跌幅的第 25 百分位（後 25% 的股票至少跌這麼多）"
      : "成分股漲跌幅的第 75 百分位（前 25% 的股票至少漲這麼多）";

    const barsEl = $("groupBars");
    barsEl.innerHTML = gs.length
      ? gs.map((g, idx) => {
          const val = metricOf(g);
          const hasQ = isNew && g.q != null;
          const w = (Math.abs(val) / maxAbs) * 100;
          const cls = val >= 0 ? "up" : "down";
          const qHtml = hasQ ? ` <span class="gq">${qTag}</span>` : "";
          const titleAttr = hasQ ? ` title="${qTip}"` : "";
          return `<div class="gitem">
            <button type="button" class="grow${hasQ ? " is-q" : ""}" data-idx="${idx}" data-tag="${esc(g.tag)}" data-w="${w.toFixed(1)}" aria-expanded="false">
              <span class="gname" title="${esc(g.tag)}">${esc(g.tag)}</span>
              <span class="gbar"><span class="gfill ${cls}"></span></span>
              <span class="gval ${val >= 0 ? "pos" : "neg"}"${titleAttr}>${val > 0 ? "+" : ""}${fmt(val, 1)}%${qHtml}</span>
              <span class="gn">${g.n} 檔</span>
            </button>
            <div class="gpanel" hidden></div>
          </div>`;
        }).join("")
      : `<p class="note">${emptyGroupMsg}</p>`;

    // 下一幀才設寬度，讓長條有一次生長動畫
    requestAnimationFrame(() => {
      barsEl.querySelectorAll(".grow").forEach((b) => {
        b.querySelector(".gfill").style.width = b.dataset.w + "%";
      });
    });

    barsEl.querySelectorAll(".grow").forEach((b) =>
      b.addEventListener("click", () => {
        const wasOpen = b.getAttribute("aria-expanded") === "true";
        barsEl.querySelectorAll(".gitem").forEach((item) => {
          item.querySelector(".grow")?.setAttribute("aria-expanded", "false");
          const panel = item.querySelector(".gpanel");
          if (panel) panel.hidden = true;
        });
        if (wasOpen) return;

        const g = gs[Number(b.dataset.idx)];
        const panel = b.closest(".gitem")?.querySelector(".gpanel");
        if (!g || !panel) return;
        const members = groupMembersOf(g);
        panel.innerHTML = `<div class="gpanel-head">${esc(g.tag)} 成分股 ${members.length} 檔<span class="gpanel-span"></span></div>`
          + (members.length
            ? `<div class="gpanel-list">${members.map((m) => {
                const rHtml = m.r == null
                  ? ""
                  : `<span class="gm-r ${m.r > 0 ? "pos" : m.r < 0 ? "neg" : ""}">${m.r > 0 ? "+" : ""}${fmt(m.r, 1)}%</span>`;
                return `<button type="button" class="tag gm-chip" data-c="${esc(m.code)}"><span class="gm-code">${esc(m.code)}</span><span class="gm-name">${esc(m.name)}</span>${rHtml}${holderCells(m.code)}</button>`;
              }).join("")}</div>`
            : `<div class="tm-empty">目前沒有對應的成分股。</div>`)
          + `<p class="note gpanel-note"></p>`
          + `<div class="gpanel-foot"><button type="button" class="gpanel-link">在個股指標查看 →</button></div>`;

        panel.querySelectorAll(".gm-chip").forEach((chip) =>
          chip.addEventListener("click", () => openStock(chip.dataset.c))
        );
        panel.querySelector(".gpanel-link")?.addEventListener("click", () => {
          state.tag = g.tag;
          state.industry = "";
          $("industry").value = "";
          state.shown = 200;
          applyFilters();
          if (location.hash !== "#stocks") location.hash = "#stocks";
          else showPage();
        });

        b.setAttribute("aria-expanded", "true");
        panel.hidden = false;
        fillHolders(panel, members.map((m) => m.code), from, to).then((r) => {
          if (!r) return;
          panel.querySelector(".gpanel-span").textContent =
            `內部人 ${insHead(r.insSpan)}（張），大股東 ${insHead(r.bigSpan)}（百分點）`;
          panel.querySelector(".gpanel-note").textContent = holderNote(r, from, to);
        });
      })
    );

    // ---- 個股排行 ----
    const src = down ? p.losers : p.markets;
    const list = ((src && src[state.moverMarket]) || []).slice(0, 25);
    $("rankTitle").textContent = `${LABEL[state.moverMarket]}${word}排行`;
    $("rankList").innerHTML = list.length
      ? list.map((s) => {
          const tags = MOBILE.matches ? [...new Set([...(s.t || []), ...tagsOf(s.c)])] : s.t;
          const ts = tags?.length ? tags : (s.i ? [s.i] : []);
          return `<li data-c="${s.c}">
            <div class="rinfo">
              <div class="rhead"><span class="rc">${s.c}</span><span class="rn">${esc(s.n)}</span></div>
              ${ts.length ? `<div class="rt">${ts.map((t) => `<span class="tag static">${esc(t)}</span>`).join("")}</div>` : ""}
            </div>
            <span class="rr ${s.r >= 0 ? "pos" : "neg"}">${s.r > 0 ? "+" : ""}${fmt(s.r, 1)}%</span>
            ${holderCells(s.c)}
          </li>`;
        }).join("")
      : `<li class="empty">${noEsb || (down && !src ? "跌幅排行要等下一次每日更新產生。" : `${LABEL[state.moverMarket]}在這個期間沒有${down ? "下跌" : "上漲"}的個股。`)}</li>`;
    $("rankList").querySelectorAll("li[data-c]").forEach((li) =>
      li.addEventListener("click", () => openStock(li.dataset.c))
    );
    // 開站時各分頁都會先畫一次；沒在看這一頁就不載入集保資料
    if (!list.length || $("moversSection").hidden) return;
    $("rankHeadWord").textContent = word;
    $("rankHead").hidden = false;
    loadRankHolds = async () => {
      $("rankHeadIns").textContent = $("rankHeadBig").textContent = "…";
      const r = await fillHolders($("rankList"), list.map((s) => s.c), from, to);
      if (!r) return;
      $("rankHeadIns").textContent = insHead(r.insSpan);
      $("rankHeadBig").textContent = insHead(r.bigSpan);
      $("rankNote").textContent = holderNote(r, from, to);
    };
    showRankHolds();
  }

  // ---------------------------------------------------------------- 創新高／新低榜
  const RECORD_KINDS = SP.RECORD_KINDS;

  async function ensureRecords() {
    if (!state.records) state.records = await SP.ensureRecords();
    return state.records;
  }

  async function loadRecords() {
    if ($("recordKind").options.length > 1) return renderRecords();
    await ensureRecords();
    const sel = $("recordKind");
    sel.innerHTML = Object.entries(RECORD_KINDS).map(([k, [t]]) =>
      `<option value="${k}">${esc(t)}（${(state.records.counts || {})[k] ?? 0}）</option>`).join("");
    sel.value = state.recordKind;
    renderRecords();
  }

  // 各榜單自己的欄位；其後接個股指標的同名欄位（數值與格式一致）
  // 可選欄位：預設不顯示，像個股指標一樣點選或拖入表格才加入
  const RECORD_EXTRA = ["p", "cap", "pe", "ps", "rev_yoy", "rev_cum", "contract_yoy", "customer_receipts_yoy", "net_yoy", "rev_note"];
  const TEXT_KEYS = new Set(["c", "n", "tags", "period", "prevPeriod", "rev_note"]);
  const RECORD_RETURN = Object.entries(RETURN_PERIODS);
  const recordReturnOf = (c) => (performanceOf(c).returns || {})[state.recordReturn] ?? null;
  const noteText = (r) => String((r.rev && r.rev.note) || state.revenueNotes[r.c]?.note || "").trim() || null;

  function recordColumns(kind, unit) {
    const num = (k, t, d = 2, f = null) => ({ k, t, val: (it) => it[k] ?? null,
      get: (it) => it[k] == null ? '<span class="na">—</span>' : esc(f ? f(it[k]) : fmt(it[k], d)) });
    const metric = {
      price_high: "收盤價", price_low: "收盤價", gpm_high: "毛利率%", opm_high: "營業利益率%",
      npm_high: "淨利率%", revenue_high: "單月營收", contract_high: "合約負債",
    }[kind];
    const prevWord = kind === "price_low" ? "前低" : "前高";
    let own;
    if (unit === "ps") {
      own = [num("v", "目前 P/S"), num("q95", "P95 上界"), num("q05", "P5 下界"), num("max", "歷史最高")];
    } else if (unit === "amt") {
      own = [num("v", metric, 0, human), num("prev", prevWord, 0, human),
        { k: "prevPeriod", t: `${prevWord}期別`, val: (it) => it.prevPeriod, get: (it) => esc(it.prevPeriod || "—") }];
    } else if (unit === "pct") {
      own = [num("v", metric), num("prev", `${prevWord}%`),
        { k: "prevPeriod", t: `${prevWord}期別`, val: (it) => it.prevPeriod, get: (it) => esc(it.prevPeriod || "—") }];
    } else {
      own = [num("v", metric), num("prev", prevWord),
        { k: "period", t: `${prevWord}日期`, val: (it) => it.period, get: (it) => esc(it.period || "—") }];
    }
    const extras = RECORD_EXTRA.map((k) => {
      const col = COLS.find((c) => c.k === k);
      if (k === "cap") return { k, t: "市值", extra: true, val: (it) => it.cap ?? null, get: (it) => esc(human(it.cap) ?? "—") };
      return { k, t: col.t, cls: col.cls, extra: true,
        val: (it, r) => (k === "rev_note" ? noteText(r) : valueOf(r, k)),
        get: (it, r) => col.get(r) ?? '<span class="na">—</span>' };
    });
    return [
      { k: "c", t: "代號", val: (it) => it.c, get: (it) => it.c, fixed: true },
      { k: "n", t: "名稱", val: (it) => it.n, fixed: true,
        get: (it) => `${esc(it.n)} <span class="tag static">${LABEL[it.m] || ""}</span>` },
      { k: "tags", t: "業務標籤", cls: "ind",
        val: (it) => (tagsOf(it.c)[0] || it.i || null),
        get: (it) => {
          const ts = tagsOf(it.c);
          return ts.length ? `<div class="rec-tags">${ts.map((t) => `<span class="tag static">${esc(t)}</span>`).join("")}</div>`
            : it.i ? `<span class="tag static ind-tag">${esc(it.i)}</span>` : '<span class="na">—</span>';
        }, fixed: true },
      ...own,
      { k: "ret", t: "漲跌幅%", val: (it) => recordReturnOf(it.c), get: (it) => cell(recordReturnOf(it.c), 2, true),
        head: `<select class="return-period" id="recordReturn" aria-label="選擇漲跌幅期間">${RECORD_RETURN.map(([k, t]) =>
          `<option value="${k}"${state.recordReturn === k ? " selected" : ""}>${t}</option>`).join("")}</select>` },
      ...extras,
    ];
  }

  // 代號、名稱、業務標籤固定；其他欄位預設與個股指標相同，都可拖回可選欄位，或從可選欄位點選、拖入
  function visibleRecordColumns(all) {
    return [
      ...all.filter((c) => c.fixed),
      ...state.recordExtra.map((k) => all.find((c) => c.k === k && !c.fixed)).filter(Boolean),
    ];
  }

  function changeRecordColumn(k, remove = false, before = null) {
    const all = recordColumns(state.recordKind, RECORD_KINDS[state.recordKind][2]);
    const col = all.find((c) => c.k === k);
    if (!col || col.fixed) return;
    const next = state.recordExtra.filter((x) => x !== k);
    if (!remove) {
      const at = before ? next.indexOf(before) : -1;
      next.splice(at < 0 ? next.length : at, 0, k);
    }
    state.recordExtra = next;
    renderRecords();
  }

  function mobilePicker(pool, columns, selected, label, toggle) {
    pool.replaceChildren(...columns.map(c => {
      const button = document.createElement("button");
      const active = selected.includes(c.k);
      button.type = "button";
      button.className = "column-chip";
      button.setAttribute("aria-pressed", active);
      button.textContent = (active ? "✓ " : "＋ ") + label(c);
      button.onclick = () => toggle(c.k, active);
      return button;
    }));
  }

  function renderRecordPicker(all, shown) {
    const pool = $("recordPool");
    const on = new Set(shown.map((c) => c.k));
    const avail = all.filter((c) => !c.fixed && !on.has(c.k));
    const meta = $("recordPoolMeta");
    if (meta) meta.textContent = avail.length ? `${avail.length} 項可加入` : "已全部加入";
    if (MOBILE.matches) {
      return mobilePicker(pool, all.filter(c => !c.fixed), state.recordExtra, c => c.t, changeRecordColumn);
    }
    pool.innerHTML = avail.map((c) =>
      `<button type="button" class="column-chip" draggable="true" data-rec-col="${c.k}" aria-label="加入${esc(c.t)}">＋ ${esc(c.t)}</button>`).join("")
      || '<span class="column-empty">所有欄位都已加入；拖曳表頭到此處即可移除</span>';
    pool.querySelectorAll("[data-rec-col]").forEach((el) => {
      el.addEventListener("click", () => changeRecordColumn(el.dataset.recCol));
      el.addEventListener("dragstart", (e) => e.dataTransfer.setData("text/plain", "rec:" + el.dataset.recCol));
    });
  }

  function bindRecordDrop() {
    const keyOf = (e) => { const v = e.dataTransfer.getData("text/plain"); return v.startsWith("rec:") ? v.slice(4) : null; };
    const pool = $("recordPool"), table = document.querySelector("#recordsSection .table-scroll");
    for (const el of [pool, table]) el.addEventListener("dragover", (e) => e.preventDefault());
    pool.addEventListener("drop", (e) => { e.preventDefault(); const k = keyOf(e); if (k) changeRecordColumn(k, true); });
    table.addEventListener("drop", (e) => {
      e.preventDefault();
      const k = keyOf(e); if (!k) return;
      const th = e.target.closest("th.rec-extra");
      changeRecordColumn(k, false, th && th.dataset.k !== k ? th.dataset.k : null);
    });
  }

  function sortRecordsBy(k) {
    const cur = state.recordSort;
    const first = TEXT_KEYS.has(k) ? 1 : -1;
    if (!cur || cur.k !== k) state.recordSort = { k, dir: first };
    else if (cur.dir === first) state.recordSort = { k, dir: -first };
    else {
      state.recordSort = null;
      try { localStorage.removeItem("recordSort:" + state.recordKind); } catch (_) {}
    }
    state.recordShown = 50;
    renderRecords();
  }

  function renderRecords() {
    const rec = state.records;
    if (!rec) return;
    const [title, rule, unit] = RECORD_KINDS[state.recordKind];
    const sortKey = "recordSort:" + state.recordKind;
    if (!state.recordSort) {
      try {
        const saved = JSON.parse(localStorage.getItem(sortKey));
        if (saved && [1, -1].includes(saved.dir)) state.recordSort = saved;
      } catch (_) {}
    }
    const a = rec.asOf || {};
    $("recordsNote").textContent = `股價 ${a.price || "—"}、月營收 ${a.revenue || "—"}、財報 ${a.quarter || "—"}、合約負債 ${a.contract || "—"}。` + (MOBILE.matches ? "" : "點欄位標題排序：第一次由大到小、再點一次由小到大、第三次回到市值排序。");
    if (!state.rowByCode || state.rowByCode.size !== state.rows.length) state.rowByCode = new Map(state.rows.map((r) => [r.c, r]));
    const allCols = recordColumns(state.recordKind, unit);
    const cols = visibleRecordColumns(allCols);
    if (state.recordSort && state.recordSort.k !== "cap" && !cols.some((c) => c.k === state.recordSort.k)) state.recordSort = null;
    try { localStorage.setItem(sortKey, JSON.stringify(state.recordSort)); } catch (_) {}
    const sort = state.recordSort || { k: "cap", dir: -1 };
    const col = cols.find((c) => c.k === sort.k) || { val: (it) => it.cap ?? null };
    renderRecordPicker(allCols, cols);
    const rowOf = (c) => state.rowByCode.get(c) || { c, rev: {} };
    const list = ((rec.lists || {})[state.recordKind] || [])
      .filter((it) => !state.recordMarket || it.m === state.recordMarket)
      .map((it) => ({ it, r: rowOf(it.c), key: col.val(it, rowOf(it.c)) }));
    list.sort((x, y) => {
      if (x.key == null && y.key == null) return 0;
      if (x.key == null) return 1;
      if (y.key == null) return -1;
      return (typeof x.key === "string" || typeof y.key === "string")
        ? String(x.key).localeCompare(String(y.key), "zh-Hant") * sort.dir
        : (x.key - y.key) * sort.dir;
    });
    $("recordTitle").textContent = `${title}（${list.length} 檔）`;
    $("recordRule").textContent = rule;
    $("recordMore").style.display = list.length > state.recordShown ? "" : "none";
    if (MOBILE.matches) {
      $("listPeriod").hidden = !cols.some(c => c.k === "ret");
      const period = $("listReturn");
      period.replaceChildren(...RECORD_RETURN.map(([k, label]) => new Option(label, k)));
      period.value = state.recordReturn;
      period.onchange = () => { state.recordReturn = period.value; renderRecords(); };
      const sortable = cols.some(c => c.k === "cap") ? cols : [...cols, { k: "cap", t: "市值" }];
      MobileList.render(sortable, sort, next => {
        state.recordSort = next;
        state.recordShown = 50;
        renderRecords();
      }, list.slice(0, state.recordShown), ({ it, r }) => {
        const tags = tagsOf(it.c);
        return MobileList.card(esc(it.c), esc(it.n), LABEL[it.m] || "",
          (tags.length ? tags : [it.i].filter(Boolean)).map(esc),
          cols.slice(3).map(c => [c.k === "ret" ? RETURN_PERIODS[state.recordReturn] + c.t : c.t, c.get(it, r)]));
      }, openStock, "目前沒有符合的個股。");
      return;
    }
    $("recordHead").innerHTML = cols.map((c) => {
      const on = state.recordSort && state.recordSort.k === c.k;
      const aria = on ? (state.recordSort.dir > 0 ? "ascending" : "descending") : "none";
      const ind = on ? `<span class="sort-ind" aria-hidden="true">${state.recordSort.dir > 0 ? "↑" : "↓"}</span>` : "";
      return `<th data-k="${c.k}" aria-sort="${aria}"${c.fixed ? "" : ' draggable="true" class="rec-extra"'} title="點一次由大到小、再點一次由小到大、第三次回到市值排序${c.fixed ? "" : "；拖回可選欄位即可移除"}">${esc(c.t)}${ind}${c.head ? `<br>${c.head}` : ""}</th>`;
    }).join("");
    $("recordBody").innerHTML = list.length
      ? list.slice(0, state.recordShown).map(({ it, r }) =>
          `<tr data-c="${it.c}">${cols.map((c) => `<td class="${c.cls || ""}">${c.get(it, r)}</td>`).join("")}</tr>`).join("")
      : `<tr><td colspan="${cols.length}" class="na" style="text-align:left">目前沒有符合的個股。</td></tr>`;

    $("recordHead").querySelectorAll("th").forEach((th) => th.addEventListener("click", (e) => {
      if (!e.target.closest("select")) sortRecordsBy(th.dataset.k);
    }));
    $("recordReturn")?.addEventListener("change", (e) => { state.recordReturn = e.target.value; renderRecords(); });
    $("recordHead").querySelectorAll("th.rec-extra").forEach((th) => th.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData("text/plain", "rec:" + th.dataset.k);
      const picker = $("recordPicker");
      if (picker) picker.open = true;   // 收合時也要能把表頭拖回可選欄位
    }));
    $("recordBody").querySelectorAll("tr[data-c]").forEach((tr) =>
      tr.addEventListener("click", (e) => { if (!e.target.closest("a")) openStock(tr.dataset.c); }));
    syncRecordOverflowHint();
    requestAnimationFrame(syncRecordOverflowHint);
  }

  function draw() { renderMovers(); }

  // 還原上次的搜尋條件模式（預設 OR；不合法的值退回 OR）
  try {
    const savedMode = localStorage.getItem("searchMode");
    if (savedMode === "and" || savedMode === "or") state.searchMode = savedMode;
  } catch (_) {}
  const searchModeSegEl = $("searchModeSeg");
  if (searchModeSegEl) {
    searchModeSegEl.querySelectorAll("button").forEach((b) => {
      b.setAttribute("aria-pressed", b.dataset.mode === state.searchMode ? "true" : "false");
    });
    const idx = [...searchModeSegEl.querySelectorAll("button")].findIndex((b) => b.getAttribute("aria-pressed") === "true");
    searchModeSegEl.style.setProperty("--i", Math.max(0, idx));
  }

  // 還原上次的族群版本（預設舊版；不合法的值退回舊版）
  try {
    const savedGroupVer = localStorage.getItem("moverGroupVersion");
    if (savedGroupVer === "new" || savedGroupVer === "old") state.moverGroupVer = savedGroupVer;
  } catch (_) {}
  const groupVerSegEl = $("groupVerSeg");
  if (groupVerSegEl) {
    groupVerSegEl.querySelectorAll("button").forEach((b) => {
      b.setAttribute("aria-pressed", b.dataset.gver === state.moverGroupVer ? "true" : "false");
    });
    const idx = [...groupVerSegEl.querySelectorAll("button")].findIndex((b) => b.getAttribute("aria-pressed") === "true");
    groupVerSegEl.style.setProperty("--i", Math.max(0, idx));
  }

  // ---------------------------------------------------------------- 啟動
  (async function init() {
    const [meta, market, rows, tags, movers, history, tdcc, performance, revenueNotes, profitGrowth, operating, insider, fxGains, relTags, capital] = await Promise.all([
      getJSON("data/meta.json", null),
      getJSON("data/market.json", null),
      getJSON("data/latest.json", []),
      getJSON("data/tags_merged.json", null).then((t) => (t && Object.keys(t).length ? t : getJSON("data/tags.json", {}))),
      getJSON("data/movers.json", null),
      getJSON("data/market_history.json", null),
      getJSON("data/tdcc.json", null),
      getJSON("data/performance.json", null),
      getJSON("data/revenue_notes.json", {}),
      getJSON("data/profit_growth.json", {stocks:{}}),
      getJSON("data/operating_latest.json", {stocks:{}}),
      getJSON("data/insider_flows.json?v=20261017-irb110", {stocks:{}}),
      getJSON("data/fx_gains.json", {stocks:{}}),
      getJSON("data/relation_tags.json", {stocks:{}}),
      getJSON("data/capital.json", null),
    ]);
    state.meta = meta; state.market = market;
    state.revenueNotes = revenueNotes || {};
    state.profitGrowth = profitGrowth || {stocks:{}};
    state.fxGains = fxGains && fxGains.stocks ? fxGains : {stocks:{}};
    state.operating = operating || {stocks:{}};
    state.insider = insider || {stocks:{}};
    state.rows = rows || []; state.tags = tags || {}; state.movers = movers;
    state.relTags = (relTags && relTags.stocks) || {};
    if (capital && capital.d) state.capital = capital;
    state.rowByCode = new Map(state.rows.map((r) => [r.c, r]));
    state.history = history;
    if (performance && performance.stocks) state.performance = performance;
    SP.setData({ rows: state.rows, tags: state.tags, fxGains: state.fxGains });

    const returnMobile = $("returnPeriodMobile");
    returnMobile.innerHTML = periodOptions();
    returnMobile.addEventListener("change", (e) => changeReturnPeriod(e.target.value));
    if (tdcc && tdcc.d) state.tdcc = tdcc;

    const asof = $("asof");
    if (asof) {
      if (meta?.asOf) {
        const taipei = new Intl.DateTimeFormat("sv-SE", {
          timeZone: "Asia/Taipei", year: "numeric", month: "2-digit", day: "2-digit",
          hour: "2-digit", hourCycle: "h23",
        });
        const parts = Object.fromEntries(taipei.formatToParts().map(p => [p.type, p.value]));
        const today = `${parts.year}-${parts.month}-${parts.day}`;
        const weekday = new Date(today).getUTCDay();
        asof.textContent = `資料日期 ${meta.asOf}`;
        if (weekday >= 1 && weekday <= 5 && Number(parts.hour) >= 17 && meta.asOf < today) {
          const notice = document.createElement("span");
          notice.className = "asof-more";
          notice.textContent = "今日資料尚未公布";
          asof.append(notice);
        }
      } else {
        asof.textContent = "尚無資料";
      }
    }

    if (meta) {
      $("coverage").textContent =
        `共 ${meta.total} 檔：有本益比 ${meta.withPE}、有股價營收比 ${meta.withPS}、有月營收 ${meta.withRevenue}、有財報 ${meta.withFinancials}。`;
    }

    const revenueCoverage = $("revenueCoverage");
    if (revenueCoverage) {
      const months = [...new Set(state.rows.map(r => r.rev?.ym).filter(Boolean))].sort();
      revenueCoverage.textContent = `營收資料月份：${months.join("、") || "尚無資料"}。各公司依申報進度更新；快照更新時間不代表最新營收已公告。`;
    }

    const capitalNote = $("capitalNote");
    if (capitalNote && state.capital.asOf) {
      capitalNote.textContent = `股本是公司登記的實收資本額，含特別股與私募股，資料日 ${state.capital.asOf}；增資、減資要等公司更新基本資料後才會反映。`;
    }

    const review = $("contractReview");
    if (review) {
      const held = state.rows.filter((r) => operatingOf(r.c).contractHold);
      review.hidden = !held.length;
      review.innerHTML = held.length ? `合約負債待確認 ${held.length} 檔，對過財報原文前先不顯示金額：` + held.map((r) => {
        const d = operatingOf(r.c);
        return `<a href="?stock=${r.c}" data-c="${r.c}">${r.c} ${esc(r.n)}</a>（${esc(holdText(d.contractHold, d.contractWhyPeriod))}）`;
      }).join("、") + "。" : "";
      review.querySelectorAll("a").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); openStock(a.dataset.c); }));
    }

    const cov = $("tagCoverage");
    if (cov) cov.textContent = String(Object.keys(state.tags).length);

    const tn = $("tdccNote");
    if (tn) {
      tn.textContent = state.tdcc.date
        ? (state.tdcc.base
            ? `目前為 ${state.tdcc.date} 那一週，月增減是與 ${state.tdcc.base} 相比。`
            : `目前為 ${state.tdcc.date} 那一週；月增減要再累積約四週才會有數字。`)
        : "尚未抓取。";
    }

    const inds = [...new Set(state.rows.map((r) => r.i).filter(Boolean))].sort((a, b) => a.localeCompare(b, "zh-Hant"));
    $("industry").innerHTML = '<option value="">所有產業</option>' + inds.map((i) => `<option>${esc(i)}</option>`).join("");

    renderHead();
    renderColumnPicker();
    draw();
    applyFilters();

    $("q").addEventListener("input", (e) => {
      state.q = e.target.value; state.shown = 200;
      applyFilters();
    });
    $("industry").addEventListener("change", (e) => {
      state.industry = e.target.value; state.tag = ""; state.shown = 200; applyFilters();
    });
    $("more").addEventListener("click", () => { state.shown += 300; renderBody(); });
    bindSeg("searchModeSeg", "mode", "searchMode", () => {
      try { localStorage.setItem("searchMode", state.searchMode); } catch (_) {}
      state.shown = 200;
      applyFilters();
    });
    bindSeg("marketSeg", "market", "filterMarket", () => { state.shown = 200; applyFilters(); });
    bindSeg("periodSeg", "period", "period", () => (state.period === "custom" ? openRange() : renderMovers()));
    for (const id of ["rangeStart", "rangeEnd"]) $(id).addEventListener("change", applyRange);
    bindSeg("moverMarketSeg", "mm", "moverMarket", renderMovers);
    bindSeg("moverDirSeg", "dir", "moverDir", renderMovers);
    $("rankHoldsBtn").addEventListener("click", () => { rankHoldsShown = !rankHoldsShown; showRankHolds(); });
    bindSeg("groupVerSeg", "gver", "moverGroupVer", () => {
      try { localStorage.setItem("moverGroupVersion", state.moverGroupVer); } catch (_) {}
      renderMovers();
    });
    bindSeg("recordMarketSeg", "rm", "recordMarket", () => { state.recordShown = 50; renderRecords(); });
    $("recordKind").addEventListener("change", (e) => { state.recordKind = e.target.value; state.recordShown = 50; state.recordSort = null; renderRecords(); });
    $("recordMore").addEventListener("click", () => { state.recordShown += 100; renderRecords(); });
    bindRecordDrop();
    showPage();

    // 初始渲染後於閒置時背景預先載入面板共用資料；滑鼠移過個股列／卡片／排行／成分股時預先載入該股資料
    const idlePrefetch = () => SP.prefetch();
    if (typeof requestIdleCallback === "function") requestIdleCallback(idlePrefetch, { timeout: 2000 });
    else setTimeout(idlePrefetch, 1500);

    let lastPrefetched = "";
    document.addEventListener("pointerover", (e) => {
      const target = e.target;
      if (!target || !target.closest) return;
      if (target.closest("button[data-tag], button[data-ind]")) return;
      const el = target.closest("#tbody tr[data-c], .scard[data-c], #rankList li[data-c], #recordBody tr[data-c], .tm-chip[data-c], .gm-chip[data-c]");
      const code = el && el.dataset.c;
      if (!code || code === lastPrefetched) return;
      lastPrefetched = code;
      SP.prefetchStock(code);
    }, { passive: true });

    openFromUrl();

    // 桌機／手機切換時重畫圖表尺寸
    MOBILE.addEventListener("change", () => {
      renderColumnPicker();
      renderBody();
      renderRecords();
      draw();
    });
  })();
})();
