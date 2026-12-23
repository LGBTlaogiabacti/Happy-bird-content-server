import { clearCookie, config as authConfig, sameOrigin } from '../lib/auth.mjs';
import { error, json, methodNotAllowed } from '../lib/http.mjs';

export const config = { path: '/api/auth/logout' };

export default async (req) => {
  if (req.method !== 'POST') return methodNotAllowed('POST');
  const cfg = authConfig();
  if (!sameOrigin(req, cfg)) return error(403, 'cross-origin request refused');
  return json(200, { ok: true }, { 'set-cookie': clearCookie(cfg) });
};
