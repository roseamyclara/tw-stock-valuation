/* 模擬投資的操作與共用畫面（window.InvestUI）：星號、買進／調整／賣出視窗、提示訊息、費用設定
 * index.html 與 screener.html 都載入；個股面板（stock-panel.js）開啟時呼叫 InvestUI.mountStar。 */
(() => {
  "use strict";
  const Core = window.InvestCore, Store = window.InvestStore, Data = window.InvestData;
  const { esc } = window.StockPanel.util;

  // ---------------------------------------------------------------- 數字
  const int = (n) => Math.round(n).toLocaleString("en-US");
  const money = (n) => (n == null || !Number.isFinite(n) ? "—" : int(n));
  const signed = (n, f = int) => {
    if (n == null || !Number.isFinite(n)) return '<span class="na">—</span>';
    const zero = f(Math.abs(n)).replace(/[0.,]/g, "") === "";
    return zero ? f(0) : `<span class="${n > 0 ? "pos" : "neg"}">${n > 0 ? "+" : "−"}${f(Math.abs(n))}</span>`;
  };
  const pct = (n) => signed(n, (x) => `${x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`);
  const px = (n) => (n == null ? "—" : n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
  const md = (iso) => (iso ? `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}` : "");
  /** 4,123 股；滿張時附上張數 */
  function sharesText(n) {
    const lots = Math.floor(n / 1000), odd = n % 1000;
    return lots ? `${int(n)} 股（${int(lots)} 張${odd ? ` ${int(odd)} 股` : ""}）` : `${int(n)} 股`;
  }

  // ---------------------------------------------------------------- 提示訊息
  let toastTimer = null;
  function toast(msg, ms = 3200) {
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
  const saved = () => { if (!Store.saved) toast("這個瀏覽器不允許儲存資料，關掉頁面後紀錄會不見", 6000); };

  // ---------------------------------------------------------------- 視窗
  /** 開一個視窗；body 是 HTML，buttons: [{text, value, kind}]。回傳按下的 value，取消是 null */
  function ask({ title, body, buttons, setup }) {
    return new Promise((done) => {
      const dlg = document.createElement("dialog");
      dlg.className = "iv-dialog";
      dlg.setAttribute("aria-label", title);
      dlg.innerHTML = `<form method="dialog"><h3>${esc(title)}</h3>${body}
        <div class="iv-actions">${buttons.map((b) => `<button type="${b.value == null ? "button" : "submit"}" value="${b.value ?? ""}" class="iv-btn${b.kind ? ` is-${b.kind}` : ""}">${esc(b.text)}</button>`).join("")}</div></form>`;
      document.body.appendChild(dlg);
      let out = null;
      const form = dlg.querySelector("form");
      form.addEventListener("submit", (e) => { e.preventDefault(); out = e.submitter ? e.submitter.value : "ok"; dlg.close(); });
      form.querySelectorAll('.iv-actions button[type="button"]').forEach((b) => b.addEventListener("click", () => dlg.close()));
      dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
      // 視窗開著時 Esc 只關視窗，不要連底下的個股面板一起關掉
      dlg.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); dlg.close(); } });
      dlg.addEventListener("close", () => { const v = out; dlg.remove(); done(v); });
      if (setup) setup(dlg);
      dlg.showModal();
    });
  }

  const UNITS = { amount: ["金額", "元"], shares: ["股數", "股"], lots: ["張數", "張"] };

  /** 選倉位：回傳股數，取消回傳 null */
  async function askSize({ title, note = "", price, day, shares, ok }) {
    const cost = Store.get().settings;
    let mode = "shares", n = shares;
    const value = await ask({
      title,
      body: `<p class="iv-line">買入價 <b>${px(price)}</b> 元（${md(day)} 收盤）</p>${note}
        <div class="seg iv-seg" role="group" aria-label="用什麼決定倉位" style="--n:3;--i:1">${Object.entries(UNITS).map(([k, [t]]) =>
          `<button type="button" data-mode="${k}" aria-pressed="${k === mode}">${t}</button>`).join("")}</div>
        <label class="iv-field"><span class="iv-unit-l">買進股數</span><span class="iv-input"><input type="number" inputmode="numeric" min="1" step="1" required><span class="iv-unit">股</span></span></label>
        <p class="iv-line iv-preview" aria-live="polite"></p>`,
      buttons: [{ text: "取消" }, { text: ok, value: "ok", kind: "main" }],
      setup(dlg) {
        const input = dlg.querySelector("input"), pre = dlg.querySelector(".iv-preview"), okBtn = dlg.querySelector(".is-main");
        const paint = () => {
          const v = Number(input.value);
          n = !(v > 0) ? 0 : mode === "amount" ? Core.sharesFor(v, price, 1, cost) : Math.floor(v * (mode === "lots" ? 1000 : 1));
          okBtn.disabled = !(n > 0 && n <= 1e9);
          pre.textContent = n > 0 ? `${sharesText(n)}，買進 ${money(n * price)} 元，手續費 ${money(Core.feeOf(n * price, cost))} 元`
            : v > 0 ? `這個金額買不到 1 股` : "請輸入大於 0 的數字";
        };
        const fill = () => {
          input.value = mode === "amount" ? Math.ceil(n * price + Core.feeOf(n * price, cost)) : mode === "lots" ? n / 1000 : n;
          input.step = mode === "lots" ? "any" : "1";
          input.min = mode === "lots" ? "0.001" : "1";
        };
        input.value = shares;
        dlg.querySelectorAll("[data-mode]").forEach((b, i) => b.addEventListener("click", () => {
          mode = b.dataset.mode;
          dlg.querySelectorAll("[data-mode]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
          dlg.querySelector(".iv-seg").style.setProperty("--i", i);
          dlg.querySelector(".iv-unit-l").textContent = { amount: "買進金額（含手續費）", shares: "買進股數", lots: "買進張數（1 張＝1,000 股）" }[mode];
          dlg.querySelector(".iv-unit").textContent = UNITS[mode][1];
          fill(); paint(); input.focus(); input.select();
        }));
        input.addEventListener("input", paint);
        paint();
      },
    });
    return value === "ok" && n > 0 ? n : null;
  }

  // ---------------------------------------------------------------- 買賣
  const lotsOf = (code) => Store.get().lots.filter((l) => l.code === code);

  /** 依設定算出預設倉位的股數；金額買不到 1 股時就買 1 股 */
  function defaultShares(price) {
    const s = Store.get().settings;
    return s.sizeMode === "shares" ? Math.max(1, Math.floor(s.shares)) : Math.max(1, Core.sharesFor(s.amount, price, 1, s));
  }
  let seq = 0;
  function newLot(code, name, shares, q) {
    const paid = shares * q.price;
    return { id: `${Date.now().toString(36)}${(seq++).toString(36)}`, code, name, buyDate: q.day, buyPrice: q.price, buyShares: shares,
      shares, from: q.day, cost: paid, fee: Core.feeOf(paid, Store.get().settings), cash: 0, other: 0 };
  }

  /** 加星號：收藏，並以最新收盤價用預設倉位買進 */
  async function star(code, name) {
    const q = await Data.price(code).catch(() => null);
    Store.update((d) => {
      d.stars[code] = d.stars[code] || new Date().toISOString();
      if (q && !d.lots.some((l) => l.code === code)) d.lots.push(newLot(code, name, defaultShares(q.price), q));
    });
    saved();
    if (!q) toast(`已收藏 ${name}，但沒有最新收盤價，還沒有買進`, 5000);
    else toast(`已收藏 ${name}，以 ${px(q.price)} 元買進 ${int(lotsOf(code)[0].shares)} 股`);
  }

  async function unstar(code, name) {
    const lots = lotsOf(code);
    if (lots.length) {
      const v = await ask({
        title: `取消收藏 ${name}？`,
        body: `<p class="iv-line">模擬投資裡還有這檔的持股。取消收藏會把持股一起移除，不會記成已賣出。想結算損益，請到模擬投資頁按「賣出」。</p>`,
        buttons: [{ text: "先不要" }, { text: "移除並取消收藏", value: "ok", kind: "main" }],
      });
      if (v !== "ok") return;
    }
    Store.update((d) => { delete d.stars[code]; d.lots = d.lots.filter((l) => l.code !== code); });
    toast(`已取消收藏 ${name}`);
  }

  async function buy(code, name) {
    const q = await Data.price(code).catch(() => null);
    if (!q) { toast(`${name} 沒有最新收盤價，現在不能買進`, 4000); return; }
    const n = await askSize({ title: `買進 ${code} ${name}`, price: q.price, day: q.day, shares: defaultShares(q.price), ok: "買進" });
    if (!n) return;
    Store.update((d) => { d.stars[code] = d.stars[code] || new Date().toISOString(); d.lots.push(newLot(code, name, n, q)); });
    saved();
    toast(`已買進 ${name} ${int(n)} 股`);
  }

  /** 還沒賣過、也還沒結算過除權息的持股可以改倉位 */
  const canResize = (l) => l.from === l.buyDate && l.shares === l.buyShares;
  async function resize(id) {
    const l = Store.get().lots.find((x) => x.id === id);
    if (!l || !canResize(l)) return;
    const n = await askSize({ title: `調整倉位 ${l.code} ${l.name}`, price: l.buyPrice, day: l.buyDate, shares: l.shares, ok: "確定",
      note: `<p class="iv-line">等於當初就買這麼多股，買入價不變。</p>` });
    if (!n) return;
    Store.update((d) => {
      const x = d.lots.find((y) => y.id === id);
      if (!x || !canResize(x)) return;
      const paid = n * x.buyPrice;
      Object.assign(x, { shares: n, buyShares: n, cost: paid, fee: Core.feeOf(paid, d.settings) });
    });
    saved();
  }

  /** 賣出：用最新收盤價，可只賣一部分；ev 是這檔的除權息事件 */
  async function sell(id, ev) {
    const l = Store.get().lots.find((x) => x.id === id);
    if (!l) return;
    const q = await Data.price(l.code).catch(() => null);
    if (!q) { toast(`${l.name} 沒有最新收盤價，現在不能賣出`, 4000); return; }
    const day = q.day > l.from ? q.day : l.from;
    const have = Core.lotNow(l, ev, q.price, day).shares;
    let n = have;
    const v = await ask({
      title: `賣出 ${l.code} ${l.name}`,
      body: `<p class="iv-line">賣出價 <b>${px(q.price)}</b> 元（${md(q.day)} 收盤），目前持有 ${sharesText(have)}</p>
        <label class="iv-field"><span>賣出股數</span><span class="iv-input"><input type="number" inputmode="numeric" min="1" max="${have}" step="1" value="${have}" required><span class="iv-unit">股</span></span></label>
        <div class="iv-quick"><button type="button" class="iv-btn" data-f="1">全部</button><button type="button" class="iv-btn" data-f="0.5">一半</button>${have > 1000 ? '<button type="button" class="iv-btn" data-lot>1 張</button>' : ""}</div>
        <p class="iv-line iv-preview" aria-live="polite"></p>`,
      buttons: [{ text: "取消" }, { text: "賣出", value: "ok", kind: "main" }],
      setup(dlg) {
        const input = dlg.querySelector("input"), pre = dlg.querySelector(".iv-preview"), okBtn = dlg.querySelector(".is-main");
        const paint = () => {
          n = Math.floor(Number(input.value));
          const r = n > 0 && n <= have ? Core.sell(l, ev, n, q.price, day, Store.get().settings) : null;
          okBtn.disabled = !r;
          pre.innerHTML = r ? `手續費 ${money(r.sold.sellFee)} 元、證交稅 ${money(r.sold.tax)} 元<br>賣出後損益 ${signed(r.sold.total)} 元（${pct(r.sold.ret)}）` : `請輸入 1 到 ${int(have)}`;
        };
        input.addEventListener("input", paint);
        dlg.querySelectorAll(".iv-quick button").forEach((b) => b.addEventListener("click", () => {
          input.value = b.dataset.f ? Math.max(1, Math.floor(have * Number(b.dataset.f))) : 1000;
          paint();
        }));
        paint();
      },
    });
    if (v !== "ok") return;
    let r = null;
    Store.update((d) => {
      const i = d.lots.findIndex((x) => x.id === id);
      if (i < 0) return;
      r = Core.sell(d.lots[i], ev, n, q.price, day, d.settings);
      if (!r) return;
      d.sold.unshift(r.sold);
      if (r.rest) d.lots[i] = r.rest; else d.lots.splice(i, 1);
    });
    saved();
    if (r) toast(`已賣出 ${l.name} ${int(r.sold.shares)} 股，損益 ${r.sold.total >= 0 ? "+" : "−"}${int(Math.abs(r.sold.total))} 元`);
  }

  // ---------------------------------------------------------------- 個股面板的星號
  const STAR = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m10 2.6 2.3 4.7 5.1.7-3.7 3.6.9 5.1L10 14.3l-4.6 2.4.9-5.1L2.6 8l5.1-.7z"/></svg>';
  /** head 是面板標題列；星號放在關閉鈕前面，持股摘要放在標題列下面 */
  function mountStar(head, code, name) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "iv-star";
    head.insertBefore(btn, head.querySelector(".close"));
    const line = document.createElement("p");
    line.className = "iv-held";
    head.after(line);
    const paint = () => {
      const d = Store.get(), on = !!d.stars[code], lots = lotsOf(code);
      btn.setAttribute("aria-pressed", String(on));
      btn.innerHTML = `${STAR}<span>${on ? "已收藏" : "收藏"}</span>`;
      btn.title = on ? "取消收藏" : "收藏並加入模擬投資，用最新收盤價買進";
      btn.setAttribute("aria-label", on ? `取消收藏 ${name}` : `收藏 ${name} 並加入模擬投資`);
      line.hidden = !lots.length;
      if (lots.length) {
        const n = lots.reduce((a, l) => a + l.shares, 0);
        const one = lots.length === 1 ? lots[0] : null;
        line.innerHTML = `模擬投資持有 ${sharesText(n)}${one ? `，買入價 ${px(one.buyPrice)}（${md(one.buyDate)} 收盤）` : `，共 ${lots.length} 筆`}
          ${one && canResize(one) ? '<button type="button" data-size>調整倉位</button>' : ""}<a href="./#sim">看模擬投資</a>`;
        line.querySelector("[data-size]")?.addEventListener("click", () => resize(one.id));
        line.querySelector("a").addEventListener("click", (e) => {
          // 首頁：先關面板再換頁，網址才不會停在 …/代號；三率篩選頁照一般連結走
          if (!window.InvestApp) return;
          e.preventDefault();
          window.InvestApp.go("sim");
        });
      }
    };
    let busy = false;
    btn.addEventListener("click", async () => {
      if (busy) return;
      busy = true;
      try { await (Store.get().stars[code] ? unstar(code, name) : star(code, name)); } finally { busy = false; }
    });
    const off = Store.subscribe(() => { if (!btn.isConnected) { off(); return; } paint(); });
    paint();
  }

  // ---------------------------------------------------------------- 費用設定（兩頁共用）
  function mountCost(box) {
    const F = [["feeRate", "手續費率", "%", "any"], ["minFee", "最低手續費", "元", "1"], ["taxRate", "證交稅率", "%", "any"]];
    const s = Store.get().settings;
    box.innerHTML = `<summary></summary><div class="iv-cost">${F.map(([k, t, u, step]) =>
      `<label class="iv-field"><span>${t}</span><span class="iv-input"><input type="number" inputmode="decimal" min="0" max="${k === "minFee" ? 1000 : 5}" step="${step}" data-k="${k}" value="${s[k]}"><span class="iv-unit">${u}</span></span></label>`).join("")}</div>
      <p class="note">預設是券商牌告的 0.1425%、最低 20 元，證交稅只在賣出時收 0.3%。你的券商有折扣就自己改，例如 6 折填 0.0855。零股的最低手續費多半較低，也可以改。</p>`;
    const paint = () => {
      const c = Store.get().settings;
      box.querySelector("summary").textContent = `費用：手續費 ${c.feeRate}%（最低 ${c.minFee} 元）、證交稅 ${c.taxRate}%`;
      box.querySelectorAll("[data-k]").forEach((i) => { if (document.activeElement !== i) i.value = c[i.dataset.k]; });
    };
    box.querySelectorAll("[data-k]").forEach((i) => i.addEventListener("change", () => {
      const v = Number(i.value);
      if (i.value !== "" && v >= 0 && v <= Number(i.max)) Store.update((d) => { d.settings[i.dataset.k] = v; });
      paint();
    }));
    Store.subscribe(paint);
    paint();
  }

  // 側邊欄「模擬投資」旁邊的持股檔數
  const badge = document.getElementById("simCount");
  const paintBadge = () => {
    if (!badge) return;
    const n = new Set(Store.get().lots.map((l) => l.code)).size;
    badge.hidden = !n;
    badge.textContent = n;
  };
  Store.subscribe(paintBadge);
  paintBadge();

  window.InvestUI = { int, money, signed, pct, px, md, sharesText, toast, ask, buy, sell, resize, canResize, unstar, mountStar, mountCost, STAR };
})();
