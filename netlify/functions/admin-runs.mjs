import { requireAdmin } from '../lib/auth.mjs';
import { error, json, methodNotAllowed } from '../lib/http.mjs';
import { ghConfig, gh, WORKFLOWS } from '../lib/github.mjs';

export const config = { path: '/api/admin/runs' };

const slimRun = (r) => ({ id: r.id, number: r.run_number, workflow: r.path ? r.path.split('/').pop() : r.name, event: r.event, status: r.status,
  conclusion: r.conclusion, created_at: r.created_at, updated_at: r.updated_at, head_sha: r.head_sha, url: r.html_url,
  actor: r.triggering_actor ? r.triggering_actor.login : null });

export default async (req, _ctx, deps = {}) => {
  if (req.method !== 'GET') return methodNotAllowed('GET');
  const auth = requireAdmin(req);
  if (auth.response) return auth.response;
  const cfg = ghConfig();
  if (!cfg.ready) return error(503, 'GitHub is not configured (GITHUB_REPO / GITHUB_TOKEN)');
  const url = new URL(req.url);
  const runId = url.searchParams.get('run_id');
  if (runId !== null) {
    if (!/^\d{1,15}$/.test(runId)) return error(400, 'bad run_id');
    const [runRes, jobsRes] = await Promise.all([gh(cfg, `/repos/${cfg.repo}/actions/runs/${runId}`, { fetchImpl: deps.fetchImpl }),
      gh(cfg, `/repos/${cfg.repo}/actions/runs/${runId}/jobs?per_page=20`, { fetchImpl: deps.fetchImpl })]);
    if (!runRes.ok || !jobsRes.ok) return error(502, `GitHub answered ${runRes.ok ? jobsRes.status : runRes.status}`);
    const run = await runRes.json();
    const jobs = (await jobsRes.json()).jobs || [];
    return json(200, { ok: true, run: slimRun(run), jobs: jobs.map((j) => ({ name: j.name, status: j.status, conclusion: j.conclusion,
      started_at: j.started_at, completed_at: j.completed_at,
      steps: (j.steps || []).map((s) => ({ name: s.name, status: s.status, conclusion: s.conclusion })) })) });
  }
  const out = [];
  for (const file of Object.values(WORKFLOWS)) {
    const res = await gh(cfg, `/repos/${cfg.repo}/actions/workflows/${file}/runs?per_page=8`, { fetchImpl: deps.fetchImpl });
    if (!res.ok) return error(502, `GitHub answered ${res.status} for ${file}`);
    out.push(...((await res.json()).workflow_runs || []).map(slimRun));
  }
  out.sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
  return json(200, { ok: true, runs: out.slice(0, 12) });
};
