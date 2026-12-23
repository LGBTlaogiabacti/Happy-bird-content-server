// Server-side authentication for the admin API. The browser never sees any secret: it holds an HttpOnly session cookie and
// a CSRF token that is only valid for that session.
import { createHmac, randomBytes, scrypt, timingSafeEqual } from 'node:crypto';
import { error, clientIp } from './http.mjs';

const COOKIE = '__Host-hbcs';
const b64u = (buf) => Buffer.from(buf).toString('base64url');

export function config(env = process.env) {
  const secret = env.SESSION_SECRET || '';
  return {
    secret,
    hash: env.ADMIN_PASSWORD_HASH || '',
    ttl: Math.min(86400, Math.max(300, parseInt(env.SESSION_TTL_SECONDS || '28800', 10) || 28800)),
    origin: env.SITE_ORIGIN || '',
    // plain-http cookies are only ever allowed for local development, never in a production deploy
    insecureCookies: env.HBCS_INSECURE_COOKIES === '1' && env.CONTEXT !== 'production',
    ready: secret.length >= 32 && /^scrypt\$\d+\$\d+\$\d+\$/.test(env.ADMIN_PASSWORD_HASH || ''),
  };
}

const scryptAsync = (pw, salt, n, r, p, len) => new Promise((res, rej) =>
  scrypt(pw, salt, len, { N: n, r, p, maxmem: 256 * 1024 * 1024 }, (e, k) => (e ? rej(e) : res(k))));

export async function hashPassword(password, { n = 16384, r = 8, p = 1 } = {}) {
  const salt = randomBytes(16);
  const key = await scryptAsync(password, salt, n, r, p, 32);
  return `scrypt$${n}$${r}$${p}$${salt.toString('base64')}$${key.toString('base64')}`;
}

export async function verifyPassword(password, stored) {
  const m = /^scrypt\$(\d+)\$(\d+)\$(\d+)\$([^$]+)\$([^$]+)$/.exec(stored || '');
  if (!m || typeof password !== 'string' || password.length > 256) return false;
  const [n, r, p] = [+m[1], +m[2], +m[3]];
  if (n > 1 << 20 || r > 32 || p > 4) return false;
  const expected = Buffer.from(m[5], 'base64');
  const actual = await scryptAsync(password, Buffer.from(m[4], 'base64'), n, r, p, expected.length);
  return expected.length === actual.length && timingSafeEqual(expected, actual);
}

const sign = (secret, data) => b64u(createHmac('sha256', secret).update(data).digest());

export function createSession(secret, ttl, now = Date.now()) {
  const payload = b64u(JSON.stringify({ sid: b64u(randomBytes(18)), exp: Math.floor(now / 1000) + ttl }));
  return `${payload}.${sign(secret, 'session:' + payload)}`;
}

export function readSession(req, secret, now = Date.now()) {
  if (!secret) return null;
  const cookie = (req.headers.get('cookie') || '').split(/;\s*/).find((c) => c.startsWith(COOKIE + '='));
  if (!cookie) return null;
  const token = cookie.slice(COOKIE.length + 1);
  const [payload, mac] = token.split('.');
  if (!payload || !mac) return null;
  const good = Buffer.from(sign(secret, 'session:' + payload));
  const got = Buffer.from(mac);
  if (good.length !== got.length || !timingSafeEqual(good, got)) return null;
  try {
    const data = JSON.parse(Buffer.from(payload, 'base64url').toString('utf8'));
    return data.exp > now / 1000 ? data : null;
  } catch { return null; }
}

export const csrfFor = (secret, sid) => sign(secret, 'csrf:' + sid);

export function sessionCookie(token, cfg) {
  return `${COOKIE}=${token}; HttpOnly; ${cfg.insecureCookies ? '' : 'Secure; '}SameSite=Strict; Path=/; Max-Age=${cfg.ttl}`;
}
export function clearCookie(cfg) {
  return `${COOKIE}=; HttpOnly; ${cfg.insecureCookies ? '' : 'Secure; '}SameSite=Strict; Path=/; Max-Age=0`;
}

// -- rate limiting: per function instance only (documented limitation of serverless; see docs/SECURITY_MODEL.md) --------
const buckets = new Map();
export function rateLimit(key, max, windowMs, now = Date.now()) {
  const hits = (buckets.get(key) || []).filter((t) => now - t < windowMs);
  if (hits.length >= max) { buckets.set(key, hits); return false; }
  hits.push(now);
  buckets.set(key, hits);
  if (buckets.size > 5000) for (const k of buckets.keys()) { if (!(buckets.get(k) || []).some((t) => now - t < windowMs)) buckets.delete(k); }
  return true;
}
export const resetRateLimits = () => buckets.clear();

function sameOrigin(req, cfg) {
  const origin = req.headers.get('origin');
  if (!origin) return false;                           // browsers always send Origin on cross-site and same-site POSTs
  const expected = cfg.origin || new URL(req.url).origin;
  return origin === expected;
}

/** Every privileged endpoint starts with this. Returns {session, cfg} or a Response to send back. */
export function requireAdmin(req, env = process.env) {
  const cfg = config(env);
  if (!cfg.ready) return { response: error(503, 'the admin API is not configured (see docs/DEPLOYMENT.md)') };
  const session = readSession(req, cfg.secret);
  if (!session) return { response: error(401, 'not signed in') };
  if (!['GET', 'HEAD'].includes(req.method)) {
    if (!sameOrigin(req, cfg)) return { response: error(403, 'cross-origin request refused') };
    const token = req.headers.get('x-csrf-token') || '';
    const good = Buffer.from(csrfFor(cfg.secret, session.sid));
    const got = Buffer.from(token);
    if (good.length !== got.length || !timingSafeEqual(good, got)) return { response: error(403, 'missing or invalid CSRF token') };
  }
  if (!rateLimit('admin:' + clientIp(req), 120, 60_000)) return { response: error(429, 'too many requests') };
  return { session, cfg };
}

export { sameOrigin };
