/* 漲跌幅排行與族群：個股在所選期間的內部人增減、400 張以上大股東持股比例變化。
   兩份資料都不是每日資料，所以每個結果都帶著實際比較的月份／日期，由畫面一起顯示：
   - 內部人：insider_flows.json 的「單月增減」（集中市場買賣＋員工股/RSU，單位張），以整月計。
   - 大股東：集保每週一筆的 400 張以上持股%，取起訖日當天或之前最近一筆相減（百分點）。
   沒有資料一律回傳 null，不當成 0。測試：scripts/test_holder_change.cjs */
const HolderChange = (() => {
  "use strict";
  const DAY = 86400000;
  // 集保每週一筆，春節前後最多隔兩週；超過就當作那段時間沒有資料
  const MAX_STALE = 16 * DAY;
  const time = (day) => Date.parse(`${day}T00:00:00Z`);
  const round = (v, d) => Number(v.toFixed(d)) || 0;

  /** 期間涵蓋的月份 [起, 訖]。漲跌從基準日的下一個交易日算起，基準日是月底時不含那個月。 */
  function monthSpan(from, to) {
    const d = new Date(time(from) + DAY);
    while (d.getUTCDay() % 6 === 0) d.setTime(d.getTime() + DAY);
    const first = d.toISOString().slice(0, 7), last = to.slice(0, 7);
    return [first < last ? first : last, last];
  }

  const monthNo = (m) => Number(m.slice(0, 4)) * 12 + Number(m.slice(5, 7));

  /**
   * 內部人增減（張）。series 為 holding.series：[月份, 總持股, 單月增減, 明細, meta]；latest 為最新已公布月份。
   * 期間內的月份都還沒公布時，改列最新一個月（outside: true）；期間早於資料起點的部分不算（看 from）。
   */
  function insider(series, from, to, latest) {
    if (!latest) return null;
    const [first, last] = monthSpan(from, to);
    const outside = first > latest;
    const lo = outside ? latest : first, hi = last < latest ? last : latest;
    const used = (series || []).filter((s) => s[2] != null && s[0] >= lo && s[0] <= hi);
    if (!used.length || used[used.length - 1][0] !== hi) return null;
    if (monthNo(hi) - monthNo(used[0][0]) !== used.length - 1) return null;   // 中間缺月
    return {
      v: round(used.reduce((sum, s) => sum + s[2], 0), 3),
      rsu: round(used.reduce((sum, s) => sum + (s[4]?.rsu || 0), 0), 3),
      unverified: used.some((s) => s[4]?.verified === false),
      from: used[0][0], to: hi, outside,
    };
  }

  /**
   * 400 張以上持股%的變化（百分點）。points 為由舊到新的 [日期, 持股%或 null]。
   * 期間內沒有新的一筆時，改列最近一週（outside: true）；
   * 期間早於這檔的資料起點時，從第一筆算起（late: true）。
   */
  function big(points, from, to) {
    const known = (points || []).filter((p) => p[1] != null && p[0] <= to);
    const end = known.length - 1;
    if (end < 1 || time(to) - time(known[end][0]) > MAX_STALE) return null;
    let i = end;
    while (i >= 0 && known[i][0] > from) i--;
    const late = i < 0 || time(from) - time(known[i][0]) > MAX_STALE;
    if (late) i++;
    const outside = i === end;
    if (outside) {
      if (late || time(known[end][0]) - time(known[end - 1][0]) > MAX_STALE) return null;
      i--;
    }
    const a = known[i], b = known[end];
    return { v: round(b[1] - a[1], 2), a: a[1], b: b[1], from: a[0], to: b[0], late, outside };
  }

  /** 出現最多次的值；全部是空值時回傳 null。 */
  function mode(values) {
    const n = new Map();
    for (const v of values) if (v) n.set(v, (n.get(v) || 0) + 1);
    return [...n].sort((x, y) => y[1] - x[1])[0]?.[0] ?? null;
  }

  /** 清單裡最多檔採用的比較區間，寫在欄位標題；其他檔另外標日期。 */
  function commonSpan(results) {
    const top = mode([...results].map((r) => r && `${r.from}|${r.to}`));
    if (!top) return null;
    const [from, to] = top.split("|");
    return { from, to };
  }

  /** 2026-12-18 → 12/18、2026-11 → 11 月；和 ref 不同年才寫年份。 */
  function short(day, ref = day) {
    const [y, m, d] = day.split("-");
    const year = y === ref.slice(0, 4) ? "" : `${y}/`;
    return d ? `${year}${Number(m)}/${Number(d)}` : `${year}${Number(m)} 月`;
  }

  function spanText({ from, to }) {
    if (from === to) return short(to);
    return from.length === 7 ? `${short(from, to).replace(" 月", "")}–${short(to)}` : `${short(from, to)}→${short(to)}`;
  }

  return { insider, big, monthSpan, mode, commonSpan, spanText, short };
})();
if (typeof module !== "undefined") module.exports = HolderChange;
