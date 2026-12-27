/* 模擬投資頁（index.html#sim） */
(() => {
  "use strict";
  const Core = window.InvestCore, Store = window.InvestStore, Data = window.InvestData, UI = window.InvestUI, App = window.InvestApp;
  const { esc } = window.StockPanel.util;
  const { money, signed, pct, px, md, int } = UI;
  const root = document.getElementById("simSection");
  if (!root || !App) return;
  const $ = (s) => root.querySelector(s);

  let shown = false, run = 0;
  const events = new Map(); // 代號 → 除權息與換股事件
  const odd = new Map();    // 持股編號 → 查不到原因的價格斷點（或 null）；興櫃的減資沒有整批資料，用股價檢查

  /** 興櫃持股在買進後有沒有查不到的股本變動；畫面先出來，查到再補標 */
  async function checkOdd(lots) {
    let found = false;
    for (const l of lots) {
      if (odd.has(l.id) || (App.row(l.code) || {}).m !== "esb") continue;
      odd.set(l.id, null);
      try {
        const [{ rows }, didx] = await Promise.all([Data.closes(l.code, l.buyDate), Data.divIndex()]);
        const j = Core.breaks(rows, events.get(l.code) || [], l.buyDate, "9999-12-31", didx.redFrom)[0];
        if (j) { odd.set(l.id, j); found = true; }
      } catch (_) { odd.delete(l.id); }
    }
    if (found) render();
  }

  async function render() {
    if (!shown) return;
    const me = ++run;
    const d = Store.get();
    const codes = [...new Set([...d.lots.map((l) => l.code), ...Object.keys(d.stars)])];
    $("#simEmpty").hidden = codes.length > 0 || d.sold.length > 0;
    $("#simBody").hidden = !(codes.length || d.sold.length);
    let last = null, evOf = null, divNote = "";
    if (codes.length) {
      try { last = await Data.last(); } catch (_) { /* 下面顯示讀不到 */ }
      const oldest = d.lots.map((l) => l.from).sort()[0];
      if (oldest) {
        try {
          evOf = await Data.events(oldest);
          for (const c of new Set(d.lots.map((l) => l.code))) events.set(c, evOf(c, await Data.splits(c)));
        } catch (_) { divNote = "股利資料讀取失敗，下面的損益暫時沒有算到股息。"; }
      }
    }
    if (me !== run) return; // 等待期間又重畫過
    $("#simAsof").textContent = last ? `價格更新到 ${last.asOf}，交易日收盤後更新。` : codes.length ? "收盤價讀取失敗，請重新整理。" : "";
    $("#simWarn").hidden = !divNote;
    $("#simWarn").textContent = divNote;

    const quote = (c) => (last && last.p[c] ? { day: last.p[c][0], price: last.p[c][1] / 100 } : null);
    const rows = d.lots.map((l) => {
      const q = quote(l.code);
      return { l, q, now: q ? Core.lotNow(l, events.get(l.code) || [], q.price, q.day) : null };
    });
    const sum = (f) => rows.reduce((a, r) => a + (r.now ? f(r) : 0), 0);
    const cost = sum((r) => r.l.cost + r.l.fee), total = sum((r) => r.now.total);
    const realized = d.sold.reduce((a, s) => a + s.total, 0);
    const kpi = (k, v, sub = "") => `<div><div class="k">${k}</div><div class="v">${v}</div>${sub ? `<div class="s">${sub}</div>` : ""}</div>`;
    $("#simKpi").innerHTML = kpi("持有成本", money(cost), "含買進手續費")
      + kpi("目前市值", money(sum((r) => r.now.value)))
      + kpi("價差", signed(sum((r) => r.now.gain)))
      + kpi("股息", signed(sum((r) => r.now.cash)))
      + kpi("持有中損益", signed(total), cost ? pct(total / cost * 100) : "")
      + kpi("已賣出損益", signed(realized), d.sold.length ? `${d.sold.length} 筆` : "");

    // 持有中
    const name = (l) => `<button type="button" class="iv-name" data-open="${esc(l.code)}"><b>${esc(l.name)}</b><span>${esc(l.code)}</span></button>`;
    const stale = (r) => (r.q && last && r.q.day < last.asOf ? ` <small>${md(r.q.day)}</small>` : "");
    const flag = (l) => {
      const j = odd.get(l.id);
      return j ? ` <span class="iv-flag">待確認</span><small>${md(j.d)} 股價從 ${px(j.before)} 變成 ${px(j.after)}，可能有查不到的減資或換股，損益先不要當真</small>` : "";
    };
    const COLS = [
      ["個股", (r) => name(r.l) + flag(r.l)],
      ["買入價", (r) => `${px(r.l.buyPrice)}<small>${esc(r.l.buyDate)}</small>`],
      ["股數", (r) => `${int(r.now ? r.now.shares : r.l.shares)}${UI.canResize(r.l) ? `<button type="button" class="iv-mini" data-size="${esc(r.l.id)}" aria-label="調整 ${esc(r.l.name)} 的倉位">調整</button>` : ""}`],
      ["最新收盤", (r) => (r.q ? px(r.q.price) + stale(r) : "—")],
      ["市值", (r) => (r.now ? money(r.now.value) : "—")],
      ["價差", (r) => (r.now ? signed(r.now.gain) : "—")],
      ["股息", (r) => (r.now ? signed(r.now.cash) : "—")],
      ["損益", (r) => (r.now ? `${signed(r.now.total)}<small>${pct(r.now.ret)}</small>` : "—")],
      ["", (r) => `<span class="iv-row-btns"><button type="button" class="iv-btn" data-buy="${esc(r.l.code)}" data-name="${esc(r.l.name)}">加買</button><button type="button" class="iv-btn is-main" data-sell="${esc(r.l.id)}">賣出</button></span>`],
    ];
    $("#simHoldHead").textContent = `持有中${rows.length ? `　${rows.length} 筆` : ""}`;
    $("#simHold").innerHTML = rows.length ? table(COLS, rows) : `<p class="note">目前沒有持股。</p>`;

    if (rows.length) checkOdd(d.lots);

    // 收藏但沒有持股
    const idle = Object.keys(d.stars).filter((c) => !d.lots.some((l) => l.code === c));
    $("#simIdleBox").hidden = !idle.length;
    $("#simIdle").innerHTML = idle.map((c) => {
      const n = (App.row(c) || {}).n || c, q = quote(c);
      return `<li>${name({ code: c, name: n })}<span class="iv-idle-p">${q ? px(q.price) : "—"}</span>
        <button type="button" class="iv-btn" data-buy="${esc(c)}" data-name="${esc(n)}">買進</button>
        <button type="button" class="iv-btn" data-unstar="${esc(c)}" data-name="${esc(n)}">取消收藏</button></li>`;
    }).join("");

    // 已賣出
    $("#simSoldBox").hidden = !d.sold.length;
    const SOLD = [
      ["個股", (s) => name(s)],
      ["買入價", (s) => `${px(s.buyPrice)}<small>${esc(s.buyDate)}</small>`],
      ["賣出價", (s) => `${px(s.sellPrice)}<small>${esc(s.sellDate)}</small>`],
      ["股數", (s) => int(s.shares)],
      ["價差", (s) => signed(s.gain)],
      ["股息", (s) => signed(s.cash)],
      ["費用", (s) => money((s.fee || 0) + (s.sellFee || 0) + (s.tax || 0))],
      ["損益", (s) => `${signed(s.total)}<small>${pct(s.ret)}</small>`],
      ["", (s) => `<span class="iv-row-btns"><button type="button" class="iv-btn" data-del="${esc(s.id)}" data-name="${esc(s.name)}">刪除紀錄</button></span>`],
    ];
    $("#simSold").innerHTML = d.sold.length ? table(SOLD, d.sold) : "";
  }

  /** 桌機是表格、手機每列變成一張卡（CSS 用 data-t 顯示欄名） */
  function table(cols, rows) {
    return `<div class="iv-scroll"><table class="iv-table"><thead><tr>${cols.map(([t]) => `<th scope="col">${t || '<span class="sr-only">操作</span>'}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr>${cols.map(([t, f]) => `<td data-t="${t}">${f(r)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }

  root.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    const x = b.dataset;
    if (x.open) App.openStock(x.open);
    else if (x.size) UI.resize(x.size);
    else if (x.buy) UI.buy(x.buy, x.name);
    else if (x.sell) { const l = Store.get().lots.find((y) => y.id === x.sell); if (l) UI.sell(x.sell, events.get(l.code) || []); }
    else if (x.unstar) UI.unstar(x.unstar, x.name);
    else if (x.del) {
      const v = await UI.ask({ title: `刪除 ${x.name} 的賣出紀錄？`, body: `<p class="iv-line">刪掉後不會再算進「已賣出損益」，也不能復原。</p>`,
        buttons: [{ text: "先不要" }, { text: "刪除", value: "ok", kind: "main" }] });
      if (v === "ok") Store.update((d) => { d.sold = d.sold.filter((s) => s.id !== x.del); });
    }
  });

  // ---------------------------------------------------------------- 預設倉位
  const seg = $("#simSizeSeg"), input = $("#simSize");
  function paintSize() {
    const s = Store.get().settings, amount = s.sizeMode === "amount";
    seg.querySelectorAll("button").forEach((b, i) => {
      const on = b.dataset.by === s.sizeMode;
      b.setAttribute("aria-pressed", String(on));
      if (on) seg.style.setProperty("--i", i);
    });
    if (document.activeElement !== input) input.value = amount ? s.amount : s.shares;
    $("#simSizeUnit").textContent = amount ? "元" : "股";
    $("#simSizeHint").textContent = amount ? "買得起幾股就買幾股，零股也算。" : "1 張是 1,000 股，不到 1,000 就是零股。";
  }
  seg.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b) Store.update((d) => { d.settings.sizeMode = b.dataset.by; });
  });
  input.addEventListener("change", () => {
    const v = Math.floor(Number(input.value));
    if (v > 0 && v <= 1e10) Store.update((d) => { d.settings[d.settings.sizeMode === "amount" ? "amount" : "shares"] = v; });
    input.blur();
    paintSize();
  });
  UI.mountCost($("#simCost"));

  Store.subscribe(() => { paintSize(); render(); });
  paintSize();
  App.onPage((page) => { shown = page === "sim"; render(); });
})();
