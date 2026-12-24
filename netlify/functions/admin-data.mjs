import { requireAdmin } from '../lib/auth.mjs';
import { error, json, methodNotAllowed } from '../lib/http.mjs';
import { ghConfig, gh, getFileText } from '../lib/github.mjs';

export const config = { path: '/api/admin/data' };

export default async (req, _ctx, deps = {}) => {
  if (req.method !== 'GET') return methodNotAllowed('GET');
  const auth = requireAdmin(req);
  if (auth.response) return auth.response;
  const cfg = ghConfig();
  if (!cfg.ready) return error(503, 'GitHub is not configured (GITHUB_REPO / GITHUB_TOKEN)');
  const f = deps.fetchImpl;
  try {
    const read = async (name) => { const r = await getFileText(cfg, name, cfg.reportsBranch, f); return r ? JSON.parse(await r.text()) : null; };
    const [catalog, history, validation, meta] = await Promise.all([read('catalog_full.json'), read('history.json'), read('validation.json'), read('meta.json')]);
    // the manifest currently published on main (for the dashboard's manifest preview / verification context)
    const manifestRes = await getFileText(cfg, 'public/content/manifest.json', cfg.branch, f);
    let liveManifest = null;
    if (manifestRes) { try { liveManifest = JSON.parse(await manifestRes.text()); } catch { liveManifest = null; } }
    // the newest commit that touched content/: the reports are stale when they were generated from an older one
    const c = await gh(cfg, `/repos/${cfg.repo}/commits?sha=${encodeURIComponent(cfg.branch)}&path=content&per_page=1`, { fetchImpl: f });
    const contentHead = c.ok ? ((await c.json())[0] || {}).sha || null : null;
    return json(200, { ok: true, catalog, history, validation, meta, live_manifest: liveManifest, content_head: contentHead,
      stale: !meta || !contentHead || meta.content_commit !== contentHead, reports_available: !!catalog });
  } catch (e) {
    return error(e.status || 502, e.message || 'GitHub request failed');
  }
};
