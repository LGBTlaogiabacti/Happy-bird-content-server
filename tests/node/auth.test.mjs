import test from 'node:test';
import assert from 'node:assert/strict';
import { createSession, csrfFor, hashPassword, readSession, requireAdmin, verifyPassword, rateLimit, resetRateLimits, config } from '../../netlify/lib/auth.mjs';
import login from '../../netlify/functions/auth-login.mjs';
import logout from '../../netlify/functions/auth-logout.mjs';
import session from '../../netlify/functions/auth-session.mjs';
import health from '../../netlify/functions/health.mjs';
import { setup, req, login as doLogin, authed, SECRET, ORIGIN } from './helpers.mjs';

test('password hashing: correct, wrong, malformed and oversize inputs', async () => {
  const h = await hashPassword('s3cret-password', { n: 1024 });
  assert.match(h, /^scrypt\$1024\$8\$1\$/);
  assert.equal(await verifyPassword('s3cret-password', h), true);
  assert.equal(await verifyPassword('s3cret-passworD', h), false);
  assert.equal(await verifyPassword('x', 'not a hash'), false);
  assert.equal(await verifyPassword('x'.repeat(300), h), false);
  assert.equal(await verifyPassword('x', 'scrypt$99999999$8$1$AA==$AA=='), false);   // refuses absurd cost parameters
});

test('sessions: signed, tamper-proof and expiring', async () => {
  const token = createSession(SECRET, 60, 1_000_000);
  const mk = (t) => new Request(ORIGIN, { headers: { cookie: `__Host-hbcs=${t}` } });
  assert.ok(readSession(mk(token), SECRET, 1_000_000));
  assert.equal(readSession(mk(token), SECRET, 1_000_000 + 61_000), null);             // expired
  assert.equal(readSession(mk(token), 'y'.repeat(40), 1_000_000), null);              // other secret
  const [p, m] = token.split('.');
  const forged = Buffer.from(JSON.stringify({ sid: 'a', exp: 9999999999 })).toString('base64url');
  assert.equal(readSession(mk(`${forged}.${m}`), SECRET, 1_000_000), null);           // payload swapped
  assert.equal(readSession(mk(p), SECRET, 1_000_000), null);
  assert.equal(readSession(new Request(ORIGIN), SECRET), null);
});

test('login: sets a hardened cookie and returns a CSRF token tied to the session', async () => {
  await setup();
  const res = await login(req('/api/auth/login', { method: 'POST', body: { password: 'correct horse battery' } }));
  assert.equal(res.status, 200);
  const cookie = res.headers.get('set-cookie');
  for (const attr of ['__Host-hbcs=', 'HttpOnly', 'Secure', 'SameSite=Strict', 'Path=/', 'Max-Age=']) assert.ok(cookie.includes(attr), attr);
  assert.equal(res.headers.get('cache-control'), 'no-store');
  const body = await res.json();
  assert.ok(body.csrf && !JSON.stringify(body).includes(SECRET));
});

test('login: wrong password, wrong method, cross-origin and unconfigured', async () => {
  await setup();
  assert.equal((await login(req('/api/auth/login', { method: 'POST', body: { password: 'nope' } }))).status, 401);
  assert.equal((await login(req('/api/auth/login', { method: 'POST', body: {} }))).status, 401);
  assert.equal((await login(req('/api/auth/login'))).status, 405);
  assert.equal((await login(req('/api/auth/login', { method: 'POST', body: { password: 'correct horse battery' }, headers: { origin: 'https://evil.test' } }))).status, 403);
  assert.equal((await login(new Request(ORIGIN + '/api/auth/login', { method: 'POST', body: '{}' }))).status, 403);   // no Origin header
  assert.equal((await login(req('/api/auth/login', { method: 'POST', body: [] }))).status, 400);
  process.env.SESSION_SECRET = 'short';
  assert.equal((await login(req('/api/auth/login', { method: 'POST', body: { password: 'x' } }))).status, 503);
});

test('login: brute force is rate limited (429 after 5 failures per address)', async () => {
  await setup();
  const attempt = () => login(req('/api/auth/login', { method: 'POST', body: { password: 'bad' }, headers: { 'x-nf-client-connection-ip': '203.0.113.9' } }));
  const codes = [];
  for (let i = 0; i < 7; i++) codes.push((await attempt()).status);
  assert.deepEqual(codes, [401, 401, 401, 401, 401, 429, 429]);
  const other = await login(req('/api/auth/login', { method: 'POST', body: { password: 'bad' }, headers: { 'x-nf-client-connection-ip': '198.51.100.2' } }));
  assert.equal(other.status, 401);                                                        // another address is not blocked
});

test('rateLimit window slides', () => {
  resetRateLimits();
  assert.ok(rateLimit('k', 2, 1000, 0) && rateLimit('k', 2, 1000, 10));
  assert.equal(rateLimit('k', 2, 1000, 20), false);
  assert.ok(rateLimit('k', 2, 1000, 2000));
});

test('session endpoint and logout', async () => {
  await setup();
  assert.deepEqual(await (await session(req('/api/auth/session'))).json(), { ok: true, configured: true, authenticated: false, csrf: null });
  const s = await doLogin(login);
  const info = await (await session(req('/api/auth/session', { headers: { cookie: s.cookie } }))).json();
  assert.equal(info.authenticated, true);
  assert.equal(info.csrf, s.csrf);
  const out = await logout(req('/api/auth/logout', { method: 'POST' }));
  assert.match(out.headers.get('set-cookie'), /Max-Age=0/);
});

test('requireAdmin: 401 without session, CSRF + Origin enforced on state-changing methods', async () => {
  await setup();
  const s = await doLogin(login);
  assert.equal(requireAdmin(req('/x')).response.status, 401);
  assert.equal(requireAdmin(req('/x', { headers: { cookie: 'x' } })).response.status, 401);
  assert.ok(requireAdmin(authed(s, '/x')).session);                                       // GET needs no CSRF token
  assert.equal(requireAdmin(req('/x', { method: 'POST', headers: { cookie: s.cookie } })).response.status, 403);              // no token
  assert.equal(requireAdmin(req('/x', { method: 'POST', headers: { cookie: s.cookie, 'x-csrf-token': 'wrong' } })).response.status, 403);
  assert.equal(requireAdmin(authed(s, '/x', { method: 'POST', headers: { origin: 'https://evil.test' } })).response.status, 403);
  assert.equal(requireAdmin(authed(s, '/x', { method: 'DELETE', headers: { origin: '' } })).response.status, 403);
  assert.ok(requireAdmin(authed(s, '/x', { method: 'POST' })).session);
  // a CSRF token from another session is useless
  const s2 = await doLogin(login);
  assert.equal(requireAdmin(req('/x', { method: 'POST', headers: { cookie: s.cookie, 'x-csrf-token': s2.csrf } })).response.status, 403);
});

test('development-only insecure cookies are ignored in a production context', async () => {
  await setup({ HBCS_INSECURE_COOKIES: '1', CONTEXT: 'production' });
  assert.equal(config().insecureCookies, false);
  process.env.CONTEXT = 'dev';
  assert.equal(config().insecureCookies, true);
});

test('health endpoint exposes booleans only', async () => {
  await setup();
  const body = await (await health(req('/api/health'))).json();
  assert.deepEqual(body, { ok: true, admin_configured: true, github_configured: true });
});
