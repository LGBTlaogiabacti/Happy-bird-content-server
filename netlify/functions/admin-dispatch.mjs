import { requireAdmin } from '../lib/auth.mjs';
import { error, json, methodNotAllowed, readJson } from '../lib/http.mjs';
import { ghConfig, gh, WORKFLOWS } from '../lib/github.mjs';

export const config = { path: '/api/admin/dispatch' };

const VERSION_RE = /^\d{1,4}(\.\d{1,4}){1,3}$/;
const RELEASE_RE = /^r\d{4}$/;

/** Validates the request and returns the workflow dispatch parameters, or {error}. Pure: unit-tested. */
export function plan(body) {
  const action = body.action;
  if (action === 'validate') return { workflow: WORKFLOWS.validate, inputs: {} };
  if (action === 'publish' || action === 'rollback') {
    if (body.confirm !== true) return { error: 'confirm must be true' };
    const inputs = { action };
    if (body.content_version !== undefined && body.content_version !== '') {
      if (typeof body.content_version !== 'string' || !VERSION_RE.test(body.content_version)) return { error: 'content_version must look like 2.5.3' };
      inputs.content_version = body.content_version;
    }
    if (action === 'rollback') {
      if (typeof body.release_id !== 'string' || !RELEASE_RE.test(body.release_id)) return { error: 'release_id must look like r0003' };
      inputs.release_id = body.release_id;
    }
    return { workflow: WORKFLOWS.publish, inputs };
  }
  return { error: 'unknown action' };
}

export default async (req, _ctx, deps = {}) => {
  if (req.method !== 'POST') return methodNotAllowed('POST');
  const auth = requireAdmin(req);
  if (auth.response) return auth.response;
  const cfg = ghConfig();
  if (!cfg.ready) return error(503, 'GitHub is not configured (GITHUB_REPO / GITHUB_TOKEN)');
  let body;
  try { body = await readJson(req); } catch (e) { return error(e.status || 400, e.message); }
  const p = plan(body);
  if (p.error) return error(400, p.error);
  const requestedAt = new Date().toISOString();
  const res = await gh(cfg, `/repos/${cfg.repo}/actions/workflows/${p.workflow}/dispatches`,
    { method: 'POST', body: { ref: cfg.branch, inputs: p.inputs }, fetchImpl: deps.fetchImpl });
  if (res.status !== 204) {
    const detail = res.status === 404 ? 'workflow or repository not found (check the token permissions and workflow file)' : `GitHub answered ${res.status}`;
    return error(502, detail);
  }
  // 204 only means "queued". The dashboard must follow the real run through /api/admin/runs before showing any result.
  return json(202, { ok: true, accepted: true, requested_at: requestedAt, workflow: p.workflow, note: 'workflow requested; this is not a result' });
};
