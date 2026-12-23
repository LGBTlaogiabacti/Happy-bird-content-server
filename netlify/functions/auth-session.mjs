import { config as authConfig, csrfFor, readSession } from '../lib/auth.mjs';
import { json, methodNotAllowed } from '../lib/http.mjs';

export const config = { path: '/api/auth/session' };

export default async (req) => {
  if (req.method !== 'GET') return methodNotAllowed('GET');
  const cfg = authConfig();
  const s = cfg.ready ? readSession(req, cfg.secret) : null;
  return json(200, { ok: true, configured: cfg.ready, authenticated: !!s, csrf: s ? csrfFor(cfg.secret, s.sid) : null });
};
