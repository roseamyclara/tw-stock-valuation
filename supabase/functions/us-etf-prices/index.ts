// @ts-nocheck
// 美股 ETF 每日收盤價（Alpaca，IEX 交易所）。只給網站主人登入後看，不存檔、不寫進紀錄。
//
// 為什麼不寫進網站資料：Alpaca 的資料不能轉給別人，而這個網站、程式庫和 GitHub Actions 紀錄都是公開的。
// 所以每次由這支函式現抓，只回給通過身分檢查的人。
//
// 部署：Supabase 後台 → Edge Functions → Deploy a new function → Via Editor，名稱 us-etf-prices，整份貼上。
//       不需要任何套件，所以貼上就能用。
// 密鑰（Edge Functions → Secrets，只有你自己填）：
//   ALPACA_KEY_ID       Alpaca 的 API Key ID
//   ALPACA_SECRET_KEY   Alpaca 的 Secret Key
//   ETF_OWNER_EMAIL     選填。登入網站的 Google 帳號不是後台管理員時才需要
// SUPABASE_URL、SUPABASE_ANON_KEY 由 Supabase 自動提供。
//
// 呼叫（POST JSON）：
//   {mode:"status", since}            → {ok, days:[交易日], latest}
//   {mode:"range", symbols, start, end} → {d:[日期], p:{代號:[收盤價或 null]}}，原始價，沒有還原分割
//   {mode:"splits", start, end}       → {s:{代號:[[日期, 舊價換成新單位要乘多少]]}}
//   {mode:"check", part}              → 只有彙總統計，不含任何價格；給本專案的 GitHub Actions 核對用

const DATA = "https://data.alpaca.markets";
const FEED = "iex"; // 免費的模擬帳號只能用 IEX 的資料
const ORIGINS = ["https://roseamyclara.github.io"];
const REPO = "roseamyclara/tw-stock-valuation";
const BATCH = 800;       // 一次問幾檔
const PARALLEL = 6;
const DAY = 86400000;
const MEMO_MS = 10 * 60 * 1000;

class Fail extends Error {
  constructor(code, status) { super(code); this.code = code; this.status = status; }
}

const isDay = (s) => typeof s === "string" && /^\d{4}-\d{2}-\d{2}$/.test(s) && !isNaN(Date.parse(s));
const addDays = (d, n) => new Date(Date.parse(d) + n * DAY).toISOString().slice(0, 10);
const span = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / DAY);

/** 紐約現在的日期，以及今天的收盤價定了沒（16:20 以後才算）。 */
function newYork(now = new Date()) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(now).map((x) => [x.type, x.value]));
  return { day: `${p.year}-${p.month}-${p.day}`, closed: Number(p.hour) * 60 + Number(p.minute) >= 16 * 60 + 20 };
}
/** 收盤價已經確定的最後一天。 */
const lastDone = () => { const n = newYork(); return n.closed ? n.day : addDays(n.day, -1); };

async function alpaca(path, params) {
  const id = Deno.env.get("ALPACA_KEY_ID"), secret = Deno.env.get("ALPACA_SECRET_KEY");
  if (!id || !secret) throw new Fail("no_keys", 503);
  const res = await fetch(`${DATA}${path}?${new URLSearchParams(params)}`, {
    headers: { "APCA-API-KEY-ID": id.trim(), "APCA-API-SECRET-KEY": secret.trim() }, signal: AbortSignal.timeout(20000),
  });
  if (res.ok) return await res.json();
  const text = await res.text().catch(() => "");
  if (res.status === 401) throw new Fail("bad_keys", 502);
  if (res.status === 403) throw new Fail("not_allowed", 502);
  if (res.status === 429) throw new Fail("too_many", 429);
  const bad = res.status === 400 && /invalid symbol\W+([A-Z0-9.\-]+)/i.exec(text);
  if (res.status === 414 || res.status === 431) throw new Fail("too_long", 502);
  if (bad) { const e = new Fail("bad_symbol", 400); e.symbol = bad[1].toUpperCase(); throw e; }
  throw new Fail("upstream", 502);
}

async function pool(jobs) {
  const out = new Array(jobs.length);
  let i = 0;
  await Promise.all(Array.from({ length: Math.min(PARALLEL, jobs.length) }, async () => {
    while (i < jobs.length) { const k = i++; out[k] = await jobs[k](); }
  }));
  return out;
}

/** 一批代號的日收盤價。代號被拒絕時拿掉那一檔再試。 */
async function bars(symbols, start, end) {
  let list = symbols;
  for (let tries = 0; tries < 20 && list.length; tries++) {
    const rows = [];
    try {
      let token = null;
      do {
        const q = { symbols: list.join(","), timeframe: "1Day", start, end, limit: "10000", adjustment: "raw", feed: FEED };
        if (token) q.page_token = token;
        const j = await alpaca("/v2/stocks/bars", q);
        for (const [t, a] of Object.entries(j.bars || {})) for (const b of a) rows.push([t, b.t.slice(0, 10), b.c]);
        token = j.next_page_token;
      } while (token);
      return rows;
    } catch (e) {
      if (e.code === "too_long" && list.length > 1) { // 網址太長就分兩半
        const h = list.length >> 1;
        return [...await bars(list.slice(0, h), start, end), ...await bars(list.slice(h), start, end)];
      }
      if (e.code !== "bad_symbol" || !list.includes(e.symbol)) throw e;
      list = list.filter((t) => t !== e.symbol);
    }
  }
  return [];
}

async function range(symbols, start, end) {
  const stop = lastDone();
  if (end > stop) end = stop;
  if (start > end) return { d: [], p: {} };
  const jobs = [];
  for (let i = 0; i < symbols.length; i += BATCH) jobs.push(() => bars(symbols.slice(i, i + BATCH), start, end));
  const rows = (await pool(jobs)).flat().filter((r) => r[1] >= start && r[1] <= end && r[2] > 0);
  const d = [...new Set(rows.map((r) => r[1]))].sort();
  const at = new Map(d.map((x, i) => [x, i]));
  const p = {};
  for (const [t, day, c] of rows) (p[t] ||= new Array(d.length).fill(null))[at.get(day)] = c;
  return { d, p };
}

async function splits(start, end) {
  const s = {};
  let token = null;
  do {
    const q = { types: "forward_split,reverse_split", start, end, limit: "1000" };
    if (token) q.page_token = token;
    const j = await alpaca("/v1/corporate-actions", q);
    const c = j.corporate_actions || {};
    for (const x of [...(c.forward_splits || []), ...(c.reverse_splits || [])]) {
      const day = x.ex_date || x.process_date, k = Number(x.old_rate) / Number(x.new_rate);
      if (!x.symbol || !isDay(day) || !(k > 0)) continue;
      (s[x.symbol] ||= []).push([day, k]);
    }
    token = j.next_page_token;
  } while (token);
  return { s };
}

async function status(since) {
  const end = lastDone();
  const from = isDay(since) && span(since, end) <= 400 ? since : addDays(end, -12);
  const r = await range(["SPY"], from, end);
  return { ok: true, days: r.d, latest: r.d[r.d.length - 1] || null };
}

// ---------------------------------------------------------------- 身分
const owners = new Map(); // 權杖雜湊 → 到期時間；同一台機器上十分鐘內不重查
async function digest(s) {
  const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return Array.from(new Uint8Array(b), (x) => x.toString(16).padStart(2, "0")).join("");
}
async function requireOwner(req) {
  const token = (req.headers.get("Authorization") || "").replace(/^Bearer\s+/i, "");
  if (!token) throw new Fail("sign_in", 401);
  const key = await digest(token);
  if ((owners.get(key) || 0) > Date.now()) return;
  const url = Deno.env.get("SUPABASE_URL");
  const apikey = Deno.env.get("SUPABASE_ANON_KEY") || req.headers.get("apikey") || "";
  const headers = { Authorization: `Bearer ${token}`, apikey, "Content-Type": "application/json" };
  const u = await fetch(`${url}/auth/v1/user`, { headers });
  if (!u.ok) throw new Fail("sign_in", 401);
  const user = await u.json();
  if (!user || !user.id) throw new Fail("sign_in", 401);
  // 網站主人：後台管理員，或 ETF_OWNER_EMAIL 指定、而且是用 Google 登入的帳號
  const mail = (Deno.env.get("ETF_OWNER_EMAIL") || "").trim().toLowerCase();
  const google = ((user.app_metadata || {}).providers || []).includes("google");
  let ok = !!mail && google && !!user.email_confirmed_at && String(user.email || "").toLowerCase() === mail;
  if (!ok) {
    const r = await fetch(`${url}/rest/v1/rpc/is_login_admin`, { method: "POST", headers, body: "{}" });
    ok = r.ok && (await r.json()) === true;
  }
  if (!ok) throw new Fail("not_owner", 403);
  if (owners.size > 50) owners.clear();
  owners.set(key, Date.now() + MEMO_MS);
}

/** 只接受本專案 GitHub Actions 簽發的短期身分憑證（OIDC）。回它的 commit。 */
async function requireActions(req) {
  const raw = req.headers.get("x-actions-token") || "";
  const [h, p, s] = raw.split(".");
  if (!h || !p || !s) throw new Fail("sign_in", 401);
  const bytes = (x) => Uint8Array.from(atob(x.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
  let head, claims;
  try { [head, claims] = [h, p].map((x) => JSON.parse(new TextDecoder().decode(bytes(x)))); } catch { throw new Fail("sign_in", 401); }
  const iss = "https://token.actions.githubusercontent.com", now = Date.now() / 1000;
  if (head.alg !== "RS256" || claims.iss !== iss || claims.aud !== "us-etf-prices" || claims.repository !== REPO ||
    !(claims.exp > now) || !(claims.nbf <= now + 60)) throw new Fail("not_owner", 403);
  const jwks = await (await fetch(`${iss}/.well-known/jwks`)).json();
  const k = (jwks.keys || []).find((x) => x.kid === head.kid);
  if (!k) throw new Fail("not_owner", 403);
  const key = await crypto.subtle.importKey("jwk", { kty: k.kty, n: k.n, e: k.e, alg: "RS256", ext: true },
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  if (!(await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, bytes(s), new TextEncoder().encode(`${h}.${p}`)))) throw new Fail("not_owner", 403);
  if (!/^[0-9a-f]{40}$/.test(claims.sha || "")) throw new Fail("bad_request", 400);
  return claims.sha;
}

// ---------------------------------------------------------------- 核對（只回彙總數字，不回價格，也不回單一檔的差異）
const at = (a, q) => a.length ? Number(a[Math.min(a.length - 1, Math.floor(a.length * q))].toFixed(3)) : null;
const summary = (v) => {
  const a = v.map(Math.abs).sort((x, y) => x - y);
  const within = (x) => a.filter((y) => y <= x).length;
  return { n: a.length, median: at(a, 0.5), p90: at(a, 0.9), p99: at(a, 0.99), within01: within(0.1), within05: within(0.5), within1: within(1), over3: a.length - within(3) };
};
const PARTS = {
  // 最近有多少檔有價格
  async coverage({ all, big, end }) {
    const recent = await range(all, addDays(end, -30), end), n = recent.d.length;
    const has = (t, k) => (recent.p[t] || []).slice(-k).some((x) => x != null);
    return {
      latest: recent.d[n - 1], etfs: all.length, big: big.size,
      ...Object.fromEntries([["day", 1], ["week", 5], ["month", n]].map(([name, k]) =>
        [name, { all: all.filter((t) => has(t, k)).length, big: all.filter((t) => big.has(t) && has(t, k)).length }])),
    };
  },
  // 和證管會檔案裡的官方收盤價比：收盤價差幾 %，以及兩週到一個月的漲跌幅差幾個百分點
  async close({ all, big, ix, get }) {
    const m0 = addDays(ix.to, -25), sec = [];
    for (const m of new Set([m0.slice(0, 7), ix.to.slice(0, 7)])) sec.push(await get(`docs/data/us/etf/px/${m}.json`));
    const win = await range(all, m0, ix.to), idx = new Map(win.d.map((d, i) => [d, i]));
    const off = [], offBig = [], ret = [], retBig = [];
    for (const t of all) {
      const both = [], mine = win.p[t];
      if (!mine) continue;
      for (const f of sec) f.d.forEach((d, i) => {
        const a = f.p[t] && f.p[t][i], b = mine[idx.get(d)];
        if (d >= m0 && a && b) both.push([d, a, b]);
      });
      both.sort((x, y) => (x[0] < y[0] ? -1 : 1));
      for (const [, a, b] of both) { const v = (b / a - 1) * 100; off.push(v); if (big.has(t)) offBig.push(v); }
      const x = both[0], y = both[both.length - 1];
      if (x && span(x[0], y[0]) >= 14) { const v = (y[2] / x[2] - y[1] / x[1]) * 100; ret.push(v); if (big.has(t)) retBig.push(v); }
    }
    return { from: m0, to: ix.to, close: { all: summary(off), big: summary(offBig) }, returns: { all: summary(ret), big: summary(retBig) } };
  },
  // 最早有多少檔有價格
  async history({ all, ix }) {
    const out = {};
    for (const d of ["2016-01-04", "2018-01-02", "2020-01-02", "2020-08-03", "2021-01-04", "2023-01-03", "2025-01-02"]) {
      const r = await range(all, d, addDays(d, 3));
      out[d.slice(0, 7)] = { iex: Object.keys(r.p).length, listed: ix.etfs.filter((e) => e.f && e.f <= d).length };
    }
    return out;
  },
  // 分割：和我們自己整理的比
  async splits({ all, ix, get }) {
    const mine = await get("docs/data/us/etf/splits.json"), from = addDays(ix.to, -365);
    const theirs = (await splits(from, ix.to)).s, known = new Set(all);
    let same = 0, differ = 0, missing = 0;
    for (const t of all) for (const [d, k] of mine.s[t] || []) {
      if (d < from) continue;
      const x = (theirs[t] || []).find((y) => Math.abs(span(y[0], d)) <= 20);
      if (!x) missing++; else if (Math.abs(x[1] / k - 1) < 0.02) same++; else differ++;
    }
    return { same, differ, missing, theirs: Object.keys(theirs).filter((t) => known.has(t)).length };
  },
  // 發行公司公布的股價漲跌幅（scripts/us_etf_issuer_check.json），只回幾檔在範圍內
  async issuer({ get }) {
    const ref = await get("scripts/us_etf_issuer_check.json"), diffs = [];
    for (const x of ref) {
      const near = async (day) => { const v = (await range([x.t], addDays(day, -4), day)).p[x.t]; return v ? v.filter((c) => c != null).pop() : null; };
      const a = await near(x.start), b = await near(x.end);
      if (a && b) diffs.push((b / a - 1) * 100 - x.ret);
    }
    return { asked: ref.length, ...summary(diffs) };
  },
};
async function check(sha, part) {
  const site = `https://raw.githubusercontent.com/${REPO}/${sha}/`;
  const get = async (p) => { const r = await fetch(site + p); if (!r.ok) throw new Fail("no_reference", 502); return await r.json(); };
  const ix = await get("docs/data/us/etf/index.json");
  return await PARTS[part]({
    ix, get, end: lastDone(), all: ix.etfs.map((e) => e.t),
    big: new Set(ix.etfs.filter((e) => e.a >= 100).map((e) => e.t)), // 規模 1 億美元以上
  });
}

// ---------------------------------------------------------------- 入口
const memo = new Map();
async function cached(key, make) {
  const hit = memo.get(key);
  if (hit && hit.until > Date.now()) return await hit.value;
  if (memo.size > 40) memo.clear();
  const value = make();
  memo.set(key, { value, until: Date.now() + MEMO_MS });
  try { return await value; } catch (e) { memo.delete(key); throw e; }
}

async function handle(req) {
  const body = await req.json().catch(() => null);
  if (!body || typeof body !== "object") throw new Fail("bad_request", 400);
  if (body.mode === "check") {
    const sha = await requireActions(req);
    if (!Object.hasOwn(PARTS, body.part)) throw new Fail("bad_request", 400);
    return await cached(`check ${sha} ${body.part}`, () => check(sha, body.part));
  }
  await requireOwner(req);
  if (body.mode === "status") return await cached(`status ${lastDone()} ${body.since}`, () => status(body.since));
  const { start, end } = body;
  if (!isDay(start) || !isDay(end) || start > end) throw new Fail("bad_request", 400);
  if (body.mode === "splits") {
    if (span(start, end) > 400) throw new Fail("bad_request", 400);
    return await cached(`splits ${start} ${end}`, () => splits(start, end));
  }
  if (body.mode !== "range" || !Array.isArray(body.symbols)) throw new Fail("bad_request", 400);
  const symbols = [...new Set(body.symbols)].filter((t) => typeof t === "string" && /^[A-Z][A-Z0-9.\-]{0,9}$/.test(t)).sort();
  if (!symbols.length || symbols.length > 8000 || span(start, end) > (symbols.length <= 5 ? 800 : 45)) throw new Fail("bad_request", 400);
  const key = `range ${start} ${end} ${lastDone()} ${await digest(symbols.join())}`;
  return await cached(key, () => range(symbols, start, end));
}

Deno.serve(async (req) => {
  const origin = req.headers.get("Origin") || "";
  const headers = {
    "Access-Control-Allow-Origin": ORIGINS.includes(origin) ? origin : ORIGINS[0],
    "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Cache-Control": "no-store", "Content-Type": "application/json", Vary: "Origin",
  };
  if (req.method === "OPTIONS") return new Response("ok", { headers });
  if (req.method !== "POST") return new Response(JSON.stringify({ error: "bad_request" }), { status: 405, headers });
  try {
    return new Response(JSON.stringify(await handle(req)), { headers });
  } catch (e) {
    // 只回代碼；不把 Alpaca 的回應或任何價格寫進紀錄
    const code = e instanceof Fail ? e.code : "failed";
    console.error("us-etf-prices", code);
    return new Response(JSON.stringify({ error: code }), { status: e instanceof Fail ? e.status : 500, headers });
  }
});
