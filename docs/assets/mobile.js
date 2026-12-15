// Both lists use the same columns and formatted values as their desktop tables.
const MobileList = (() => {
  const media = matchMedia("(max-width: 860px)");
  const list = document.getElementById("mobileResults");
  const sort = document.getElementById("listSort");

  document.querySelectorAll(".filter-toggle").forEach(button => {
    button.onclick = () => button.setAttribute("aria-expanded", button.getAttribute("aria-expanded") !== "true");
  });

  function render(cols, order, change, rows, card, open, empty) {
    const options = cols.filter(c => !c.nosort);
    sort.replaceChildren(...options.flatMap(c => [-1, 1].map(dir =>
      new Option(c.t + (dir < 0 ? " ↓ 降冪" : " ↑ 升冪"), c.k + ":" + dir))));
    sort.value = order.k + ":" + order.dir;
    sort.onchange = () => {
      const [k, dir] = sort.value.split(":");
      change({ k, dir: Number(dir) });
    };
    list.innerHTML = rows.length ? rows.map(card).join("") : empty;
    list.onclick = e => {
      const row = e.target.closest("[data-c]");
      if (row && !e.target.closest("a")) open(row.dataset.c);
    };
    list.onkeydown = e => {
      if (e.target.matches("[data-c]") && ["Enter", " "].includes(e.key)) {
        e.preventDefault();
        open(e.target.dataset.c);
      }
    };
  }

  function card(code, name, market, tags, fields) {
    return `<article class="scard" data-c="${code}" role="button" tabindex="0">
      <div class="scard-name"><span class="scard-code">${code}</span>${name}<span class="mkt">${market}</span></div>
      <div class="scard-tags">${tags.map(t => `<span class="tag static">${t}</span>`).join("")}</div>
      <div class="scard-metrics">${fields.map(([label, value]) =>
        `<div class="m"><div class="mk">${label}</div><div class="mv">${value}</div></div>`).join("")}</div>
    </article>`;
  }
  return { media, render, card };
})();
