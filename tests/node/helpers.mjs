import { hashPassword, resetRateLimits } from '../../netlify/lib/auth.mjs';

export const SECRET = 'x'.repeat(40);
export const ORIGIN = 'https://content.example.test';
export let HASH;
export async function setup(extra = {}) {
  HASH ??= await hashPassword('correct horse battery', { n: 1024 });
  delete process.env.HBCS_INSECURE_COOKIES; delete process.env.CONTEXT;
  Object.assign(process.env, { SESSION_SECRET: SECRET, ADMIN_PASSWORD_HASH: HASH, SITE_ORIGIN: ORIGIN, GITHUB_REPO: 'acme/content',
    GITHUB_TOKEN: 'ghp_SECRET_TOKEN_VALUE', GITHUB_BRANCH: 'main', ...extra });
  resetRateLimits();
}
export const req = (path, { method = 'GET', body, headers = {} } = {}) =>
  new Request(ORIGIN + path, { method, headers: { origin: ORIGIN, 'content-type': 'application/json', ...headers }, body: body === undefined ? undefined : JSON.stringify(body) });

export async function login(handler) {
  const res = await handler(req('/api/auth/login', { method: 'POST', body: { password: 'correct horse battery' } }));
  const cookie = res.headers.get('set-cookie').split(';')[0];
  const { csrf } = await res.json();
  return { cookie, csrf };
}
export const authed = (s, path, opts = {}) => req(path, { ...opts, headers: { cookie: s.cookie, 'x-csrf-token': s.csrf, ...(opts.headers || {}) } });

/** fetch stub recording every call; `routes` maps a path substring to {status, body, json}. */
export function fakeFetch(routes) {
  const calls = [];
  const impl = async (url, init = {}) => {
    calls.push({ url, init });
    const key = Object.keys(routes).find((k) => url.includes(k));
    const r = key ? routes[key] : { status: 404 };
    const body = r.json !== undefined ? JSON.stringify(r.json) : r.body ?? '';
    return new Response(r.status === 204 ? null : body, { status: r.status ?? 200 });
  };
  impl.calls = calls;
  return impl;
}
