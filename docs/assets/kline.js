/* 個股詳細面板的 K 線圖（日、週、月）— index.html 與 screener.html 共用，由 stock-panel.js 呼叫
 * window.KLine.mount(box, code)
 *
 * 資料由 scripts/kline.py 產生（docs/data/kline/）：
 *   index.json          {asOf, years:[分年檔年份], ver:{檔案鍵: 版本}, noBase:[沒有舊檔的代號],
 *                       splits:{代號: [[新股開始買賣日, 1 股換幾股]]}, only:[只先開放的代號]（全部開放後就沒有）, pending:[更早的價格還沒補完的代號]}
 *   d/<代號>.json        分年檔以前的全部日線，欄位以差值壓縮（見 decodeBase）
 *   y/<年>/<前兩碼>.json  該年日線，同前兩碼的個股放一起；每日更新只改寫這一層
 * 價格一律是整數（元 × 100），未還原權息；面額變更前的價格在這裡換算成新股。週線、月線在這裡由日線合成。
 * 成交量下面的法人買賣超與融資融券圖：資料由 chips.js 提供，日期軸、縮放與游標和 K 線共用。 */
(() => {
  "use strict";

  const MARKET = { l: "上市", o: "上櫃", e: "興櫃" };
  const DAY = 864e5;

  // ---------------------------------------------------------------- 資料
  /** 一根 K 棒：{t: 日序（1970-01-01 起的天數）, o, h, l, c, v: 張, m: 市場} */
  const toISO = (t) => new Date(t * DAY).toISOString().slice(0, 10);
  const toDay = (iso) => Math.round(Date.parse(`${iso}T00:00:00Z`) / DAY);

  /** 差值壓縮的舊檔：t 是與前一筆相隔天數；o、c 是與前一筆收盤的差；h、l 是超出實體的部分 */
  function decodeBase(doc) {
    const out = [];
    if (!doc || !doc.t) return out;
    let t = 0, prev = 0, seg = -1;
    const marks = doc.m.map(([iso, m]) => [toDay(iso), m]);
    for (let i = 0; i < doc.t.length; i++) {
      t += doc.t[i];
      while (seg + 1 < marks.length && marks[seg + 1][0] <= t) seg++;
      const o = prev + doc.o[i], c = prev + doc.c[i];
      out.push({ t, o, h: Math.max(o, c) + doc.h[i], l: Math.min(o, c) - doc.l[i], c, v: doc.v[i], m: seg < 0 ? "l" : marks[seg][1] });
      prev = c;
    }
    return out;
  }

  function decodeYear(doc, code) {
    const s = doc && doc.s && doc.s[code];
    if (!s) return [];
    const days = doc.dates.map(toDay);
    return s.map(([i, m, o, h, l, c, v]) => ({ t: days[i], o, h, l, c, v, m }));
  }

  /** 舊檔在前、分年檔在後；日期重複時以分年檔為準 */
  function joinRows(base, years) {
    const recent = years.flat().sort((a, b) => a.t - b.t);
    const first = recent.length ? recent[0].t : Infinity;
    return base.filter((r) => r.t < first).concat(recent);
  }

  /** 面額變更：新股開始買賣日之前的價格除以換股倍數、成交量乘以倍數，前後才接得起來 */
  function applySplits(rows, splits) {
    for (const [iso, n] of splits || []) {
      const t = toDay(iso);
      rows = rows.map((r) => (r.t < t ? { ...r, o: r.o / n, h: r.h / n, l: r.l / n, c: r.c / n, v: r.v * n } : r));
    }
    return rows;
  }

  // 1970-01-01 是星期四；週從星期一起算
  const weekOf = (t) => Math.floor((t + 3) / 7);
  const monthOf = (t) => { const d = new Date(t * DAY); return d.getUTCFullYear() * 12 + d.getUTCMonth(); };

  /** 日線合成週線或月線：開＝第一個交易日、收＝最後一個交易日、高低取區間極值、量加總 */
  function groupRows(rows, period) {
    if (period === "d") return rows.map((r) => ({ ...r, t0: r.t }));
    const keyOf = period === "w" ? weekOf : monthOf;
    const out = [];
    let cur = null, key = null;
    for (const r of rows) {
      const k = keyOf(r.t);
      if (!cur || k !== key) {
        cur = { ...r, t0: r.t };
        key = k;
        out.push(cur);
      } else {
        cur.h = Math.max(cur.h, r.h);
        cur.l = Math.min(cur.l, r.l);
        cur.c = r.c; cur.v += r.v; cur.t = r.t; cur.m = r.m;
      }
    }
    return out;
  }

  /** 最後一根是不是還沒走完的本週／本月（today 是台北日期的日序） */
  function unfinished(last, period, today) {
    if (!last || period === "d") return false;
    if (period === "w") return weekOf(last.t) === weekOf(today) && (today + 3) % 7 < 5 && (last.t + 3) % 7 < 4;
    if (monthOf(last.t) !== monthOf(today)) return false;
    for (let t = last.t + 1; monthOf(t) === monthOf(last.t); t++) if ((t + 3) % 7 < 5) return true;
    return false;
  }

  const taipeiToday = () => Math.floor((Date.now() + 8 * 36e5) / DAY);

  /** 轉板位置：第一根屬於新市場的 K 棒 */
  function marketChanges(bars) {
    const out = [];
    for (let i = 1; i < bars.length; i++) if (bars[i].m !== bars[i - 1].m) out.push([i, bars[i].m]);
    return out;
  }

  // ---------------------------------------------------------------- 版面計算
  function niceTicks(lo, hi, n) {
    const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw);
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(v);
    return out;
  }

  const LEVELS = [
    ["week", (t) => weekOf(t), (t) => toISO(t).slice(5).replace("-", "/")],
    ["month", (t) => monthOf(t), (t) => toISO(t).slice(0, 7)],
    ["quarter", (t) => Math.floor(monthOf(t) / 3), (t) => toISO(t).slice(0, 7)],
    ["year", (t) => Math.floor(monthOf(t) / 12), (t) => toISO(t).slice(0, 4)],
    ["2y", (t) => Math.floor(monthOf(t) / 24), (t) => toISO(t).slice(0, 4)],
    ["5y", (t) => Math.floor(monthOf(t) / 60), (t) => toISO(t).slice(0, 4)],
    ["10y", (t) => Math.floor(monthOf(t) / 120), (t) => toISO(t).slice(0, 4)],
  ];
  /** X 軸標籤：挑最細、但相鄰標籤仍隔得開的單位 */
  const TICK_GAP = { week: 44, month: 58, quarter: 58 };   // 其餘只標四位數年份
  function timeTicks(bars, from, to, step) {
    let fallback = [];
    for (const [name, keyOf, label] of LEVELS) {
      const ticks = [];
      for (let i = Math.max(1, from); i < to; i++) {
        if (keyOf(bars[i].t0) !== keyOf(bars[i - 1].t0)) ticks.push([i, label(bars[i].t0)]);
      }
      const gaps = ticks.slice(1).map((x, j) => (x[0] - ticks[j][0]) * step);
      const need = TICK_GAP[name] || 40;
      // 長假或久停牌會讓個別間距偏小，只有少數擠在一起時略過那幾個
      const tight = gaps.filter((g) => g < need).length;
      if (tight > gaps.length * 0.2) continue;
      const kept = [];
      for (const x of ticks) if (!kept.length || (x[0] - kept[kept.length - 1][0]) * step >= need) kept.push(x);
      if (kept.length >= 2) return kept;
      if (!fallback.length) fallback = kept;
    }
    return fallback;
  }

  const price = (v) => (v / 100).toFixed(2);
  const axisPrice = (v, step) => {
    const x = v / 100, s = step / 100;
    return x.toLocaleString("en-US", { minimumFractionDigits: s < 0.1 ? 2 : s < 1 || s % 1 ? 1 : 0, maximumFractionDigits: 2 });
  };
  const lots = (v) => (v >= 1e8 ? `${(v / 1e8).toFixed(2)} 億張` : v >= 1e6 ? `${(v / 1e4).toFixed(0)} 萬張`
    : v >= 1e5 ? `${(v / 1e4).toFixed(1)} 萬張` : v >= 1 ? `${Math.round(v).toLocaleString("en-US")} 張` : "不到 1 張");

  /** 買賣超、增減：帶正負號的張數 */
  const signed = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.round(Math.abs(v)).toLocaleString("en-US")} 張`;
  /** 直軸上的張數：大的用萬，免得超出右邊的空間 */
  const axisLots = (v) => {
    const a = Math.abs(v), sign = v < 0 ? "−" : "";
    return a >= 1e4 ? `${sign}${(a / 1e4).toLocaleString("en-US", { maximumFractionDigits: a >= 1e6 ? 0 : a >= 1e5 ? 1 : 2 })}萬` : `${sign}${a.toLocaleString("en-US", { maximumFractionDigits: 1 })}`;
  };

  const core = { signed, axisLots, decodeBase, decodeYear, joinRows, applySplits, groupRows, unfinished, marketChanges, niceTicks, timeTicks, weekOf, monthOf, toDay, toISO, lots, axisPrice };
  if (typeof module !== "undefined" && module.exports) { module.exports = core; return; }

  // ---------------------------------------------------------------- 載入
  const cache = new Map();
  function getJSON(path) {
    let p = cache.get(path);
    if (!p) {
      p = fetch(path).then((r) => {
        if (!r.ok) throw new Error(`${path} ${r.status}`);
        return r.json();
      });
      p.catch(() => cache.delete(path));
      cache.set(path, p);
    }
    return p;
  }

  const INDEX = "data/kline/index.json";
  /** 未換算面額的日線（元 × 100）；since 給的話，今年以後的就不下載舊檔 */
  async function loadRaw(code, idx, since = "") {
    const ver = (k) => (idx.ver && idx.ver[k] ? `?v=${idx.ver[k]}` : "");
    const shard = code.slice(0, 2);
    const hasBase = !(idx.noBase || []).includes(code) && !(since && since >= `${idx.years[0]}-01-01`);
    const [base, ...years] = await Promise.all([
      hasBase ? getJSON(`data/kline/d/${code}.json${ver("d")}`) : null,
      ...idx.years.filter((y) => idx.ver[`${y}/${shard}`]).map((y) => getJSON(`data/kline/y/${y}/${shard}.json${ver(`${y}/${shard}`)}`)),
    ]);
    return joinRows(decodeBase(base), years.map((d) => decodeYear(d, code)));
  }
  const load = (code, idx) => loadRaw(code, idx).then((rows) => applySplits(rows, idx.splits && idx.splits[code]));

  /** 策略回測用：實際成交的收盤價（元）[{d, c, m}] 與面額變更日期；沒有這檔就是空的 */
  async function closes(code, since) {
    const idx = await getJSON(INDEX);
    const rows = await loadRaw(code, idx, since);
    return { rows: rows.map((r) => ({ d: toISO(r.t), c: r.c / 100, m: r.m })), splits: (idx.splits && idx.splits[code]) || [] };
  }
  getJSON(INDEX).catch(() => {});   // 先取好，點開個股時就知道有沒有這檔

  // ---------------------------------------------------------------- 圖
  const PERIODS = [["d", "日"], ["w", "週"], ["m", "月"]];
  const PERIOD_NAME = { d: "日線", w: "週線", m: "月線" };
  const RANGES = [["3m", "3 個月", 92], ["1y", "1 年", 366], ["3y", "3 年", 1096], ["10y", "10 年", 3653], ["all", "全部", Infinity]];
  const DEFAULT_RANGE = { d: "3m", w: "1y", m: "all" };
  // 成交量下面那張圖可以選的項目；換個股、換期間都維持上次選的
  const CHIPS = [["sum", "三大法人"], ["f", "外資"], ["i", "投信"], ["d", "自營商"], ["margin", "融資融券"]];
  const CHIP_NAME = { sum: "三大法人合計", f: "外資", i: "投信", d: "自營商" };
  let chipKind = "sum";
  const MIN_BARS = 15, MAX_STEP = 18, SUB_H = 148;
  const NS = "http://www.w3.org/2000/svg";
  const el = (n, a, text) => {
    const e = document.createElementNS(NS, n);
    for (const k in a) e.setAttribute(k, a[k]);
    if (text != null) e.textContent = text;
    return e;
  };

  /** 還沒開放的個股整段不顯示（連同前面的標題） */
  const show = (box, on) => { for (const e of [box, box.previousElementSibling]) if (e) e.hidden = !on; };

  function mount(box, code) {
    if (!box) return;
    show(box, false);
    const failed = (err) => {
      console.error("K 線載入失敗", err);
      if (!box.isConnected) return;
      show(box, true);
      box.innerHTML = `<p class="note">K 線資料讀取失敗。<button type="button" class="kl-retry">重新載入</button></p>`;
      box.querySelector(".kl-retry").addEventListener("click", () => mount(box, code));
    };
    getJSON(INDEX).then((idx) => {
      if (idx.only && !idx.only.includes(code)) return null;
      show(box, true);
      box.innerHTML = `<p class="note">K 線資料載入中…</p>`;
      box.classList.add("kl-loading");   // 先占好高度，圖出來時下面的內容不會跳動
      return load(code, idx).finally(() => box.classList.remove("kl-loading")).then((rows) => {
        if (!box.isConnected) return;
        if (!rows.length) {
          box.innerHTML = `<p class="note">還沒有這檔的成交價格資料。</p>`;
          return;
        }
        draw(box, code, rows, (idx.splits && idx.splits[code]) || [], (idx.pending || []).includes(code));
      });
    }).catch(failed);
  }

  function draw(box, code, rows, splits, pending) {
    const markets = new Set(rows.map((r) => r.m));
    const button = (attr, k, name) => `<button type="button" data-kl-${attr}="${k}" aria-pressed="false">${name}</button>`;
    box.innerHTML = `
      <div class="kl-bar">
        <div class="op-controls" role="group" aria-label="K 線週期">${PERIODS.map(([k, n]) => button("period", k, n)).join("")}</div>
        <div class="op-controls kl-ranges" role="group" aria-label="顯示期間">${RANGES.map(([k, n]) => button("range", k, n)).join("")}</div>
        <div class="op-controls kl-zoom" role="group" aria-label="縮放"><button type="button" data-kl-zoom="0.6" aria-label="放大">＋</button><button type="button" data-kl-zoom="1.6667" aria-label="縮小">－</button></div>
      </div>
      <div class="kl-read" aria-live="off"></div>
      <svg class="chart kl-chart" tabindex="0" role="img"></svg>
      <div class="kl-sub" hidden>
        <div class="kl-bar"><div class="op-controls" role="group" aria-label="法人買賣超與融資融券">${CHIPS.map(([k, n]) => button("chip", k, n)).join("")}</div></div>
        <div class="kl-read" aria-live="off"></div>
        <svg class="chart kl-chart kl-chips" role="img" height="${SUB_H}"></svg>
      </div>
      <p class="note kl-note"></p>`;
    const sub = box.querySelector(".kl-sub"), subRead = sub.querySelector(".kl-read"), subSvg = sub.querySelector("svg");
    const svg = box.querySelector("svg"), read = box.querySelector(".kl-read"), note = box.querySelector(".kl-note");
    const series = {};
    const st = { period: "d", range: "3m", from: 0, count: 0, cursor: -1 };
    const bars = () => series[st.period] || (series[st.period] = groupRows(rows, st.period));
    const today = taipeiToday();
    let geo = null;
    // 觸控拖曳途中若把手指按著的元素換掉，部分瀏覽器會收不到後續事件，所以感應區固定不重建
    const clipRect = el("rect", { x: 0, y: 0 }), clip = el("clipPath", { id: "klClip" });
    const plot = el("g", {}), cross = el("g", {}), hit = el("rect", { class: "hit", x: 0, y: 0 });
    clip.append(clipRect);
    svg.append(clip, plot, cross, hit);
    const subClipRect = el("rect", { x: 0, y: 0 }), subClip = el("clipPath", { id: "klSubClip" });
    const subPlot = el("g", {}), subCross = el("g", {}), subHit = el("rect", { class: "hit", x: 0, y: 0 });
    subClip.append(subClipRect);
    subSvg.append(subClip, subPlot, subCross, subHit);

    note.textContent = `${toISO(rows[0].t)} 至 ${toISO(rows[rows.length - 1].t)}，共 ${rows.length.toLocaleString("en-US")} 個有成交的交易日。`
      + (pending ? "更早的價格還在補，補好會自動加上。" : "")
      + "紅色是收高於開，綠色是收低於開。"
      + splits.map(([d, n]) => `${d} 起 1 股換成 ${n} 股，之前的價格已除以 ${n}、成交量乘以 ${n}，前後可以直接比。`).join("")
      + "價格未還原權息，除權息或減資當天會有跳空。"
      + (markets.has("e") ? "興櫃沒有開盤價和收盤價，興櫃期間以前一日均價當開、當日均價當收。" : "")
      + "左右拖曳可看其他期間。";

    // ---- 顯示範圍
    const clamp = () => {
      const n = bars().length;
      st.count = Math.max(Math.min(MIN_BARS, n), Math.min(n, st.count));
      st.from = Math.max(0, Math.min(n - st.count, st.from));
    };
    function applyRange(key) {
      const b = bars(), span = RANGES.find((r) => r[0] === key)[2];
      const start = b[b.length - 1].t - span;
      const i = span === Infinity ? 0 : b.findIndex((x) => x.t > start);
      st.range = key;
      st.count = b.length - i;
      st.from = i;
      st.cursor = -1;
      clamp();
      render();
    }
    function setPeriod(p) { st.period = p; applyRange(DEFAULT_RANGE[p]); }
    /** 以畫面上的比例位置 at（0 左、1 右）為中心縮放 */
    function zoom(k, at) {
      const anchor = st.from + st.count * at;
      const n = bars().length;
      const count = Math.max(Math.min(MIN_BARS, n), Math.min(n, st.count * k));
      st.from = anchor - count * at;
      st.count = count;
      st.range = "";
      clamp();
      render();
    }
    function pan(by) {
      const old = st.from;
      st.from += by;
      clamp();
      if (st.from !== old) { st.range = ""; render(); }
    }

    // ---- 法人買賣超與融資融券
    let chips = null;          // {rows, info}；還沒載入是 null
    let chipError = false;
    const LATE = "這天的資料還沒更新";
    const aligned = {};
    const chipBars = () => aligned[st.period] || (aligned[st.period] = window.Chips.align(chips.rows, bars(),
      st.period === "d" ? (t) => t : st.period === "w" ? weekOf : monthOf));
    /** 為什麼這一根沒有數字 */
    function chipGap(bar, margin) {
      if (bar.m === "e") return margin ? "興櫃不能融資融券" : "興櫃沒有官方的法人買賣超資料";
      const key = margin ? "m" : "f", from = chips.info.start[bar.m][key];
      if (toISO(bar.t) < from) return (chips.info.pending || []).includes(bar.m + key) ? `${from} 起才有資料，更早的還在補` : `${MARKET[bar.m]}的官方資料從 ${from} 開始`;
      // done 記最近二十天各市場查到了哪些表；有一邊逾時沒抓到時，不能說成官方沒有
      const iso = toISO(bar.t), done = chips.info.done || {}, days = Object.keys(done);
      if (iso > chips.info.asOf[key]) return LATE;
      if (days.length && iso >= days[0] && !(done[iso] || "").split(",").includes(bar.m + key)) return LATE;
      return margin ? "不在官方的融資融券名單上" : "官方沒有這天的資料";
    }
    function loadChips() {
      if (!window.Chips) return;
      sub.hidden = false;
      chipError = false;
      subRead.textContent = "法人與融資融券資料載入中…";
      window.Chips.load(code).then((got) => {
        if (!box.isConnected) return;
        chips = { ...got, rows: window.Chips.applySplits(got.rows, splits.map(([d, n]) => [toDay(d), n])) };
        if (!chips.rows.length) {   // 從頭到尾都在興櫃的個股：留一句話就好，不放空圖
          sub.querySelector(".kl-bar").hidden = subSvg.hidden = true;
          subRead.textContent = bars().every((r) => r.m === "e") ? "興櫃沒有官方的三大法人買賣超資料，也不能融資融券。" : "還沒有這檔的法人買賣超與融資融券資料。";
          chips = null;
          return;
        }
        note.textContent += "買賣超和餘額都以張計（1,000 股），零股四捨五入；外資不含外資自營商。週線、月線的買賣超是區間合計，融資融券是區間最後一天的餘額。";
        const all = bars(), { m: mk } = all[all.length - 1], start = chips.info.start[mk], first = toISO(all[0].t);
        const short = start && [["買賣超", "f"], ["融資融券", "m"]].filter(([, k]) => (chips.info.pending || []).includes(mk + k) && first < start[k]);
        if (short && short.length) note.textContent += `目前${short.map(([name, k]) => `${name}從 ${start[k]}`).join("、")} 開始，更早的還在補，底色區段不是沒有買賣。`;
        const m0 = all[0].m, from0 = chips.info.start[m0];      // 轉過市場的看最早那段
        if (!(short && short.length) && from0 && (first < from0.f || first < from0.m)) note.textContent += `${MARKET[m0]}的官方資料，買賣超最早到 ${from0.f}、融資融券最早到 ${from0.m}，更早的鋪底色，不是沒有買賣。`;
        render();
      }).catch((err) => {
        console.error("法人與融資融券載入失敗", err);
        if (!box.isConnected) return;
        chipError = true;
        subRead.innerHTML = `法人與融資融券資料讀取失敗。<button type="button" class="kl-retry">重新載入</button>`;
        subRead.querySelector("button").addEventListener("click", loadChips);
      });
    }
    const span = { d: "", w: "（整週）", m: "（整月）" };
    function showChips(i) {
      if (!chips || chipError) return;
      const margin = chipKind === "margin";
      const has = (x) => x && (margin ? x.m != null : x.f != null);
      // 沒有指著哪一根時看最新的；當天還沒公布就退回最近有公布的那天，並標日期
      let day = "";
      if (st.cursor < 0 && !has(chipBars()[i]) && chipGap(bars()[i], margin) === LATE) {
        let k = i;
        while (k > 0 && !has(chipBars()[k])) k--;
        if (has(chipBars()[k])) { i = k; day = `（${toISO(bars()[k].t).slice(5).replace("-", "/")}）`; }
      }
      const bar = bars()[i], r = chipBars()[i];
      const cls = (v) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
      const item = (name, v) => `<span>${name} <b class="${cls(v)}">${signed(v)}</b></span>`;
      if (margin) {
        if (!has(r)) { subRead.innerHTML = `<strong>融資融券</strong><span>${chipGap(bar, true)}</span>`; return; }
        const level = (name, v, dv) => `<span>${name} <b>${Math.round(v).toLocaleString("en-US")} 張</b>${dv == null ? "" : `（<b class="${cls(dv)}">${signed(dv)}</b>）`}</span>`;
        subRead.innerHTML = `<strong>融資融券${day}</strong>${level("融資餘額", r.m, r.dm)}${level("融券餘額", r.s, r.ds)}`
          + (r.m > 0 ? `<span>券資比 <b>${(r.s / r.m * 100).toFixed(2)}%</b></span>` : "");
        return;
      }
      if (!has(r)) { subRead.innerHTML = `<strong>買賣超${span[st.period]}</strong><span>${chipGap(bar, false)}</span>`; return; }
      subRead.innerHTML = `<strong>${CHIP_NAME[chipKind]}${r[chipKind] < 0 ? "賣超" : r[chipKind] > 0 ? "買超" : "買賣超"}${day || span[st.period]}</strong><span><b class="${cls(r[chipKind])}">${signed(r[chipKind])}</b></span>`
        + (chipKind === "sum" ? item("外資", r.f) + item("投信", r.i) + item("自營商", r.d) : "");
    }

    /** 下圖：買賣超畫從 0 往上下的長條；融資、融券餘額差很多倍，分兩排各用各的刻度 */
    function renderChips(W, M, step, X, from, to, dates) {
      box.querySelectorAll("[data-kl-chip]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.klChip === chipKind)));
      if (!chips) return;
      const H = SUB_H, top = 20, bottom = H - 6, plotW = W - M.l - M.r;   // 上面留一行放名稱，不壓到圖
      const margin = chipKind === "margin", b = bars(), rows = chipBars();
      subSvg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      subSvg.setAttribute("height", H);
      for (const e of [subClipRect, subHit]) for (const [k, v] of [["x", M.l], ["width", plotW], ["height", H]]) e.setAttribute(k, v);
      const frag = document.createDocumentFragment();
      const has = (r) => r && (margin ? r.m != null : r.f != null);
      dates.forEach((x) => frag.append(el("line", { class: "gridline", x1: x, x2: x, y1: top, y2: bottom })));

      // 沒有官方資料的區段鋪底色並寫原因，和「買賣超是 0」分得開
      for (let i = from; i < to; i++) {
        if (has(rows[i])) continue;
        const why = chipGap(b[i], margin);
        let j = i;
        while (j + 1 < to && !has(rows[j + 1]) && chipGap(b[j + 1], margin) === why) j++;
        const x0 = Math.max(M.l, X(i) - step / 2), x1 = Math.min(W - M.r, X(j) + step / 2);
        frag.append(el("rect", { class: "kl-none", x: x0, y: top, width: Math.max(0, x1 - x0), height: bottom - top }));
        // 放得下整句就寫整句，窄的地方退成短句；完整的起始日期在圖下說明裡也有
        const wide = (t) => [...t].reduce((n, c) => n + (c > "\u2fff" ? 12 : 7), 0) + 8;
        const text = [why, why.endsWith("還在補") ? "更早的還在補" : why.endsWith("開始") ? "官方沒有更早的資料" : ""].find((t) => t && x1 - x0 > wide(t));
        if (text) frag.append(el("text", { class: "tick", x: (x0 + x1) / 2, y: (margin ? (top + (top + bottom) / 2 - 9) / 2 : (top + bottom) / 2) + 4, "text-anchor": "middle" }, text));     // 融資融券分兩排，寫在上排，不壓到「融券餘額」
        i = j;
      }

      const g = el("g", { "clip-path": "url(#klSubClip)" });
      const grid = (Y, lo, hi, n) => {
        const few = niceTicks(lo, hi, n);
        for (const v of few.length > 1 ? few : niceTicks(lo, hi, n + 1)) {
          const y = Y(v);
          if (!Number.isInteger(v) || (v !== 0 && !margin && Math.abs(y - Y(0)) < 12)) continue;
          frag.append(el("line", { class: v === 0 && !margin ? "axis" : "gridline", x1: M.l, x2: W - M.r, y1: y, y2: y }),
            el("text", { class: "tick", x: W - M.r + 6, y: y + 4 }, axisLots(v)));
        }
      };
      if (margin) {
        const mid = (top + bottom) / 2;
        [["m", "融資餘額（張）", top, mid - 9], ["s", "融券餘額（張）", mid + 11, bottom]].forEach(([k, name, a, z]) => {
          let lo = Infinity, hi = -Infinity;
          for (let i = from; i < to; i++) if (has(rows[i])) { lo = Math.min(lo, rows[i][k]); hi = Math.max(hi, rows[i][k]); }
          if (hi < lo) return;
          const pad = (hi - lo) * 0.1 || Math.max(1, hi * 0.02);
          const y0 = Math.max(0, lo - pad), y1 = hi + pad;
          const Y = (v) => z - (v - y0) / (y1 - y0) * (z - a);
          grid(Y, y0, y1, 2);
          let d = "", pen = false;
          for (let i = from; i < to; i++) {
            if (!has(rows[i])) { pen = false; continue; }
            const at = `${X(i).toFixed(1)},${Y(rows[i][k]).toFixed(1)}`;
            // 前後都沒資料的單獨一點畫成短橫線，才看得到
            d += pen ? `L${at}` : has(rows[i + 1]) && i + 1 < to ? `M${at}` : `M${at}h2`;
            pen = true;
          }
          g.append(el("path", { class: `kl-line kl-line-${k}`, d }));
          g.append(el("text", { class: "kl-mark", x: M.l + 4, y: a - 6 }, name));
        });
      } else {
        let lo = 0, hi = 0;
        for (let i = from; i < to; i++) if (has(rows[i])) { lo = Math.min(lo, rows[i][chipKind]); hi = Math.max(hi, rows[i][chipKind]); }
        if (from < to && rows.slice(from, to).some(has)) {
          const still = hi === lo;    // 整段都是 0：0 線放中間，寫一句話，免得像沒載入
          if (still) { hi = 0.9; lo = -0.9; }
          const pad = (hi - lo) * 0.05;
          if (hi > 0) hi += pad;
          if (lo < 0) lo -= pad;
          const Y = (v) => bottom - (v - lo) / (hi - lo) * (bottom - top), zero = Y(0);
          grid(Y, lo, hi, 5);
          if (still) frag.append(el("text", { class: "tick", x: M.l + plotW / 2, y: zero - 8, "text-anchor": "middle" }, "這段期間沒有買賣超"));
          const path = { up: "", down: "" };
          const w = step >= 4 ? Math.min(step - Math.max(1, step * 0.25), 13) : step >= 1 ? Math.max(0.8, step * 0.8) : 1;
          const put = (x, v) => {
            if (!v) return;
            // 再小也留 0.6 像素，看得出有買賣超
            const y = v > 0 ? Math.min(Y(v), zero - 0.6) : Math.max(Y(v), zero + 0.6);
            path[v > 0 ? "up" : "down"] += `M${(x - w / 2).toFixed(1)},${zero.toFixed(1)}V${y.toFixed(1)}h${w.toFixed(1)}V${zero.toFixed(1)}z`;
          };
          if (step >= 1) {
            for (let i = from; i < to; i++) if (has(rows[i])) put(X(i), rows[i][chipKind]);
          } else {
            // 一個像素欄有好幾根時，買超和賣超各畫最大的那根
            let col = null, most = 0, least = 0;
            const flush = () => { if (col != null) { put(col + 0.5, most); put(col + 0.5, least); } };
            for (let i = from; i < to; i++) {
              const x = Math.floor(X(i));
              if (x !== col) { flush(); col = x; most = least = 0; }
              if (has(rows[i])) { most = Math.max(most, rows[i][chipKind]); least = Math.min(least, rows[i][chipKind]); }
            }
            flush();
          }
          for (const k of ["up", "down"]) if (path[k]) g.append(el("path", { class: `kl-flow kl-${k}`, d: path[k] }));
          g.append(el("text", { class: "kl-mark", x: M.l + 4, y: top - 6 }, `${CHIP_NAME[chipKind]}買賣超（張）`));
        }
      }
      frag.append(g);
      subPlot.replaceChildren(frag);
      subSvg.setAttribute("aria-label", `${code} ${PERIOD_NAME[st.period]}${margin ? "融資餘額與融券餘額" : `${CHIP_NAME[chipKind]}買賣超`}，${toISO(b[from].t0)} 至 ${toISO(b[to - 1].t)}。數字見上方讀數列。`);
    }

    // ---- 讀數列
    function showRead(i) {
      const b = bars(), r = b[i], prev = b[i - 1];
      const esb = r.m === "e";
      const diff = prev ? r.c - prev.c : null;
      const dir = diff > 0 ? "pos" : diff < 0 ? "neg" : "";
      const sign = diff > 0 ? "+" : diff < 0 ? "−" : "";
      const label = st.period === "d" ? toISO(r.t) : st.period === "m" ? toISO(r.t).slice(0, 7)
        : `${toISO(r.t0)}～${toISO(r.t).slice(5)}`;
      const tail = i === b.length - 1 && unfinished(r, st.period, today) ? (st.period === "w" ? "（本週未完）" : "（本月未完）") : "";
      const parts = [[esb ? "前均" : "開", price(r.o)], ["高", price(r.h)], ["低", price(r.l)], [esb ? "均價" : "收", price(r.c)]];
      read.innerHTML = `<strong>${label}${tail}</strong>`
        + parts.map(([k, v]) => `<span>${k} <b>${v}</b></span>`).join("")
        + (diff == null ? "" : `<span>漲跌 <b class="${dir}">${sign}${price(Math.abs(diff))}（${sign}${(Math.abs(diff) / prev.c * 100).toFixed(2)}%）</b></span>`)
        + `<span>量 <b>${lots(r.v)}</b></span>`;
      showChips(i);
    }

    // ---- 畫圖
    function render() {
      const W = Math.round(svg.clientWidth || box.clientWidth);
      if (!W) return;
      const H = W < 560 ? 320 : 380;
      const M = { t: 18, r: 54, b: 24, l: 4 };
      const volH = Math.round(H * 0.17), gapH = 14;
      const plotW = W - M.l - M.r, volTop = H - M.b - volH, bottom = volTop - gapH;
      const b = bars();
      const from = Math.max(0, Math.floor(st.from)), to = Math.min(b.length, Math.ceil(st.from + st.count));
      const step = Math.min(MAX_STEP, plotW / st.count);
      const X = (i) => M.l + (i - st.from + 0.5) * step;
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      svg.setAttribute("height", H);

      let hi = -Infinity, lo = Infinity, hiI = from, loI = from, vMax = 0;
      for (let i = from; i < to; i++) {
        const r = b[i], top = Math.max(r.h, r.o, r.c), low = Math.min(r.l, r.o, r.c);
        if (top > hi) hi = top;
        if (low < lo) lo = low;
        if (r.h > b[hiI].h) hiI = i;
        if (r.l < b[loI].l) loI = i;
        if (r.v > vMax) vMax = r.v;
      }
      const pad = (hi - lo) * 0.08 || hi * 0.02 || 1;
      const yLo = Math.max(0, lo - pad), yHi = hi + pad;
      const Y = (v) => bottom - ((v - yLo) / (yHi - yLo)) * (bottom - M.t);
      const VY = (v) => H - M.b - (vMax ? (v / vMax) * volH : 0);

      const frag = document.createDocumentFragment();
      const ticks = niceTicks(yLo, yHi, H < 350 ? 4 : 5);
      const tickStep = ticks.length > 1 ? ticks[1] - ticks[0] : 100;
      ticks.forEach((v) => {
        const y = Y(v);
        frag.append(el("line", { class: "gridline", x1: M.l, x2: W - M.r, y1: y, y2: y }),
          el("text", { class: "tick", x: W - M.r + 6, y: y + 4 }, axisPrice(v, tickStep)));
      });
      const dates = timeTicks(b, from, to, step), dateX = [];
      if (!dates.length) frag.append(el("text", { class: "tick", x: X(from) - step / 2, y: H - 7 }, toISO(b[from].t0)));
      dates.forEach(([i, label]) => {
        const x = X(i) - step / 2;
        const half = label.length * 3.5;
        if (x < M.l + half || x > W - M.r - half) return;
        dateX.push(x);
        frag.append(el("line", { class: "gridline", x1: x, x2: x, y1: M.t, y2: H - M.b }),
          el("text", { class: "tick", x, y: H - 7, "text-anchor": "middle" }, label));
      });
      frag.append(el("line", { class: "axis", x1: M.l, x2: W - M.r, y1: H - M.b, y2: H - M.b }));
      frag.append(el("text", { class: "tick", x: W - M.r + 6, y: volTop + 9 }, "成交量"));

      // 同色的影線、實體、量各併成一條 path；K 棒比 1 像素還密時，同一像素欄先合併
      const body = step >= 4 ? Math.min(step - Math.max(1, step * 0.25), 13) : step >= 2 ? step - 0.8 : 0;
      const P = { up: ["", "", ""], down: ["", "", ""], flat: ["", "", ""] };
      const put = (x, r, w) => {
        const p = P[r.c > r.o ? "up" : r.c < r.o ? "down" : "flat"];
        const yo = Y(r.o), yc = Y(r.c), a = Math.min(yo, yc), z = Math.max(yo, yc);
        const yh = Y(r.h), yl = Y(r.l);
        if (!w) {
          const t = Math.min(yh, a), u = Math.max(yl, z, t + 1);
          p[0] += `M${x.toFixed(1)},${t.toFixed(1)}V${u.toFixed(1)}`;
        } else {
          // 影線只畫在實體外，空心棒中間才不會有線
          if (yh < a) p[0] += `M${x.toFixed(1)},${yh.toFixed(1)}V${Math.min(a, yl).toFixed(1)}`;
          if (yl > z) p[0] += `M${x.toFixed(1)},${Math.max(z, yh).toFixed(1)}V${yl.toFixed(1)}`;
          const h = Math.max(1, z - a);
          p[1] += `M${(x - w / 2).toFixed(1)},${(z - a < 1 ? (a + z) / 2 - 0.5 : a).toFixed(1)}h${w.toFixed(1)}v${h.toFixed(1)}h${(-w).toFixed(1)}z`;
        }
        if (r.v > 0) {
          const y = VY(r.v), vw = w || Math.max(0.8, Math.min(step * 0.8, 1.6));
          p[2] += `M${(x - vw / 2).toFixed(1)},${(H - M.b).toFixed(1)}V${Math.min(y, H - M.b - 0.6).toFixed(1)}h${vw.toFixed(1)}V${(H - M.b).toFixed(1)}z`;
        }
      };
      if (step >= 1) {
        for (let i = from; i < to; i++) put(X(i), b[i], body);
      } else {
        let cur = null, col = null;
        for (let i = from; i < to; i++) {
          const x = Math.floor(X(i)), r = b[i];
          if (x !== col) {
            if (cur) put(col + 0.5, cur, 0);
            cur = { ...r }; col = x;
          } else {
            cur.h = Math.max(cur.h, r.h); cur.l = Math.min(cur.l, r.l); cur.c = r.c; cur.v = Math.max(cur.v, r.v);
          }
        }
        if (cur) put(col + 0.5, cur, 0);
      }
      for (const e of [clipRect, hit]) for (const [k, v] of [["x", M.l], ["width", plotW], ["height", H]]) e.setAttribute(k, v);
      const g = el("g", { "clip-path": "url(#klClip)" });
      const hollow = body >= 5;
      for (const k of ["up", "down", "flat"]) {
        const [wick, bodyD, vol] = P[k];
        if (vol) g.append(el("path", { class: `kl-vol kl-${k}`, d: vol }));
        if (wick) g.append(el("path", { class: `kl-wick kl-${k}`, d: wick }));
        if (bodyD) g.append(el("path", { class: `kl-body kl-${k}${!(step >= 4) ? " kl-thin" : k === "up" && hollow ? " kl-hollow" : ""}`, d: bodyD }));
      }

      // 轉板、換股與長期中斷：虛線加標籤
      const moves = marketChanges(b).map(([i, m]) => [i, `轉${MARKET[m]}`]);
      for (const [d, n] of splits) {
        const t = toDay(d), i = b.findIndex((r) => r.t >= t);
        if (i > 0) moves.push([i, `1 股換 ${n} 股`]);
      }
      // 下市後隔幾年才又掛牌的，前後兩根會緊鄰，標出中斷多久
      for (let i = Math.max(1, from); i < to; i++) {
        const gap = b[i].t0 - b[i - 1].t;
        if (gap > 365) moves.push([i, `中斷 ${Math.floor(gap / 365.25) || 1} 年`]);
      }
      // 文字互不重疊：先記下最高、最低價佔的位置，轉板與換股的標籤再找空位，放不下就只留虛線
      const taken = [];
      const textW = (t) => [...t].reduce((w, c) => w + (c > "\u2fff" ? 12 : c === " " ? 4 : 7.5), 0);
      const free = (x0, x1, y) => !taken.some((q) => x0 < q[1] + 4 && x1 > q[0] - 4 && Math.abs(y - q[2]) < 13);
      const mark = (i, v, above) => {
        const x = Math.max(M.l, Math.min(W - M.r, X(i))), left = x > M.l + plotW / 2;
        const text = left ? `${price(v)} →` : `← ${price(v)}`, y = Y(v) + (above ? -5 : 13), w = textW(text);
        taken.push(left ? [x - 4 - w, x - 4, y] : [x + 4, x + 4 + w, y]);
        return el("text", { class: "kl-mark", x: left ? x - 4 : x + 4, y, "text-anchor": left ? "end" : "start" }, text);
      };
      const marks = to - from > 1 ? [mark(hiI, b[hiI].h, true), mark(loI, b[loI].l, false)] : [];
      moves.sort((p, q) => p[0] - q[0]).forEach(([i, label]) => {
        if (i < from || i >= to) return;
        const x = X(i) - step / 2, w = textW(label);
        g.append(el("line", { class: "kl-move", x1: x, x2: x, y1: M.t - 6, y2: H - M.b }));
        for (let row = 0; row < 4; row++) {
          const y = bottom + 13 - row * 14;
          for (const right of [true, false]) {
            const x0 = right ? x + 4 : x - 4 - w;
            if (x0 < M.l || x0 + w > W - M.r || !free(x0, x0 + w, y)) continue;
            taken.push([x0, x0 + w, y]);
            g.append(el("text", { class: "tick kl-move-label", x: right ? x + 4 : x - 4, y, "text-anchor": right ? "start" : "end" }, label));
            return;
          }
        }
      });
      g.append(...marks);

      frag.append(g);
      plot.replaceChildren(frag);
      geo = { X, Y, M, W, H, step, plotW, from, to };
      renderChips(W, M, step, X, from, to, dateX);
      svg.setAttribute("aria-label", `${code} ${PERIOD_NAME[st.period]} K 線圖，${toISO(b[from].t0)} 至 ${toISO(b[to - 1].t)}，最高 ${price(b[hiI].h)}，最低 ${price(b[loI].l)}，最新 ${price(b[b.length - 1].c)}。左右方向鍵可逐根查看。`);
      box.querySelectorAll("[data-kl-period]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.klPeriod === st.period)));
      box.querySelectorAll("[data-kl-range]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.klRange === st.range)));
      setCursor(st.cursor);
    }

    function setCursor(i) {
      const n = bars().length;
      st.cursor = i >= 0 && i < n ? i : -1;
      cross.replaceChildren();
      subCross.replaceChildren();
      if (st.cursor < 0) { showRead(n - 1); return; }
      const r = bars()[st.cursor], x = geo.X(st.cursor), y = geo.Y(r.c);
      showRead(st.cursor);
      if (x < geo.M.l || x > geo.W - geo.M.r) return;
      cross.append(
        el("line", { class: "crosshair", x1: x, x2: x, y1: geo.M.t - 6, y2: geo.H - geo.M.b }),
        el("line", { class: "crosshair", x1: geo.M.l, x2: geo.W - geo.M.r, y1: y, y2: y }),
        el("rect", { class: "kl-tag", x: geo.W - geo.M.r + 1, y: y - 9, width: geo.M.r - 1, height: 18, rx: 3 }),
        el("text", { class: "kl-tag-text", x: geo.W - geo.M.r + 6, y: y + 4 }, price(r.c)));
      subCross.append(el("line", { class: "crosshair", x1: x, x2: x, y1: 0, y2: SUB_H }));
    }
    const barAt = (clientX) => {
      const x = clientX - svg.getBoundingClientRect().left;
      return Math.max(geo.from, Math.min(geo.to - 1, Math.floor(st.from + (x - geo.M.l) / geo.step)));
    };

    // ---- 操作：滑鼠移動看數字、拖曳平移；觸控左右滑平移、點一下看數字、兩指縮放
    const touches = new Map();
    let drag = null, pinch = 0, frame = 0;
    const later = (fn) => { cancelAnimationFrame(frame); frame = requestAnimationFrame(fn); };
    const spread = () => { const [a, c] = [...touches.values()]; return Math.max(20, Math.abs(a - c)); };
    for (const pad of [svg, subSvg]) {
      pad.addEventListener("pointerdown", (e) => {
        if (e.pointerType === "mouse" && e.button !== 0) return;
        touches.set(e.pointerId, e.clientX);
        pad.setPointerCapture(e.pointerId);
        if (touches.size === 2) { drag = null; pinch = spread(); return; }
        if (touches.size > 2) return;
        drag = { x: e.clientX, from: st.from, moved: false };
      });
      pad.addEventListener("pointermove", (e) => {
        if (touches.has(e.pointerId)) touches.set(e.pointerId, e.clientX);
        if (pinch && touches.size === 2) {
          const now = spread(), k = pinch / now;
          const [a, c] = [...touches.values()];
          const at = ((a + c) / 2 - svg.getBoundingClientRect().left - geo.M.l) / geo.plotW;
          pinch = now;
          zoom(k, Math.max(0, Math.min(1, at)));
          return;
        }
        if (drag) {
          const dx = e.clientX - drag.x;
          if (!drag.moved && Math.abs(dx) < 5) return;
          if (!drag.moved) { drag.moved = true; st.cursor = -1; pad.classList.add("kl-dragging"); }
          const target = drag.from - dx / geo.step;
          later(() => pan(target - st.from));
          return;
        }
        if (e.pointerType === "mouse") setCursor(barAt(e.clientX));
      });
      const up = (e) => {
        const was = drag;
        touches.delete(e.pointerId);
        if (touches.size < 2) pinch = 0;
        drag = null;
        pad.classList.remove("kl-dragging");
        if (was && !was.moved && e.type === "pointerup") setCursor(barAt(e.clientX));
      };
      pad.addEventListener("pointerup", up);
      pad.addEventListener("pointercancel", up);
      pad.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse" && !drag) setCursor(-1); });
      pad.addEventListener("wheel", (e) => {
        // 直向滾動留給頁面；橫向滾動平移，Ctrl／⌘＋滾輪或觸控板兩指縮放
        if (e.ctrlKey || e.metaKey) {
          e.preventDefault();
          zoom(Math.exp(Math.max(-60, Math.min(60, e.deltaY)) * 0.01), Math.max(0, Math.min(1, (e.clientX - svg.getBoundingClientRect().left - geo.M.l) / geo.plotW)));
        } else if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
          e.preventDefault();
          pan(e.deltaX / geo.step);
        }
      }, { passive: false });
    }
    svg.addEventListener("keydown", (e) => {
      const n = bars().length, cur = st.cursor < 0 ? n - 1 : st.cursor;
      const go = { ArrowLeft: st.cursor < 0 ? cur : cur - 1, ArrowRight: cur + 1, Home: 0, End: n - 1 }[e.key];
      if (go != null) {
        e.preventDefault();
        const i = Math.max(0, Math.min(n - 1, go));
        if (i < st.from) { st.from = i; } else if (i + 1 > st.from + st.count) { st.from = i + 1 - st.count; }
        clamp();
        st.cursor = i;
        read.setAttribute("aria-live", "polite");
        render();
      } else if (e.key === "+" || e.key === "=" || e.key === "-") {
        e.preventDefault();
        zoom(e.key === "-" ? 1.6667 : 0.6, 1);
      }
    });
    svg.addEventListener("blur", () => read.setAttribute("aria-live", "off"));

    box.querySelectorAll("[data-kl-period]").forEach((x) => x.addEventListener("click", () => setPeriod(x.dataset.klPeriod)));
    box.querySelectorAll("[data-kl-range]").forEach((x) => x.addEventListener("click", () => applyRange(x.dataset.klRange)));
    box.querySelectorAll("[data-kl-chip]").forEach((x) => x.addEventListener("click", () => { chipKind = x.dataset.klChip; render(); }));
    box.querySelectorAll("[data-kl-zoom]").forEach((x) => x.addEventListener("click", () => zoom(Number(x.dataset.klZoom), 1)));

    setPeriod("d");
    loadChips();
    let width = svg.clientWidth;
    if (typeof ResizeObserver === "function") {
      const ro = new ResizeObserver(() => {
        if (!svg.isConnected) { ro.disconnect(); return; }
        if (svg.clientWidth === width) return;
        width = svg.clientWidth;
        later(render);
      });
      ro.observe(svg);
    }
  }

  window.KLine = { mount, closes, index: () => getJSON(INDEX) };
})();
