import { requireAdmin } from '../lib/auth.mjs';
import { error, methodNotAllowed } from '../lib/http.mjs';
import { ghConfig, getFileText } from '../lib/github.mjs';

export const config = { path: '/api/admin/preview' };

export default async (req, _ctx, deps = {}) => {
  if (req.method !== 'GET') return methodNotAllowed('GET');
  const auth = requireAdmin(req);
  if (auth.response) return auth.response;
  const cfg = ghConfig();
  if (!cfg.ready) return error(503, 'GitHub is not configured (GITHUB_REPO / GITHUB_TOKEN)');
  const url = new URL(req.url);
  const id = url.searchParams.get('id') || '';
  const icon = url.searchParams.get('icon') === '1';
  if (!/^[a-z0-9_]{2,48}$/.test(id)) return error(400, 'bad id');
  try {
    const res = await getFileText(cfg, `previews/${id}${icon ? '.icon' : ''}.png`, cfg.reportsBranch, deps.fetchImpl);
    if (!res) return error(404, 'no preview');
    return new Response(await res.arrayBuffer(), { status: 200, headers: { 'content-type': 'image/png', 'cache-control': 'private, max-age=60',
      'x-content-type-options': 'nosniff' } });
  } catch (e) { return error(e.status || 502, e.message); }
};
