/* 轉型觀察名單（index.html#shift），資料 data/shift.json 由 scripts/build_shift.py 每天重算 */
(() => {
  "use strict";
  const App = window.InvestApp;
  const root = document.getElementById("shiftSection");
  if (!root || !App) return;
  const { esc } = window.StockPanel.util;
  const $ = (id) => document.getElementById(id);
  const PAGE = 50;
  const NA = '<span class="na">—</span>';
  const MARKET = { listed: "上市", otc: "上櫃", esb: "興櫃" };
  const RULE = {
    said: "提到新業務，但營收、毛利率、合約負債還看不到兩項以上的證據。",
    proof: "提到新業務，而且營收、毛利率、合約負債三項裡至少兩項在成長。符合的那幾項有 ✓。",
    confirmed: "毛利率已經站上新的水準，是最後的確認，通常也最慢。",
    faded: "毛利率曾經站上新的水準，但最新一季明顯掉下來，或本業虧損。",
  };
  const FADED = { gm: "毛利率下降", op: "本業虧損" };
  const state = { data: null, list: "all", scope: "core", stage: "proof", price: "", mark: "", sort: { k: "proof", dir: -1 }, shown: PAGE };
  let loading = null;

  const signed = (v, d = 1, unit = "%") => {
    if (v == null) return NA;
    const x = Number(v.toFixed(d)); // 先四捨五入再看正負，免得出現 -0%
    return `<span class="${x > 0 ? "pos" : x < 0 ? "neg" : ""}">${x > 0 ? "+" : ""}${(x || 0).toFixed(d)}${unit}</span>`;
  };
  const small = (html) => `<small class="profit-period">${html}</small>`;
  const tick = (s, k) => (s.proof.includes(k) ? '<b class="sh-ok" title="符合條件">✓</b> ' : "");
  const wide = (s) => state.stage === "confirmed" || state.stage === "faded" ? s : [];

  function columns() {
    const ret = (m) => ({ k: "r" + m, t: `${m} 個月漲跌`, head: `大盤 ${plain(state.data.index[m])}`,
      v: (s) => s.ret[m] ?? null, get: (s) => signed(s.ret[m]) });
    return [
      { k: "c", t: "代號", v: (s) => s.c, get: (s) => esc(s.c), text: true },
      { k: "n", t: "名稱", v: (s) => s.n, get: (s) => `${esc(s.n)} <span class="tag static">${MARKET[s.m] || ""}</span>`, text: true },
      { k: "text", t: "提到的新業務", cls: "sh-text", nosort: true, get: (s) => `<span>${esc(s.text) || NA}</span>` },
      { k: "mark", t: "判斷", cls: "sh-mark", v: (s) => s.mark, get: markCell, text: true },
      { k: "rev", t: "近 3 個月營收年增", v: (s) => s.revYoy, get: (s) => tick(s, "rev") + signed(s.revYoy) },
      { k: "gm", t: "最新一季毛利率", v: (s) => s.gmYoy, get: (s) => s.gm == null ? NA
        : `${tick(s, "gm")}${s.gm.toFixed(1)}%${small(s.stale ? `${esc(s.q)}，財報太舊` : `${s.gmYoy == null ? "去年同季無資料" : s.gmAgo != null ? `去年同季是負的（${s.gmAgo.toFixed(1)}%）<br>比三年中位數 ${signed(s.gmYoy, 1, "")}` : `比去年同季 ${signed(s.gmYoy, 1, "")}`}${s.q === state.data.asOf.quarter ? "" : `<br>${esc(s.q)}`}`)}` },
      { k: "con", t: "合約負債年增", v: (s) => s.conYoy, get: (s) => s.conYoy == null ? NA
        : tick(s, "con") + signed(s.conYoy, 0) + small(`占營收 ${s.conShare.toFixed(1)}%`) },
      ...wide([{ k: "rise", t: "毛利率：以前到現在", v: (s) => s.done.now - s.done.old,
        get: (s) => `${s.done.old.toFixed(1)}% → ${s.done.now.toFixed(1)}%${small(`以前＝${esc(s.done.from)} 到 ${esc(s.done.to)}${s.done.faded.length ? `<br>轉弱：${s.done.faded.map((f) => FADED[f]).join("、")}` : ""}`)}` }]),
      ret(6), ret(12), ret(24),
    ];
  }
  const plain = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)}%`);

  function markCell(s) {
    const why = s.peers ? `「${s.peers[0]}」${s.peers[1]} 家的毛利率年增減中位數 +${s.peers[2]} 個百分點` : s.why || "";
    return `<span class="tag static sh-m-${s.mark === "景氣漲價" || s.mark === "同業齊漲" ? "cycle" : s.by === "人工" ? "judged" : "open"}"${why ? ` title="${esc(why)}"` : ""}>${esc(s.mark)}</span>`
      + small(`${s.peers ? `${esc(s.peers[0])}<br>` : ""}${s.checked ? "已查證" : "未查證"}`);
  }

  // 有證據的多寡排前面，一樣多的依市值
  const byProof = (a, b) => b.proof.length - a.proof.length || (b.cap || 0) - (a.cap || 0);
  function sorted(rows, cols) {
    const { k, dir } = state.sort, col = cols.find((c) => c.k === k);
    if (!col) return rows.sort(byProof);
    return rows.sort((a, b) => {
      const x = col.v(a), y = col.v(b);
      if (x == null || y == null) return (x == null) - (y == null);
      return (col.text ? String(x).localeCompare(String(y), "zh-Hant") : x - y) * dir || byProof(a, b);
    });
  }

  function press(id, value, counts) {
    const box = $(id);
    [...box.querySelectorAll("button")].forEach((b, i) => {
      const on = b.dataset.v === value;
      b.setAttribute("aria-pressed", String(on));
      if (on) box.style.setProperty("--i", i);
      if (counts) {
        b.dataset.t ||= b.textContent;
        b.textContent = `${b.dataset.t} ${counts[b.dataset.v] || 0}`;
      }
    });
  }

  function render() {
    const d = state.data;
    if (!d) return;
    const list = d.stocks.filter((s) => s.bio === (state.list === "bio") && (s.core || state.scope === "all"));
    const counts = {};
    for (const s of list) counts[s.stage] = (counts[s.stage] || 0) + 1;
    press("shiftList", state.list);
    press("shiftStage", state.stage, counts);
    const inStage = list.filter((s) => s.stage === state.stage);
    const marks = [...new Set(inStage.map((s) => s.mark))].sort((a, b) => a.localeCompare(b, "zh-Hant"));
    if (state.mark && state.mark !== "-cycle" && !marks.includes(state.mark)) state.mark = "";
    $("shiftMark").replaceChildren(new Option("全部", ""), new Option("不看景氣漲價和同業齊漲", "-cycle"), ...marks.map((m) => new Option(m, m)));
    $("shiftMark").value = state.mark;
    const cols = columns();
    if (state.sort.k !== "proof" && !cols.some((c) => c.k === state.sort.k)) state.sort = { k: "proof", dir: -1 };
    const rows = sorted(inStage.filter((s) => (!state.price || s.group === state.price)
      && (!state.mark || (state.mark === "-cycle" ? s.mark !== "景氣漲價" && s.mark !== "同業齊漲" : s.mark === state.mark))), cols);
    $("shiftRule").textContent = RULE[state.stage];
    $("shiftCount").textContent = rows.length === inStage.length ? `${rows.length} 檔` : `${rows.length} 檔／這個階段共 ${inStage.length} 檔`;
    $("shiftMore").hidden = rows.length <= state.shown;
    const shown = rows.slice(0, state.shown), none = "沒有符合的公司";

    $("shiftSort").replaceChildren(new Option("證據多到少", "proof:-1"), ...cols.filter((c) => !c.nosort).flatMap((c) =>
      (c.text ? [[1, ""]] : [[-1, " 高到低"], [1, " 低到高"]]).map(([dir, w]) => new Option(c.t + w, `${c.k}:${dir}`))));
    $("shiftSort").value = `${state.sort.k}:${state.sort.dir}`;
    if (MobileList.media.matches) {
      $("shiftBody").replaceChildren();
      $("shiftCards").innerHTML = shown.length ? shown.map((s) => MobileList.card(esc(s.c), esc(s.n), MARKET[s.m] || "", [],
        cols.slice(2).map((c) => [c.head ? `${c.t}（${c.head}）` : c.t, c.get(s)]))).join("") : `<p class="note">${none}</p>`;
      return;
    }
    $("shiftCards").replaceChildren();
    $("shiftHead").innerHTML = cols.map((c) => {
      const label = `${esc(c.t)}${c.head ? small(esc(c.head)) : ""}`;
      if (c.nosort) return `<th scope="col" class="nosort" data-k="${c.k}">${label}</th>`;
      const on = state.sort.k === c.k;
      return `<th scope="col" tabindex="0" data-k="${c.k}"${on ? ` aria-sort="${state.sort.dir > 0 ? "ascending" : "descending"}"` : ""}>${label}${on ? `<span class="sort-ind">${state.sort.dir > 0 ? "↑" : "↓"}</span>` : ""}</th>`;
    }).join("");
    $("shiftBody").innerHTML = shown.length
      ? shown.map((s) => `<tr data-c="${esc(s.c)}" tabindex="0">${cols.map((c) => `<td class="${c.cls || ""}">${c.get(s)}</td>`).join("")}</tr>`).join("")
      : `<tr><td colspan="${cols.length}" class="na sh-none">${none}</td></tr>`;
  }

  async function show() {
    if (!state.data) {
      loading ||= fetch("data/shift.json", { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
      try { state.data = await loading; } catch (_) {
        loading = null;
        $("shiftNote").textContent = "名單讀取失敗，請重新整理。";
        return;
      }
      const a = state.data.asOf;
      $("shiftNote").textContent = `找出說要做新業務的公司，看它走到哪一步、股價已經漲了多少。股價 ${a.price}、月營收到 ${a.revenue}、財報 ${a.quarter}。`;
    }
    render();
  }

  function change(patch) { Object.assign(state, patch, { shown: PAGE }); render(); }
  for (const [id, key] of [["shiftList", "list"], ["shiftStage", "stage"]]) {
    $(id).addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) change({ [key]: b.dataset.v }); });
  }
  $("shiftScope").addEventListener("change", (e) => change({ scope: e.target.value }));
  $("shiftPrice").addEventListener("change", (e) => change({ price: e.target.value }));
  $("shiftMark").addEventListener("change", (e) => change({ mark: e.target.value }));
  $("shiftSort").addEventListener("change", (e) => { const [k, dir] = e.target.value.split(":"); change({ sort: { k, dir: Number(dir) } }); });
  $("shiftMore").addEventListener("click", () => { state.shown += 300; render(); });
  const headSort = (e) => {
    const th = e.target.closest("th[data-k]:not(.nosort)");
    if (!th) return;
    const k = th.dataset.k, first = k === "c" || k === "n" || k === "mark" ? 1 : -1;
    change({ sort: { k, dir: state.sort.k === k ? -state.sort.dir : first } });
  };
  $("shiftHead").addEventListener("click", headSort);
  $("shiftHead").addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); headSort(e); } });
  for (const id of ["shiftBody", "shiftCards"]) {
    const open = (e) => { const el = e.target.closest("[data-c]"); if (el) App.openStock(el.dataset.c); };
    $(id).addEventListener("click", open);
    $(id).addEventListener("keydown", (e) => { if (e.key === "Enter") open(e); });
  }
  MobileList.media.addEventListener("change", render);
  App.onPage((page) => { if (page === "shift") show(); });
})();
