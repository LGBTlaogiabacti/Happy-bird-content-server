import { config as authConfig, createSession, csrfFor, rateLimit, sameOrigin, sessionCookie, verifyPassword } from '../lib/auth.mjs';
import { clientIp, error, json, methodNotAllowed, readJson } from '../lib/http.mjs';

export const config = { path: '/api/auth/login' };

export default async (req) => {
  if (req.method !== 'POST') return methodNotAllowed('POST');
  const cfg = authConfig();
  if (!cfg.ready) return error(503, 'the admin API is not configured (see docs/DEPLOYMENT.md)');
  if (!sameOrigin(req, cfg)) return error(403, 'cross-origin request refused');
  const ip = clientIp(req);
  if (!rateLimit('login-ip:' + ip, 5, 15 * 60_000) || !rateLimit('login-all', 40, 15 * 60_000)) {
    return error(429, 'too many sign-in attempts; try again later', { 'retry-after': '900' });
  }
  let body;
  try { body = await readJson(req); } catch (e) { return error(e.status || 400, e.message); }
  if (!(await verifyPassword(body.password, cfg.hash))) return error(401, 'wrong password');
  const token = createSession(cfg.secret, cfg.ttl);
  const sid = JSON.parse(Buffer.from(token.split('.')[0], 'base64url').toString()).sid;
  return json(200, { ok: true, csrf: csrfFor(cfg.secret, sid), expires_in: cfg.ttl }, { 'set-cookie': sessionCookie(token, cfg) });
};
