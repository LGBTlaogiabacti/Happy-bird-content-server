// Minimal GitHub REST client. The token is read from the environment on the server and is never returned to a caller.
const API = 'https://api.github.com';

export function ghConfig(env = process.env) {
  const repo = env.GITHUB_REPO || '';
  return {
    token: env.GITHUB_TOKEN || '',
    repo,
    branch: env.GITHUB_BRANCH || 'main',
    reportsBranch: env.GITHUB_REPORTS_BRANCH || 'reports',
    ready: /^[\w.-]+\/[\w.-]+$/.test(repo) && !!env.GITHUB_TOKEN,
  };
}

export async function gh(cfg, path, { method = 'GET', body, accept = 'application/vnd.github+json', fetchImpl = fetch } = {}) {
  const res = await fetchImpl(API + path, {
    method,
    headers: { authorization: `Bearer ${cfg.token}`, accept, 'x-github-api-version': '2022-11-28', 'user-agent': 'happybird-content-server',
      ...(body ? { 'content-type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(8000),
  });
  return res;
}

export async function getFileText(cfg, path, ref, fetchImpl) {
  const res = await gh(cfg, `/repos/${cfg.repo}/contents/${path.split('/').map(encodeURIComponent).join('/')}?ref=${encodeURIComponent(ref)}`,
    { accept: 'application/vnd.github.raw+json', fetchImpl });
  if (res.status === 404) return null;
  if (!res.ok) throw Object.assign(new Error(`GitHub returned ${res.status} for ${path}`), { status: 502 });
  return res;
}

export const WORKFLOWS = { validate: 'validate.yml', publish: 'publish.yml' };
