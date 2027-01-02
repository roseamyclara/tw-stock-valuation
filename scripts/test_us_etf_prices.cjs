/* 測 supabase/functions/us-etf-prices：身分、範圍、錯誤，以及不會漏出價格。用假的 Alpaca 和 Supabase。 */
const assert = require("node:assert"), test = require("node:test"), fs = require("node:fs"), path = require("node:path");
const src = fs.readFileSync(path.join(__dirname, "../supabase/functions/us-etf-prices/index.ts"), "utf8");
const DAY = 86400000, iso = (t) => new Date(t).toISOString().slice(0, 10);
const b64 = (x) => Buffer.from(x).toString("base64url");

function load({ env = {}, now = "2026-12-31T22:30:00Z", reply, users = {}, admins = [], jwk, files = {} } = {}) {
  const calls = [], logs = [];
  let handler;
  const Deno = { env: { get: (k) => ({ SUPABASE_URL: "https://sb.test", SUPABASE_ANON_KEY: "anon", ALPACA_KEY_ID: "K", ALPACA_SECRET_KEY: "S", ...env })[k] }, serve: (h) => { handler = h; } };
  const res = (body, status = 200) => new Response(typeof body === "string" ? body : JSON.stringify(body), { status });
  const fetch = async (u, o = {}) => {
    const url = new URL(u);
    calls.push({ url, headers: o.headers || {} });
    if (url.pathname === "/auth/v1/user") { const x = users[o.headers.Authorization.slice(7)]; return x ? res(x) : res({}, 401); }
    if (url.pathname.endsWith("/is_login_admin")) return res(admins.includes(o.headers.Authorization.slice(7)));
    if (url.host === "token.actions.githubusercontent.com") return res({ keys: [jwk] });
    if (url.host === "raw.githubusercontent.com") { const f = files[url.pathname.split("/").slice(4).join("/")]; return f ? res(f) : res("", 404); }
    assert.equal(url.host, "data.alpaca.markets");
    assert.equal(o.headers["APCA-API-KEY-ID"], "K");
    return reply(url, res);
  };
  class FakeDate extends Date { constructor(...a) { super(...(a.length ? a : [Date.parse(now)])); } static now() { return Date.parse(now); } }
  const log = { log: (...a) => logs.push(a.join(" ")), error: (...a) => logs.push(a.join(" ")) };
  new Function("Deno", "fetch", "Date", "console", src)(Deno, fetch, FakeDate, log);
  const ask = async (body, token, extra = {}) => {
    const r = await handler(new Request("https://f.test/", { method: "POST", body: JSON.stringify(body), headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), Origin: "https://evil.test", ...extra } }));
    return { status: r.status, body: await r.json(), headers: r.headers };
  };
  return { ask, calls, logs };
}
/** 假的日線：每檔每個平日一筆，價格 = 100 + 代號序。 */
const daily = (url, res) => {
  const q = url.searchParams, bars = {};
  if (url.pathname !== "/v2/stocks/bars") return res({ corporate_actions: { forward_splits: [{ symbol: "AAA", old_rate: 1, new_rate: 3, ex_date: "2026-12-18" }], reverse_splits: [{ symbol: "BBB", old_rate: 10, new_rate: 1, ex_date: "2026-12-21" }] }, next_page_token: null });
  q.get("symbols").split(",").forEach((t, i) => {
    for (let d = Date.parse(q.get("start")); d <= Date.parse(q.get("end")); d += DAY) if (![0, 6].includes(new Date(d).getUTCDay())) (bars[t] ||= []).push({ t: `${iso(d)}T05:00:00Z`, c: 100 + i });
  });
  return res({ bars, next_page_token: null });
};
const owner = { users: { tok: { id: "1", email: "me@x.test", app_metadata: { providers: ["email"] } } }, admins: ["tok"], reply: daily };
const range = { mode: "range", symbols: ["AAA", "BBB"], start: "2026-12-28", end: "2026-12-31" };

test("沒登入、別人登入都拿不到，也不會去問 Alpaca", async () => {
  const f = load({ ...owner, users: { ...owner.users, other: { id: "2", email: "a@x.test", app_metadata: { providers: ["google"] } } } });
  assert.equal((await f.ask(range)).status, 401);
  assert.equal((await f.ask(range, "bad")).status, 401);
  const r = await f.ask(range, "other");
  assert.deepEqual([r.status, r.body], [403, { error: "not_owner" }]);
  assert.equal((await f.ask({ mode: "check", part: "coverage" }, "tok")).status, 401, "核對只給 GitHub Actions");
  assert.ok(!f.calls.some((c) => c.url.host === "data.alpaca.markets"));
});
test("ETF_OWNER_EMAIL 只認用 Google 登入、信箱確認過的那個帳號", async () => {
  const u = (o) => ({ id: "3", email: "Me@x.test", email_confirmed_at: "x", app_metadata: { providers: ["google"] }, ...o });
  const f = load({ reply: daily, env: { ETF_OWNER_EMAIL: "me@x.test " }, users: { a: u(), b: u({ app_metadata: { providers: ["email"] } }), c: u({ email_confirmed_at: null }), d: u({ email: "x@x.test" }) } });
  assert.equal((await f.ask(range, "a")).status, 200);
  for (const t of ["b", "c", "d"]) assert.equal((await f.ask(range, t)).status, 403, t);
});
test("回傳收盤價，只用 IEX，來源網站以外的網頁讀不到，也不留快取", async () => {
  const f = load(owner), r = await f.ask(range, "tok");
  assert.deepEqual(r.body, { d: ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31"], p: { AAA: [100, 100, 100, 100], BBB: [101, 101, 101, 101] } });
  assert.equal(r.headers.get("Access-Control-Allow-Origin"), "https://roseamyclara.github.io");
  assert.equal(r.headers.get("Cache-Control"), "no-store");
  const q = f.calls.find((c) => c.url.host === "data.alpaca.markets").url.searchParams;
  assert.deepEqual([q.get("feed"), q.get("adjustment")], ["iex", "raw"]);
});
test("今天還沒收盤就不算今天", async () => {
  const f = load({ ...owner, now: "2026-12-31T20:30:00Z" }); // 紐約 15:30
  assert.equal((await f.ask(range, "tok")).body.d.at(-1), "2026-12-30");
  assert.equal((await f.ask({ mode: "status", since: "2026-12-11" }, "tok")).body.latest, "2026-12-30");
});
test("分頁接起來、不認得的代號拿掉再試、分批", async () => {
  let n = 0;
  const reply = (url, res) => {
    const q = url.searchParams, list = q.get("symbols").split(",");
    assert.ok(list.length <= 800);
    if (list.includes("ZZZZ")) return res({ message: "invalid symbol: ZZZZ" }, 400);
    n++;
    if (q.get("page_token")) return res({ bars: { AAA: [{ t: "2026-12-29T05:00:00Z", c: 2 }] }, next_page_token: null });
    return res({ bars: { [list[0]]: [{ t: "2026-12-28T05:00:00Z", c: 1 }] }, next_page_token: list.includes("AAA") ? "x" : null });
  };
  const f = load({ ...owner, reply });
  assert.deepEqual((await f.ask({ ...range, symbols: ["AAA", "ZZZZ"] }, "tok")).body.p, { AAA: [1, 2] });
  const many = Array.from({ length: 1700 }, (_, i) => "T" + String.fromCharCode(65 + i % 26, 65 + (i / 26 | 0) % 26, 65 + (i / 676 | 0)));
  n = 0;
  await f.ask({ ...range, symbols: many }, "tok");
  assert.equal(n, 3);
});
test("分割換算成舊價要乘多少", async () => {
  const r = await load(owner).ask({ mode: "splits", start: "2026-12-11", end: "2026-12-31" }, "tok");
  assert.deepEqual(r.body.s, { AAA: [["2026-12-18", 1 / 3]], BBB: [["2026-12-21", 10]] });
});
test("缺金鑰、金鑰不對、超過次數各有代碼；錯誤和紀錄裡沒有金鑰或 Alpaca 的內容", async () => {
  assert.deepEqual((await load({ ...owner, env: { ALPACA_KEY_ID: "" } }).ask(range, "tok")).body, { error: "no_keys" });
  for (const [st, code] of [[401, "bad_keys"], [403, "not_allowed"], [429, "too_many"], [500, "upstream"]]) {
    const f = load({ ...owner, reply: (u, res) => res("price 123.45", st) }), r = await f.ask(range, "tok");
    assert.deepEqual(r.body, { error: code });
    assert.ok(!f.logs.join().includes("123") && !f.logs.join().includes("tok"));
  }
});
test("不合理的要求直接拒絕", async () => {
  const f = load(owner);
  for (const b of [{ ...range, symbols: [..."ABCDEF"], start: "2026-01-01" }, { ...range, symbols: [] }, { ...range, symbols: ["../x"] }, { ...range, end: "x" }, { mode: "nope", start: "2026-12-01", end: "2026-12-02" }])
    assert.equal((await f.ask(b, "tok")).status, 400, JSON.stringify(b));
});
test("GitHub Actions 的核對：驗簽章和專案，只回彙總數字", async () => {
  const { publicKey, privateKey } = await crypto.subtle.generateKey({ name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
  const jwk = { ...(await crypto.subtle.exportKey("jwk", publicKey)), kid: "k1" }, now = Date.parse("2026-12-31T22:30:00Z") / 1000;
  const sign = async (o = {}, head = {}) => {
    const body = `${b64(JSON.stringify({ alg: "RS256", kid: "k1", ...head }))}.${b64(JSON.stringify({ iss: "https://token.actions.githubusercontent.com", aud: "us-etf-prices", repository: "roseamyclara/tw-stock-valuation", nbf: now - 10, exp: now + 300, sha: "a".repeat(40), ...o }))}`;
    return `${body}.${Buffer.from(await crypto.subtle.sign("RSASSA-PKCS1-v1_5", privateKey, Buffer.from(body))).toString("base64url")}`;
  };
  const days = ["2026-12-01", "2026-12-02", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-16", "2026-12-17", "2026-12-18"];
  const etfs = ["AAA", "BBB", "CCC"].map((t, i) => ({ t, a: i ? 50 : 500, f: "2015-01-01" }));
  const files = {
    "docs/data/us/etf/index.json": { to: "2026-12-18", etfs },
    "docs/data/us/etf/px/2026-11.json": { d: ["2026-11-30"], p: {} },
    "docs/data/us/etf/px/2026-12.json": { d: days, p: { AAA: days.map(() => 100), BBB: days.map(() => 100), CCC: days.map(() => null) } },
    "docs/data/us/etf/splits.json": { s: { AAA: [["2026-12-17", 1 / 3]], CCC: [["2026-12-01", 2]] }, g: {} },
    "scripts/us_etf_issuer_check.json": [{ t: "AAA", start: "2026-12-01", end: "2026-12-30", ret: 0.2 }],
  };
  const f = load({ ...owner, jwk, files }), go = async (part, token) => await f.ask({ mode: "check", part }, "anon", { "x-actions-token": token });
  const ok = await sign();
  const cov = await go("coverage", ok);
  assert.equal(cov.status, 200, JSON.stringify(cov.body));
  assert.deepEqual([cov.body.day, cov.body.latest], [{ all: 3, big: 1 }, "2026-12-31"]);
  const close = (await go("close", ok)).body;
  assert.equal(close.close.all.n, 16); // 兩檔、八天
  assert.equal(close.close.all.median, 1);
  assert.equal(close.close.big.median, 0);
  assert.deepEqual((await go("splits", ok)).body, { same: 1, differ: 0, missing: 1, theirs: 2 });
  assert.deepEqual([(await go("issuer", ok)).body.within05, (await go("issuer", ok)).body.asked], [1, 1]);
  assert.equal((await go("history", ok)).body["2016-01"].iex, 3);
  for (const bad of [await sign({ repository: "someone/else" }), await sign({ aud: "x" }), await sign({ exp: now - 1 }), await sign({}, { alg: "none" }), ok.slice(0, -6) + "AAAAAA"])
    assert.equal((await go("coverage", bad)).status, 403);
  assert.equal((await go("constructor", ok)).status, 400);
});
