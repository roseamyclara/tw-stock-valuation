/* 美股 ETF 排行（etf.html）。計算在 us-etf-core.js，資料在 data/us/etf/。 */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const C = window.EtfCore || EtfCore;
  const BASE = "data/us/etf/";
  const PAGE = 50;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const state = { dir: "up", basis: "price", period: "m1", mp: "y1", group: "", cat: null, lev: "all", q: "", shown: PAGE, from: "", to: "", mfrom: "", mto: "" };
  let ix, splits, byT, result = null, seq = 0;
  const months = {}, years = {}, shards = {};
  let companies = null;

  // 每日價格（網站主人登入後才有，由 us-etf-daily.js 接上）。只放在記憶體，不存進瀏覽器。
  let daily = null; // {to, days, splits, range(symbols, start, end)}
  const extra = {}, fetched = new Map();
  const lastDay = () => (daily ? daily.to : ix.to);
  const tradeDays = () => (daily ? daily.days : ix.days);
  const addExtra = (part) => { for (const [m, f] of Object.entries(C.toMonths(part))) extra[m] = C.mergeMonth(f, extra[m]); };
  /** 這幾個日子附近的每日價格（往前五天，包含當天）。 */
  async function needDaily(days) {
    if (!daily) return;
    const me = daily;
    await Promise.all([...new Set(days)].filter((d) => d >= "2016-01-01").map((d) => {
      if (!fetched.has(d)) {
        fetched.set(d, me.range(ix.etfs.map((e) => e.t), C.addDays(d, -5), d).then((x) => { if (daily === me) addExtra(x); })
          .catch((e) => { fetched.delete(d); throw e; }));
      }
      return fetched.get(d);
    }));
  }
  async function needMonths(list) {
    const need = [...new Set(list)];
    await Promise.all(need.filter((m) => ix.months.includes(m)).map(async (m) => { months[m] ||= await getJSON(`px/${m}.json`); }));
    return need;
  }
  const pick = (need) => Object.fromEntries(need.map((m) => [m, daily ? C.mergeMonth(months[m], extra[m]) : months[m]]).filter(([, f]) => f));
  let guarded = null; // 檢查過斷層的分割紀錄
  async function splitsNow() {
    if (!daily) return splits;
    if (guarded) return guarded;
    await needDaily([daily.to]);
    const need = await needMonths([...C.monthsFor(ix.to, 20), ...C.monthsFor(daily.to, 6)]);
    return (guarded = C.jumpGaps({ etfs: ix.etfs, months: pick(need), splits: C.mergeSplits(splits, daily.splits, ix.to), after: ix.to, to: daily.to }));
  }

  const cache = {};
  const getJSON = (p) => (cache[p] ||= fetch(BASE + p, { cache: "no-cache" }).then((r) => {
    if (!r.ok) throw new Error(`${p} ${r.status}`);
    return r.json();
  }).catch((e) => { delete cache[p]; throw e; }));

  // ------------------------------------------------------------ 主題
  const SUN = '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><circle cx="10" cy="10" r="3.6" stroke="currentColor" stroke-width="1.7"/><path d="M10 1.6v2M10 16.4v2M18.4 10h-2M3.6 10h-2M15.9 4.1l-1.4 1.4M5.5 14.5l-1.4 1.4M15.9 15.9l-1.4-1.4M5.5 5.5 4.1 4.1" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>';
  const MOON = '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M17 12.2A7.4 7.4 0 0 1 7.8 3a7.4 7.4 0 1 0 9.2 9.2Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>';
  const root = document.documentElement, themeBtn = $("themeToggle");
  const COLOR = { light: "#f7f8fb", dark: "#0e1118" };
  const isDark = () => {
    const t = root.getAttribute("data-theme");
    return t === "dark" || (!t && matchMedia("(prefers-color-scheme: dark)").matches);
  };
  const paintTheme = () => {
    themeBtn.innerHTML = isDark() ? SUN : MOON;
    themeBtn.setAttribute("aria-label", isDark() ? "切換為淺色" : "切換為深色");
  };
  themeBtn.addEventListener("click", () => {
    const t = isDark() ? "light" : "dark";
    try { localStorage.setItem("theme", t); } catch (_) {}
    root.setAttribute("data-theme", t);
    document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", t);
    document.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.setAttribute("content", COLOR[t]));
    paintTheme();
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", paintTheme);
  paintTheme();
  const topbar = $("topbar"), toTop = $("toTop");
  const measure = () => root.style.setProperty("--topbar-h", topbar.offsetHeight + "px");
  measure();
  addEventListener("resize", measure);
  addEventListener("scroll", () => { topbar.classList.toggle("is-stuck", scrollY > 8); toTop.classList.toggle("show", scrollY > 900); }, { passive: true });
  toTop.addEventListener("click", () => scrollTo({ top: 0, behavior: "smooth" }));

  // ------------------------------------------------------------ 小工具
  const zhDate = (d) => d ? d.replace(/-/g, "/") : "";
  const short = (d) => d ? `${+d.slice(5, 7)}/${+d.slice(8, 10)}` : "";
  const pct = (v, d = 1) => {
    const x = Number(v.toFixed(Math.abs(v) >= 1000 ? 0 : d)) || 0;
    return `<span class="${x > 0 ? "pos" : x < 0 ? "neg" : ""}">${x > 0 ? "+" : ""}${x.toLocaleString("en-US", { minimumFractionDigits: Math.abs(x) >= 1000 ? 0 : d })}%</span>`;
  };
  const money = (m) => m == null ? "—" : m >= 1e6 ? `${(m / 1e6).toFixed(2)} 兆美元` : m >= 100 ? `${(m / 100).toFixed(m >= 1e4 ? 0 : 1)} 億美元` : `${Math.round(m * 100).toLocaleString("en-US")} 萬美元`;
  const levText = (e) => e.l == null ? "" : e.l < 0 ? (e.l === -1 ? "每日反向" : `每日反向 ${Math.abs(e.l)} 倍`) : `每日 ${e.l} 倍`;
  function seg(id, key, attr, after) {
    const box = $(id);
    const paint = () => [...box.querySelectorAll("button")].forEach((b, i) => {
      const on = b.dataset[attr] === state[key];
      b.setAttribute("aria-pressed", String(on));
      if (on) box.style.setProperty("--i", i);
    });
    box.addEventListener("click", (ev) => {
      const b = ev.target.closest("button");
      if (!b || state[key] === b.dataset[attr]) return;
      state[key] = b.dataset[attr];
      state.shown = PAGE;
      paint();
      after();
    });
    paint();
    return paint;
  }

  // ------------------------------------------------------------ 區間
  const tradingOnOrBefore = (d) => {
    const a = tradeDays();
    if (d < a[0]) return d;
    let i = a.length - 1;
    while (i > 0 && a[i] > d) i--;
    return a[i];
  };
  function priceRange() {
    const end = lastDay(), days = tradeDays(), n = days.length;
    switch (state.period) {
      case "d1": return [days[n - 2], end];
      case "w1": return [days[n - 6], end];
      case "m1": return [tradingOnOrBefore(C.addMonths(end, -1)), end];
      case "m3": return [tradingOnOrBefore(C.addMonths(end, -3)), end];
      case "ytd": return [tradingOnOrBefore(`${+end.slice(0, 4) - 1}-12-31`), end];
      case "y1": return [tradingOnOrBefore(C.addMonths(end, -12)), end];
      default: return [tradingOnOrBefore(state.from), tradingOnOrBefore(state.to)];
    }
  }
  function monthRange() {
    const to = ix.trTo, back = (k) => C.addMonths(to + "-01", -k).slice(0, 7);
    switch (state.mp) {
      case "m1": return [to, to];
      case "m3": return [back(2), to];
      case "ytd": return [to.slice(0, 4) + "-01", to];
      case "y1": return [back(11), to];
      case "y3": return [back(35), to];
      case "y5": return [back(59), to];
      default: return [state.mfrom, state.mto];
    }
  }

  async function update() {
    const my = ++seq;
    const total = state.basis === "total";
    $("periodSeg").hidden = total;
    $("monthSeg").hidden = !total;
    $("rangeBox").hidden = total || state.period !== "custom";
    $("monthBox").hidden = !total || state.mp !== "custom";
    $("rangeError").textContent = "";
    try {
      if (total) {
        const [from, to] = monthRange();
        if (!from || !to || from > to) throw new RangeError("開始月份要早於結束月份。");
        const need = [...new Set(C.monthsBetween(from + "-01", to + "-01").map((m) => m.slice(0, 4)))];
        await Promise.all(need.map(async (y) => { years[y] ||= ix.trYears.includes(y) ? await getJSON(`tr/${y}.json`) : {}; }));
        if (my !== seq) return;
        result = { ...C.byMonths({ etfs: ix.etfs, years, from, to }), from, to, total };
      } else {
        const [start, end] = priceRange();
        if (!start || !end || start >= end) throw new RangeError("開始日期要早於結束日期。");
        const slack = C.slackFor(start, end);
        $("rankList").classList.add("is-loading");
        if (daily) $("rangeError").textContent = "抓每日價格中…";
        const [need, sp] = await Promise.all([needMonths([...C.monthsFor(start, slack), ...C.monthsFor(end, slack)]), splitsNow(), needDaily([start, end])]);
        if (my !== seq) return;
        $("rangeError").textContent = "";
        result = { ...C.byPrice({ etfs: ix.etfs, months: pick(need), splits: sp, start, end }), from: start, to: end, total };
      }
      render();
    } catch (err) {
      if (my !== seq) return;
      $("rangeError").textContent = err instanceof RangeError || err.shown ? err.message : "資料載入失敗，請重新整理再試一次。";
    } finally {
      $("rankList").classList.remove("is-loading");
    }
  }

  // ------------------------------------------------------------ 畫面
  const narrow = () => matchMedia("(max-width: 860px)").matches;
  const inGroup = (e) => !state.group || e.c.some((i) => ix.cats[i].g === state.group);
  function visible() {
    const q = state.q.trim().toLowerCase();
    return result.rows.filter(({ e }) => {
      if (state.lev === "no" && e.l != null) return false;
      if (state.lev === "only" && e.l == null) return false;
      if (state.cat != null ? !e.c.includes(state.cat) : !inGroup(e)) return false;
      if (!q) return true;
      return e.t.toLowerCase().startsWith(q) || e.n.toLowerCase().includes(q) || (e.i || "").toLowerCase().includes(q) ||
        e.c.some((i) => ix.cats[i].c.toLowerCase().includes(q));
    });
  }

  function renderCats() {
    const down = state.dir === "down";
    let list = C.byCategory(result.rows, ix.cats).filter((x) => !state.group || ix.cats[x.i].g === state.group);
    list.sort((a, b) => (down ? a.med - b.med : b.med - a.med));
    const have = new Set(list.map((x) => x.i));
    const max = Math.max(1, ...list.map((x) => Math.abs(x.med)));
    const all = list.length;
    if (!state.group) list = list.slice(0, 40);
    // 窄螢幕先列幾類就好，不然要捲很久才看得到排行
    const fold = narrow() && !state.allCats ? 6 : Infinity;
    let empty = state.group ? ix.cats.map((c, i) => ({ ...c, i })).filter((c) => c.g === state.group && !have.has(c.i)) : [];
    const hidden = Math.max(0, list.length + empty.length - fold), listed = list.length;
    $("catMore").hidden = !hidden;
    $("catMore").textContent = `看其他 ${hidden} 類`;
    if (hidden) { list = list.slice(0, fold); empty = empty.slice(0, Math.max(0, fold - listed)); }
    $("catTitle").textContent = state.group ? `${state.group}：${down ? "哪一類跌最多" : "哪一類漲最多"}` : (down ? "哪一類跌最多" : "哪一類漲最多");
    $("catNote").textContent = state.group
      ? `${/療法與疾病|依持股判斷/.test(state.group) ? "這些主題多半沒有專屬的 ETF，所以用持股裡相關公司的比重來歸類。" : ""}依中位數排序，點一下只看那一類。`
      : `共 ${all} 個細分類，先列前 ${listed} 個。依中位數排序，點一下只看那一類；要看其他的，用上面的「大類」選。`;
    $("catList").innerHTML = list.map((x) => {
      const c = ix.cats[x.i];
      return `<li><button type="button" class="ec${state.cat === x.i ? " is-on" : ""}" data-i="${x.i}" aria-pressed="${state.cat === x.i}">
        <span class="ec-n">${esc(c.c)}${state.group ? "" : `<small>${esc(c.g)}</small>`}</span>
        <span class="ec-c">${x.n} 檔</span><span class="ec-r">${pct(x.med)}</span>
        <span class="ec-b" aria-hidden="true"><i class="${x.med >= 0 ? "up" : "down"}" style="width:${(Math.abs(x.med) / max * 100).toFixed(1)}%"></i></span>
      </button></li>`;
    }).join("") + empty.map((c) => `<li><button type="button" class="ec is-none${state.cat === c.i ? " is-on" : ""}" data-i="${c.i}" aria-pressed="${state.cat === c.i}">
        <span class="ec-n">${esc(c.c)}</span><span class="ec-c">這段期間沒有資料</span></button></li>`).join("");
  }

  function renderRank() {
    const down = state.dir === "down", word = down ? "跌幅" : "漲幅";
    const all = visible();
    const rows = all.slice().sort((a, b) => (down ? a.r - b.r : b.r - a.r) || (a.t < b.t ? -1 : 1));
    const cat = state.cat != null ? ix.cats[state.cat] : null;
    $("rankTitle").textContent = `${cat ? cat.c : state.group || "全部類別"}${word}排行`;
    const from = result.total ? result.from.replace("-", "/") : zhDate(result.from), to = result.total ? result.to.replace("-", "/") : zhDate(result.to);
    $("rankSpan").textContent = result.total ? `${from} 到 ${to}，含配息` : `${from} 到 ${to} 收盤，不含配息`;
    $("catDesc").textContent = cat ? `${cat.d || ""}${/療法與疾病|依持股判斷/.test(cat.g) ? describeTopic(cat) : ""}` : "";
    $("catClear").hidden = !cat;
    const skip = [];
    if (result.young) skip.push(`${result.young.toLocaleString()} 檔那時還沒掛牌`);
    if (result.noPrice) skip.push(`${result.noPrice.toLocaleString()} 檔那幾天沒有${result.total ? "完整的月報酬" : "價格"}`);
    if (result.broken) skip.push(`${result.broken} 檔有無法確認的價格斷層`);
    $("rankCount").textContent = `符合 ${all.length.toLocaleString()} 檔，其中${down ? "下跌" : "上漲"} ${all.filter((x) => (down ? x.r < 0 : x.r > 0)).length.toLocaleString()} 檔。` +
      (skip.length ? `沒列入：${skip.join("、")}（以全部 ${ix.etfs.length.toLocaleString()} 檔計）。` : "");
    $("rankList").innerHTML = rows.slice(0, state.shown).map(({ e, r, d0, d1 }) => {
      const tags = e.c.map((i) => ix.cats[i]).filter((c) => c.g !== "槓桿與反向" && !/療法與疾病|依持股判斷/.test(c.g));
      const picked = cat && e.x && e.x[state.cat];
      const off = !result.total && (d0 !== result.from || d1 !== result.to);
      return `<li data-t="${esc(e.t)}" tabindex="0" role="button" aria-label="${esc(e.t)} 詳細資料">
        <div class="rinfo"><div class="rhead"><span class="rc">${esc(e.t)}</span><span class="rn">${esc(e.n)}</span></div>
        <div class="rt">${e.l != null ? `<span class="tag static ee-lev">${levText(e)}</span>` : ""}${picked ? `<span class="tag static ee-x">相關公司占 ${picked}%</span>` : ""}${
          tags.slice(0, 3).map((c) => `<span class="tag static">${esc(c.c)}</span>`).join("")}${
          off ? `<small class="ee-off">用 ${short(d0)} 到 ${short(d1)} 的價格</small>` : ""}</div></div>
        <span class="rr">${pct(r)}</span></li>`;
    }).join("") || `<li class="empty">${cat && !result.rows.some((x) => x.e.c.includes(state.cat)) ? (ix.etfs.some((x) => x.c.includes(state.cat)) ? "這個分類在這段期間沒有可以算的 ETF。" : "目前沒有 ETF 的持股明顯偏向這個主題。") : "沒有符合的 ETF。"}</li>`;
    $("more").hidden = rows.length <= state.shown;
  }
  const describeTopic = (c) => c.g.startsWith("生技醫療：")
    ? `沒有找到只投資「${c.c}」的 ETF。這裡列的是醫療類 ETF 裡，相關公司占持股 8% 以上的（不到 5 檔時放寬到 4%）；比重越高，越貼近這個主題。`
    : `這一類依持股判斷：相關公司占持股 15% 以上才列入（不到 5 檔時放寬到 6%），不代表 ETF 只投資這個主題。`;
  const render = () => { renderCats(); renderRank(); };

  // ------------------------------------------------------------ 詳細資料
  const dlg = $("etfDialog");
  let opener = null;
  const ago = (d, s) => `<small class="ee-src">${s}，${zhDate(d)}</small>`;
  async function lineFor(e) {
    const end = lastDay(), days = tradeDays();
    const spans = [["1 天", days[days.length - 2]], ["1 週", days[days.length - 6]], ["1 個月", tradingOnOrBefore(C.addMonths(end, -1))],
      ["3 個月", tradingOnOrBefore(C.addMonths(end, -3))], ["今年", tradingOnOrBefore(`${+end.slice(0, 4) - 1}-12-31`)], ["1 年", tradingOnOrBefore(C.addMonths(end, -12))]];
    const list = [];
    for (const [, s] of spans) { const k = C.slackFor(s, end); list.push(...C.monthsFor(s, k), ...C.monthsFor(end, k)); }
    const [need, sp, own] = await Promise.all([needMonths(list), splitsNow(), daily ? daily.range([e.t], C.addDays(C.addMonths(end, -12), -7), end) : null]);
    const mine = own ? C.toMonths(own) : {}, see = pick(need);
    for (const m of need) see[m] = C.mergeMonth(see[m], mine[m]) || { d: [], p: {} };
    return spans.map(([label, s]) => {
      const r = C.byPrice({ etfs: [e], months: see, splits: sp, start: s, end });
      return `<div class="ee-ret"><span>${label}</span><b>${r.rows.length ? pct(r.rows[0].r) : r.young ? "未滿" : r.broken ? "價格斷層" : "沒有價格"}</b></div>`;
    }).join("");
  }
  function chart(ml) {
    if (!ml) return "";
    const [start, v] = ml, W = 640, H = 150, L = 4, R = 4, T = 10, B = 22;
    const pts = v.map((y, i) => [i, y]).filter((p) => p[1] != null);
    if (pts.length < 3) return "";
    const lo = Math.min(...pts.map((p) => p[1])), hi = Math.max(...pts.map((p) => p[1]));
    const x = (i) => L + i / (v.length - 1) * (W - L - R), y = (p) => T + (hi === lo ? 0.5 : (hi - p) / (hi - lo)) * (H - T - B);
    const ym = (i) => C.addMonths(start + "-01", i).slice(0, 7).replace("-", "/");
    const d = pts.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("");
    return `<figure class="ee-chart"><figcaption>每月最後收盤價（已還原分割，不含配息）：最低 ${lo}，最高 ${hi} 美元</figcaption>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${ym(0)} 到 ${ym(v.length - 1)} 的月線，最低 ${lo}，最高 ${hi} 美元"><path d="${d}"/><text x="${L}" y="${H - 5}">${ym(0)}</text><text x="${W - R}" y="${H - 5}" text-anchor="end">${ym(v.length - 1)}</text></svg></figure>`;
  }
  const KIND = { DBT: "債券", STIV: "現金或短期投資", EP: "特別股", DE: "股權衍生品", DFE: "外匯衍生品", DCO: "商品衍生品", DIR: "利率衍生品", DO: "其他衍生品", DCR: "信用衍生品", RA: "附買回", LON: "貸款", "ABS-MBS": "不動產抵押債", "ABS-CBDO": "CLO／CDO", "ABS-O": "資產抵押債", RF: "基金", COMM: "商品" };
  const twLink = (h) => h.tw ? `<p class="ee-src"><a href="./?stock=${h.tw}">看 ${h.tw} 在本站的個股頁</a></p>` : "";
  function company(h) {
    if (!h.id) return `<p class="ee-none">${KIND[h.k] ? `這一筆是${KIND[h.k]}，不是公司股票。` : "這一筆不是公司股票。"}</p>`;
    const p = companies[h.id];
    if (!p) return `<p class="ee-none">這家公司的中文簡介還沒整理好。</p>${twLink(h)}`;
    const line = (k, v) => `<dt>${k}</dt><dd>${v ? esc(v) : '<span class="ee-none">讀過的資料裡沒有寫到。</span>'}</dd>`;
    return `<dl class="ee-co">${line("主要在做什麼", p.do)}${line("現在打算做什麼", p.plan)}${line("跨入什麼新領域", p.new)}</dl>
      <p class="ee-src">${p.inf ? "部分內容是依一般了解或推論補充，不是出處原文。" : ""}出處：${(p.src || []).map(([n, u, d]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(n)}</a>（${zhDate(d)}）`).join("、")}</p>${twLink(h)}`;
  }
  async function openEtf(t, push = true) {
    const e = byT.get(t);
    if (!e) return;
    opener = document.activeElement;
    if (push) history.replaceState(null, "", `#${encodeURIComponent(t)}`);
    $("edTitle").innerHTML = `<span class="ee-t">${esc(e.t)}</span> ${esc(e.n)}`;
    $("edBody").innerHTML = '<p class="note">載入中…</p>';
    if (!dlg.open) dlg.showModal();
    dlg.scrollTop = 0;
    const key = t.slice(0, 2);
    try {
      const [sh, co] = await Promise.all([getJSON(`d/${encodeURIComponent(key)}.json`), getJSON("co.json"), ]);
      shards[key] = sh;
      companies = co;
      const d = sh[t] || {};
      // 自己的分類全列；依持股算的題材只列比重最高的 6 個，不然手機上一打開都是標籤
      const byW = Object.keys(e.x || {}).map(Number).sort((a, b) => e.x[b] - e.x[a]);
      const shownCats = [...e.c.filter((i) => !(e.x && e.x[i])), ...byW.slice(0, 6)];
      const tags = shownCats.map((i) => `<button type="button" class="tag" data-cat="${i}">${esc(ix.cats[i].c)}${e.x && e.x[i] ? ` ${e.x[i]}%` : ""}</button>`).join("");
      const first = (d.h || []).filter((h) => !h.s).reduce((s, h) => s + h.w, 0);
      const facts = [
        ["發行公司", e.i], ["追蹤指數", d.ix || (d.act ? "主動型，由經理人選股" : "")], ["費用率", e.e != null ? `每年 ${e.e}%` : ""],
        ["規模", e.a != null ? `${money(e.a)}（${zhDate(e.h)}）` : ""], ["槓桿", e.l != null ? `${levText(e)}，只保證單日，放越久誤差越大` : ""],
        ["成立日", d.inc ? zhDate(d.inc) : ""], ["價格資料從", zhDate(e.f)], ["持股檔數", d.n ? `${d.n.toLocaleString()} 筆` : ""],
        ["投資地區", (d.cty || []).map(([n, w]) => `${n} ${w}%`).join("、")], ["資產型態", (d.ast || []).map(([n, w]) => `${n} ${w}%`).join("、")],
      ].filter((x) => x[1]);
      $("edBody").innerHTML = `
        <div class="ee-tags">${tags}</div>
        <div class="ee-rets" id="edRets"><p class="note">計算中…</p></div>
        <p class="ee-src">收盤價到 ${zhDate(lastDay())}，不含配息。${daily ? `${zhDate(ix.to)} 之後是 IEX 交易所的價格，和官方收盤價會差一點。` : ""}</p>
        ${chart(d.ml)}
        <h3>基本資料</h3>
        <dl class="ee-facts">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
        ${d.pd ? ago(`${d.pd.slice(0, 4)}-${d.pd.slice(4, 6)}-${d.pd.slice(6)}`, "費用率和指數取自公開說明書") : ""}
        <h3>前 10 大持股</h3>
        ${d.h && d.h.length ? `<p class="note">${zhDate(d.hd)} 的持股，合計占 ${first.toFixed(1)}%。取自向美國證管會申報的資料，<a href="${esc(d.src || "https://www.sec.gov/")}" target="_blank" rel="noopener">看原始申報</a>。現在的持股可能已經不同。</p>
        <ol class="ee-hold">${d.h.map((h) => `<li><details${h.id && co[h.id] ? " open" : ""}><summary><span class="ee-hn"><b>${esc(h.id && co[h.id]?.zh ? co[h.id].zh : h.n)}</b><small>${esc([h.t, h.id && co[h.id]?.zh ? h.n : "", h.d].filter(Boolean).join("・"))}</small></span><span class="ee-hw">${h.s ? "放空 " : ""}${Math.abs(h.w).toFixed(2)}%</span></summary>${company(h)}</details></li>`).join("")}</ol>`
        : `<p class="note">${noHoldings(e)}</p>`}`;
      $("edRets").innerHTML = await lineFor(e);
    } catch (err) {
      console.error(err);
      $("edBody").innerHTML = '<p class="note">資料載入失敗，請關掉再點一次。</p>';
    }
  }
  const noHoldings = (e) => {
    const g = new Set(e.c.map((i) => ix.cats[i].g));
    if (g.has("加密貨幣與區塊鏈")) return "這檔直接持有加密貨幣，不用申報一般基金的持股明細，所以沒有前 10 大持股。";
    if (g.has("大宗商品")) return "這檔持有實體商品或期貨，不用申報一般基金的持股明細，所以沒有前 10 大持股。";
    if (/ETN|Notes/i.test(e.n)) return "這檔是銀行發行的債券型商品（ETN），本身沒有持股。";
    return "還沒有公開的持股申報，通常是剛上市，或不適用一般基金的申報規定。";
  };
  $("edClose").addEventListener("click", () => dlg.close());
  dlg.addEventListener("click", (ev) => {
    if (ev.target === dlg) { dlg.close(); return; }
    const b = ev.target.closest("[data-cat]");
    if (b) { const i = +b.dataset.cat; dlg.close(); pickCat(i, ix.cats[i].g); }
  });
  dlg.addEventListener("close", () => {
    if (location.hash) history.replaceState(null, "", location.pathname + location.search);
    opener?.focus?.();
  });

  function pickCat(i, group) {
    state.cat = i;
    if (group !== undefined) { state.group = group; $("groupSel").value = group; }
    if (i != null && ix.cats[i].g === "槓桿與反向" && state.lev === "no") { state.lev = "all"; paintLev(); }
    state.shown = PAGE;
    render();
  }
  let paintLev = () => {};

  // ------------------------------------------------------------ 每日價格（給 us-etf-daily.js 用）
  let ready = false, wanted = null;
  /** next：{to, days, splits, range}；null 代表登出，回到公開資料。 */
  function setDaily(next) {
    wanted = next;
    if (!ready) return;
    const before = lastDay();
    daily = next && next.to > ix.to ? { ...next, days: [...ix.days, ...next.days.filter((d) => d > ix.to)] } : null;
    guarded = null;
    fetched.clear();
    for (const m of Object.keys(extra)) delete extra[m];
    const to = lastDay();
    $("rangeEnd").max = $("rangeStart").max = to;
    if (state.to === before || state.to > to) state.to = $("rangeEnd").value = to;
    if (state.from >= state.to) state.from = $("rangeStart").value = tradingOnOrBefore(C.addMonths(state.to, -6));
    $("priceTo").textContent = zhDate(to);
    result = null;
    update();
    if (dlg.open) dlg.close();
  }
  window.EtfPage = { setDaily, lastPublic: () => (ix ? ix.to : null) };

  // ------------------------------------------------------------ 啟動
  async function init() {
    try {
      [ix, splits] = await Promise.all([getJSON("index.json"), getJSON("splits.json")]);
    } catch (_) {
      $("etfNote").textContent = "資料載入失敗，請重新整理再試一次。";
      return;
    }
    byT = new Map(ix.etfs.map((e) => [e.t, e]));
    const n = ix.etfs.length.toLocaleString();
    $("etfNote").innerHTML = `美國掛牌的 ${n} 檔 ETF，分成 ${ix.cats.length} 個細分類，全部類別一起排時每檔只算一次。價格到 <strong id="priceTo">${zhDate(ix.to)}</strong>。`;
    $("asof").textContent = `價格到 ${zhDate(ix.to)}；持股申報日 ${zhDate(ix.holdings[0])} 到 ${zhDate(ix.holdings[1])}；整理時間 ${ix.updatedAt.replace("T", " ").slice(0, 16)}（台北）`;
    const groups = [...new Set(ix.cats.map((c) => c.g))];
    for (const [g, after] of [["生技醫療：療法與疾病", "生技醫療"], ["新興題材：依持股判斷", "人工智慧與機器人"]]) {
      if (!groups.includes(g) || !groups.includes(after)) continue;
      groups.splice(groups.indexOf(g), 1);
      groups.splice(groups.indexOf(after) + 1, 0, g);
    }
    $("groupSel").innerHTML = '<option value="">全部類別</option>' + groups.map((g) => `<option>${esc(g)}</option>`).join("");
    const min = ix.months[0] + "-01";
    for (const id of ["rangeStart", "rangeEnd"]) { $(id).min = min; $(id).max = ix.to; }
    state.to = $("rangeEnd").value = ix.to;
    state.from = $("rangeStart").value = tradingOnOrBefore(C.addMonths(ix.to, -6));
    for (const id of ["monthStart", "monthEnd"]) { $(id).min = ix.trYears[0] + "-07"; $(id).max = ix.trTo; }
    state.mto = $("monthEnd").value = ix.trTo;
    state.mfrom = $("monthStart").value = C.addMonths(ix.trTo + "-01", -11).slice(0, 7);
    $("rangeHint").textContent = `最早可以選 ${zhDate(min)}。選到假日會自動用前一個交易日。`;
    $("monthHint").textContent = `整月計算，可以選 ${$("monthStart").min.replace("-", "/")} 到 ${ix.trTo.replace("-", "/")}。`;

    seg("dirSeg", "dir", "dir", render);
    seg("basisSeg", "basis", "basis", update);
    seg("periodSeg", "period", "p", update);
    seg("monthSeg", "mp", "p", update);
    paintLev = seg("levSeg", "lev", "lev", render);
    $("rangeStart").addEventListener("change", (e) => { state.from = e.target.value; update(); });
    $("rangeEnd").addEventListener("change", (e) => { state.to = e.target.value; update(); });
    $("monthStart").addEventListener("change", (e) => { state.mfrom = e.target.value; update(); });
    $("monthEnd").addEventListener("change", (e) => { state.mto = e.target.value; update(); });
    $("groupSel").addEventListener("change", (e) => pickCat(null, e.target.value));
    $("catClear").addEventListener("click", () => pickCat(null));
    let timer;
    $("q").addEventListener("input", (e) => { clearTimeout(timer); timer = setTimeout(() => { state.q = e.target.value; state.shown = PAGE; if (result) renderRank(); }, 120); });
    $("catList").addEventListener("click", (e) => {
      const b = e.target.closest("[data-i]");
      if (!b) return;
      pickCat(state.cat === +b.dataset.i ? null : +b.dataset.i);
      if (narrow() || $("rankCard").getBoundingClientRect().top < 0) $("rankCard").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    $("rankList").addEventListener("click", (e) => { const li = e.target.closest("[data-t]"); if (li) openEtf(li.dataset.t); });
    $("rankList").addEventListener("keydown", (e) => {
      if (!["Enter", " "].includes(e.key) || !e.target.matches("[data-t]")) return;
      e.preventDefault();
      openEtf(e.target.dataset.t);
    });
    $("catMore").addEventListener("click", () => { state.allCats = true; renderCats(); });
    $("more").addEventListener("click", () => { state.shown += PAGE; renderRank(); });
    ready = true;
    if (wanted) setDaily(wanted); else await update();
    const openHash = () => { const t = decodeURIComponent(location.hash.slice(1)).toUpperCase(); if (byT.has(t)) openEtf(t, false); };
    addEventListener("hashchange", openHash);
    openHash();
  }
  init();
})();
