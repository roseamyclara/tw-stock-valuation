// Exercise docs/assets/auth.js (forgot password, password recovery, sign-in, sign-up) without a browser or network.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const authSource = fs.readFileSync(path.join(__dirname, '../docs/assets/auth.js'), 'utf8');
const adminHtml = fs.readFileSync(path.join(__dirname, '../docs/admin.html'), 'utf8');

class MockElement {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.attrs = {};
    this.children = [];
    this.listeners = {};
    this.className = '';
    this.id = '';
    this.hidden = false;
    this.required = false;
    this.disabled = false;
    this.autocomplete = '';
    this.value = '';
    this.open = false;
    this._text = '';
    this._innerHTML = '';
  }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v ?? ''); }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(html) {
    this._innerHTML = String(html);
    this.children = parseHtml(this._innerHTML);
  }
  appendChild(child) { this.children.push(child); return child; }
  insertBefore(child) { this.children.unshift(child); return child; }
  addEventListener(type, fn) {
    (this.listeners[type] ||= []).push(fn);
  }
  async trigger(type, event = {}) {
    const ev = { preventDefault() {}, stopPropagation() {}, ...event };
    for (const fn of this.listeners[type] || []) await fn(ev);
  }
  showModal() {
    if (this.open) throw new Error('InvalidStateError: dialog already open');
    this.open = true;
  }
  close() { this.open = false; }
  findAll(pred, out = []) {
    for (const c of this.children) {
      if (pred(c)) out.push(c);
      c.findAll(pred, out);
    }
    return out;
  }
  querySelector(sel) {
    const match = (el) => {
      if (sel.startsWith('#')) return el.id === sel.slice(1);
      if (sel.startsWith('.')) return el.className.split(/\s+/).includes(sel.slice(1));
      if (sel.startsWith('[') && sel.endsWith(']')) return Object.prototype.hasOwnProperty.call(el.attrs, sel.slice(1, -1));
      return el.tagName === sel.toUpperCase();
    };
    return this.findAll(match)[0] || null;
  }
}

const VOID_TAGS = new Set(['input', 'br', 'hr', 'img', 'meta', 'link']);

function parseHtml(html) {
  const root = new MockElement('root');
  const stack = [root];
  const re = /<!--[\s\S]*?-->|<\/([a-zA-Z0-9-]+)\s*>|<([a-zA-Z0-9-]+)([^>]*)>|([^<]+)/g;
  let m;
  while ((m = re.exec(html))) {
    if (m[1]) {
      const closing = m[1].toUpperCase();
      while (stack.length > 1 && stack[stack.length - 1].tagName !== closing) stack.pop();
      if (stack.length > 1) stack.pop();
    } else if (m[2]) {
      const tag = m[2].toLowerCase();
      const rawAttrs = m[3] || '';
      const el = new MockElement(tag);
      const attrRe = /([a-zA-Z0-9_-]+)(?:="([^"]*)"|='([^']*)')?/g;
      let a;
      while ((a = attrRe.exec(rawAttrs))) {
        const k = a[1];
        const v = a[2] ?? a[3] ?? '';
        el.attrs[k] = v;
        if (k === 'id') el.id = v;
        else if (k === 'class') el.className = v;
        else if (k === 'hidden') el.hidden = true;
        else if (k === 'required') el.required = true;
        else if (k === 'autocomplete') el.autocomplete = v;
      }
      stack[stack.length - 1].appendChild(el);
      if (!VOID_TAGS.has(tag) && !rawAttrs.trim().endsWith('/')) stack.push(el);
    } else if (m[4]) {
      stack[stack.length - 1]._text += m[4];
    }
  }
  return root.children;
}

const flush = () => new Promise((r) => setImmediate(r));

function setupAuth(opts = {}) {
  const calls = {
    resetPasswordForEmail: [],
    updateUser: [],
    signInWithPassword: [],
    signUp: [],
    signOut: [],
    recordLogin: [],
    replaceState: [],
  };
  let authListener = null;
  let currentSession = opts.initialSession ?? null;

  const clone = (v) => JSON.parse(JSON.stringify(v));
  const sb = {
    auth: {
      async getSession() { return { data: { session: currentSession } }; },
      onAuthStateChange(fn) { authListener = fn; return { data: { subscription: { unsubscribe() {} } } }; },
      async resetPasswordForEmail(email, options) {
        calls.resetPasswordForEmail.push(clone({ email, options }));
        return opts.resetResult || { data: {}, error: null };
      },
      async updateUser(attrs) {
        calls.updateUser.push(clone(attrs));
        if (opts.updateResult) return opts.updateResult;
        return { data: { user: currentSession?.user || { email: 'admin@example.com' }, session: currentSession }, error: null };
      },
      async signInWithPassword(creds) {
        calls.signInWithPassword.push(clone(creds));
        if (opts.signInResult) return opts.signInResult;
        currentSession = { user: { email: creds.email } };
        return { data: { session: currentSession }, error: null };
      },
      async signUp(creds) {
        calls.signUp.push(clone(creds));
        return opts.signUpResult || { data: { session: null }, error: null };
      },
      async signOut() {
        calls.signOut.push(true);
        currentSession = null;
        return { error: null };
      },
    },
    functions: {
      async invoke(name, init) {
        calls.recordLogin.push(clone({ name, init }));
        return { data: {}, error: null };
      },
    },
    rpc: async (name) => ({ data: name === 'is_login_admin' ? Boolean(opts.isAdmin) : null, error: null }),
  };

  const docRoot = new MockElement('document');
  const head = new MockElement('head');
  const body = new MockElement('body');
  const topbar = new MockElement('div');
  topbar.className = 'topbar-in';
  const themeToggle = new MockElement('button');
  themeToggle.id = 'themeToggle';
  topbar.appendChild(themeToggle);
  body.appendChild(topbar);
  docRoot.appendChild(head);
  docRoot.appendChild(body);

  const document = {
    head,
    body,
    createElement: (tag) => new MockElement(tag),
    querySelector: (sel) => docRoot.querySelector(sel),
    getElementById: (id) => docRoot.querySelector(`#${id}`),
    addEventListener: (type, fn) => docRoot.addEventListener(type, fn),
  };

  const location = {
    origin: opts.origin ?? 'https://roseamyclara.github.io',
    pathname: opts.pathname ?? '/tw-stock-valuation/admin.html',
    search: opts.search ?? '',
    hash: opts.hash ?? '',
  };

  const history = {
    replaceState(_state, _title, url) {
      calls.replaceState.push(url);
      const u = new URL(url, location.origin);
      location.pathname = u.pathname;
      location.search = u.search;
      location.hash = u.hash;
    },
  };

  const windowObj = {
    SUPABASE_CONFIG: { url: 'https://example.supabase.co', anonKey: 'test-anon-key' },
    supabase: { createClient: () => sb },
    location,
    history,
  };

  const ctx = vm.createContext({
    window: windowObj,
    document,
    location,
    history,
    URLSearchParams,
    console,
  });

  vm.runInContext(authSource, ctx);

  return {
    calls,
    document,
    location,
    get dialog() { return body.querySelector('dialog'); },
    get form() { return body.querySelector('form'); },
    $: (id) => document.getElementById(id),
    emitAuth: async (event, session) => {
      currentSession = session;
      if (authListener) authListener(event, session);
      await flush();
    },
    setSession: (session) => { currentSession = session; },
  };
}

test('忘記密碼 calls resetPasswordForEmail with admin page redirectTo and generic Chinese copy', async () => {
  const env = setupAuth();
  await flush();

  // Open login dialog via topbar button
  const loginBtn = env.document.querySelector('.auth-btn');
  assert.equal(loginBtn.textContent, '登入');
  await loginBtn.trigger('click');
  assert.equal(env.dialog.open, true);
  assert.equal(env.$('authForgot').hidden, false);

  // Switch to forgot password mode
  await env.$('authForgot').trigger('click');
  assert.equal(env.$('authTitle').textContent, '忘記密碼');
  assert.equal(env.$('authEmailWrap').hidden, false);
  assert.equal(env.$('authPasswordWrap').hidden, true);
  assert.equal(env.$('authPassword').required, false);
  assert.equal(env.$('authConfirmWrap').hidden, true);
  assert.equal(env.$('authForgot').hidden, true);

  // Submit email
  env.$('authEmail').value = '  koala@example.com  ';
  await env.form.trigger('submit');

  assert.equal(env.calls.resetPasswordForEmail.length, 1);
  assert.deepEqual(env.calls.resetPasswordForEmail[0], {
    email: 'koala@example.com',
    options: { redirectTo: 'https://roseamyclara.github.io/tw-stock-valuation/admin.html' },
  });
  assert.ok(!env.calls.resetPasswordForEmail[0].options.redirectTo.includes('/parking/'));
  assert.equal(env.$('authMsg').className, 'msg ok');
  assert.match(env.$('authMsg').textContent, /若此 Email 已註冊/);
});

test('忘記密碼 shows clear Chinese error when Supabase returns an error', async () => {
  const env = setupAuth({
    resetResult: { data: null, error: { message: 'For security purposes, you can only request this after 60 seconds.' } },
  });
  await flush();

  await env.document.querySelector('.auth-btn').trigger('click');
  await env.$('authForgot').trigger('click');
  env.$('authEmail').value = 'koala@example.com';
  await env.form.trigger('submit');

  assert.equal(env.$('authMsg').className, 'msg');
  assert.match(env.$('authMsg').textContent, /請求過於頻繁/);
});

test('PASSWORD_RECOVERY event opens 設定新密碼 UI, validates match, and calls updateUser', async () => {
  const env = setupAuth({ isAdmin: true });
  await flush();

  const recoverySession = { user: { email: 'koala@example.com' } };
  await env.emitAuth('PASSWORD_RECOVERY', recoverySession);

  assert.equal(env.dialog.open, true);
  assert.equal(env.$('authTitle').textContent, '設定新密碼');
  assert.equal(env.$('authEmailWrap').hidden, true);
  assert.equal(env.$('authPasswordWrap').hidden, false);
  assert.equal(env.$('authConfirmWrap').hidden, false);
  assert.equal(env.$('authPassword').autocomplete, 'new-password');
  assert.equal(env.$('authPasswordConfirm').autocomplete, 'new-password');
  assert.equal(env.$('authPassword').attrs.minlength, '6');
  assert.equal(env.$('authPasswordConfirm').attrs.minlength, '6');

  // A subsequent SIGNED_IN during recovery must not close or dismiss the recovery dialog
  await env.emitAuth('SIGNED_IN', recoverySession);
  assert.equal(env.dialog.open, true);
  assert.equal(env.$('authTitle').textContent, '設定新密碼');

  // Mismatched passwords should not call updateUser
  env.$('authPassword').value = 'newpass123';
  env.$('authPasswordConfirm').value = 'different123';
  await env.form.trigger('submit');
  assert.equal(env.calls.updateUser.length, 0);
  assert.match(env.$('authMsg').textContent, /不一致/);

  // Too-short password should not call updateUser
  env.$('authPassword').value = '12345';
  env.$('authPasswordConfirm').value = '12345';
  await env.form.trigger('submit');
  assert.equal(env.calls.updateUser.length, 0);
  assert.match(env.$('authMsg').textContent, /至少需要 6 個字元/);

  // Matching passwords call updateUser({ password })
  env.$('authPassword').value = 'newpass123';
  env.$('authPasswordConfirm').value = 'newpass123';
  await env.form.trigger('submit');
  await flush();

  assert.deepEqual(env.calls.updateUser, [{ password: 'newpass123' }]);
  assert.equal(env.$('authMsg').className, 'msg ok');
  assert.match(env.$('authMsg').textContent, /密碼已更新完成/);
  assert.equal(env.$('authSubmit').textContent, '完成');
  assert.equal(env.document.querySelector('[data-recovery]'), null);
  assert.match(env.document.querySelector('.auth-btn').textContent, /koala/);

  // Clicking 完成 closes the dialog
  await env.form.trigger('submit');
  assert.equal(env.dialog.open, false);
});

test('recovery session on initial load via URL hash type=recovery opens 設定新密碼 UI', async () => {
  const recoverySession = { user: { email: 'koala@example.com' } };
  const env = setupAuth({
    hash: '#access_token=abc&expires_in=3600&type=recovery',
    initialSession: recoverySession,
    isAdmin: true,
  });
  await flush();

  assert.equal(env.dialog.open, true);
  assert.equal(env.$('authTitle').textContent, '設定新密碼');
  assert.equal(env.$('authConfirmWrap').hidden, false);
  assert.ok(env.document.querySelector('[data-recovery]'));

  env.$('authPassword').value = 'strongpass99';
  env.$('authPasswordConfirm').value = 'strongpass99';
  await env.form.trigger('submit');
  await flush();

  assert.deepEqual(env.calls.updateUser, [{ password: 'strongpass99' }]);
  assert.equal(env.location.hash, '');
});

test('existing 登入 and 註冊 flows continue to call signInWithPassword and signUp', async () => {
  const env = setupAuth({ isAdmin: true });
  await flush();

  // Sign in
  await env.document.querySelector('.auth-btn').trigger('click');
  env.$('authEmail').value = 'admin@example.com';
  env.$('authPassword').value = 'secret123';
  await env.form.trigger('submit');

  assert.deepEqual(env.calls.signInWithPassword, [{ email: 'admin@example.com', password: 'secret123' }]);
  assert.equal(env.calls.recordLogin.length, 1);
  assert.equal(env.dialog.open, false);

  // SIGNED_IN and SIGNED_OUT keep normal topbar rendering
  await env.emitAuth('SIGNED_IN', { user: { email: 'admin@example.com' } });
  assert.match(env.document.querySelector('.auth-btn').textContent, /admin/);
  await env.emitAuth('SIGNED_OUT', null);
  assert.equal(env.document.querySelector('.auth-btn').textContent, '登入');

  // Switch to sign up
  await env.document.querySelector('.auth-btn').trigger('click');
  await env.$('authSwitch').trigger('click');
  assert.equal(env.$('authTitle').textContent, '註冊');
  assert.equal(env.$('authForgot').hidden, true);
  env.$('authEmail').value = 'newuser@example.com';
  env.$('authPassword').value = 'newsecret1';
  await env.form.trigger('submit');

  assert.deepEqual(env.calls.signUp, [{
    email: 'newuser@example.com',
    password: 'newsecret1',
    options: { emailRedirectTo: 'https://roseamyclara.github.io/tw-stock-valuation/admin.html' },
  }]);
  assert.equal(env.$('authMsg').className, 'msg ok');
  assert.match(env.$('authMsg').textContent, /已寄出驗證信/);
});

test('updateUser error during recovery shows Chinese message and keeps recovery mode open', async () => {
  const env = setupAuth({
    updateResult: { data: null, error: { message: 'New password should be different from the old password.' } },
  });
  await flush();

  await env.emitAuth('PASSWORD_RECOVERY', { user: { email: 'koala@example.com' } });
  env.$('authPassword').value = 'samepass123';
  env.$('authPasswordConfirm').value = 'samepass123';
  await env.form.trigger('submit');

  assert.equal(env.calls.updateUser.length, 1);
  assert.equal(env.dialog.open, true);
  assert.equal(env.$('authTitle').textContent, '設定新密碼');
  assert.equal(env.$('authMsg').className, 'msg');
  assert.match(env.$('authMsg').textContent, /不可與目前密碼相同/);
});

test('docs/admin.html bumps cache-bust query string on assets/auth.js', () => {
  assert.match(adminHtml, /src="assets\/auth\.js\?v=20261227-google"/);
  assert.doesNotMatch(adminHtml, /src="assets\/auth\.js\?v=20261129-auth"/);
});
