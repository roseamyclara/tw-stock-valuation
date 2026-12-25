/* 漲跌幅排行與族群：自訂日期區間。
   計算規則與 scripts/build_movers.py 相同（基準日收盤比到結束日收盤、停牌往前找最多 3 個交易日、
   上市櫃期間內有分割／減資等價格斷層就不列入），改任一邊時兩邊要一起改；
   scripts/test_mover_range.cjs 會拿固定區間逐欄核對。資料由 scripts/build_closes.py 產生。 */
const MoverRange = (() => {
  "use strict";
  const MARKETS = ["listed", "otc", "esb"];
  const TOP_N = 40, MIN_GROUP = 3, TOP_GROUPS = 25, LOOKBACK = 3;

  /** 四捨五入到小數兩位；剛好一半時取偶數，與 Python round() 一致（只有 x.xx5 恰為八分之幾時會遇到）。 */
  function rnd(v) {
    if (Number.isInteger(v * 8) && !Number.isInteger(v * 4)) {
      const low = Math.floor(v * 100);
      return (low % 2 === 0 ? low : low + 1) / 100;
    }
    return Number(v.toFixed(2)) || 0;
  }

  /** 線性內插分位數，等同 statistics.quantiles(method="inclusive")；vals 須已由小到大排序。 */
  function quantile(vals, quarter) {
    const at = quarter * (vals.length - 1);
    const j = Math.floor(at / 4), delta = at % 4;
    return delta ? (vals[j] * (4 - delta) + vals[j + 1] * delta) / 4 : vals[j];
  }

  const byText = (a, b) => (a < b ? -1 : a > b ? 1 : 0);

  /** 不晚於 day 的最後一個交易日；早於資料起點時回傳 -1。 */
  function indexOnOrBefore(dates, day) {
    let i = dates.length - 1;
    while (i >= 0 && dates[i] > day) i--;
    return i;
  }

  /** 算某兩個交易日需要哪些月檔（含停牌時往前找的日子）。 */
  function monthsFor(dates, start, end) {
    const out = new Set();
    for (const i of [start, end]) {
      for (let j = i; j >= Math.max(0, i - LOOKBACK); j--) out.add(dates[j].slice(0, 7));
    }
    return [...out];
  }

  function computeGroups(returns, tagsOf, newAreaTags) {
    const byTag = new Map();
    for (const [code, r] of returns) {
      for (const tag of new Set(tagsOf(code))) {
        if (!byTag.has(tag)) byTag.set(tag, []);
        byTag.get(tag).push([code, r]);
      }
    }
    const groups = [];
    for (const [tag, members] of byTag) {
      if (members.length < MIN_GROUP) continue;
      const vals = members.map((m) => m[1]).sort((a, b) => a - b);
      const up = [...members].sort((a, b) => b[1] - a[1] || byText(a[0], b[0]));
      const down = [...members].sort((a, b) => a[1] - b[1] || byText(a[0], b[0]));
      const pack = (list) => ({ top: list.slice(0, 3).map((m) => m[0]), members: list.map(([c, r]) => [c, rnd(r)]) });
      groups.push({
        tag, n: members.length, med: rnd(quantile(vals, 2)),
        p25: rnd(quantile(vals, 1)), p75: rnd(quantile(vals, 3)), up: pack(up), down: pack(down),
      });
    }
    groups.sort((a, b) => b.med - a.med || byText(a.tag, b.tag));
    const area = groups.filter((g) => newAreaTags.has(g.tag));
    const plain = (g, dir) => ({ tag: g.tag, n: g.n, med: g.med, ...g[dir] });
    const ranked = (g, dir, q) => ({ tag: g.tag, n: g.n, med: g.med, q, ...g[dir] });
    return {
      groups: groups.filter((g) => g.med > 0).slice(0, TOP_GROUPS).map((g) => plain(g, "up")),
      groupsDown: [...groups].reverse().filter((g) => g.med < 0).slice(0, TOP_GROUPS).map((g) => plain(g, "down")),
      newAreaGroups: area.filter((g) => g.p75 > 0)
        .sort((a, b) => b.p75 - a.p75 || byText(a.tag, b.tag)).map((g) => ranked(g, "up", g.p75)),
      newAreaGroupsDown: area.filter((g) => g.p25 < 0)
        .sort((a, b) => a.p25 - b.p25 || byText(a.tag, b.tag)).map((g) => ranked(g, "down", g.p25)),
    };
  }

  /** 回傳與 movers.json 單一期間相同結構的物件，另加 to（結束日）與 skipped（因價格斷層未列入的檔數）。 */
  function compute({ index, months, rows, tagsOf, start, end }) {
    const { dates } = index;
    const priceAt = (code, i) => {
      for (let j = i; j >= Math.max(0, i - LOOKBACK); j--) {
        const month = months[dates[j].slice(0, 7)];
        const v = month.p[code]?.[month.dates.indexOf(dates[j])];
        if (v != null) return v;
      }
      return null;
    };
    const meta = new Map(rows.map((r) => [r.c, r]));
    const all = [];
    const skipped = { listed: 0, otc: 0, esb: 0 };
    for (const r of rows) {
      const now = priceAt(r.c, end), then = priceAt(r.c, start);
      if (!now || !then) continue;
      if (r.m !== "esb" && (index.gaps[r.c] || []).some(([a, b]) => a >= start && b <= end)) {
        skipped[r.m]++;
        continue;
      }
      all.push([r.c, (now / then - 1) * 100]);
    }
    const item = ([c, r]) => {
      const row = meta.get(c);
      return { c, n: row.n, r: rnd(r), p: row.p, t: tagsOf(c).slice(0, 3), i: row.i };
    };
    const newAreaTags = new Set(index.newAreaTags);
    const out = {
      days: end - start, from: dates[start], to: dates[end],
      counts: {}, skipped, markets: {}, losers: {}, groupsByMarket: {},
    };
    for (const m of MARKETS) {
      const sel = all.filter(([c]) => meta.get(c).m === m);
      out.counts[m] = sel.length;
      out.markets[m] = [...sel].sort((a, b) => b[1] - a[1] || byText(a[0], b[0]))
        .slice(0, TOP_N).filter((x) => x[1] > 0).map(item);
      out.losers[m] = [...sel].sort((a, b) => a[1] - b[1] || byText(a[0], b[0]))
        .slice(0, TOP_N).filter((x) => x[1] < 0).map(item);
      out.groupsByMarket[m] = computeGroups(sel, tagsOf, newAreaTags);
    }
    return out;
  }

  return { compute, indexOnOrBefore, monthsFor, rnd, quantile };
})();
if (typeof module !== "undefined") module.exports = MoverRange;
