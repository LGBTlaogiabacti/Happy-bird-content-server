import test from 'node:test';
import assert from 'node:assert/strict';
import { generateKeyPairSync, sign as edSign, createHash } from 'node:crypto';
import login from '../../netlify/functions/auth-login.mjs';
import dispatch, { plan } from '../../netlify/functions/admin-dispatch.mjs';
import runs from '../../netlify/functions/admin-runs.mjs';
import data from '../../netlify/functions/admin-data.mjs';
import preview from '../../netlify/functions/admin-preview.mjs';
import verify, { decodeSignature, verifyEd25519 } from '../../netlify/functions/admin-verify.mjs';
import { setup, login as doLogin, authed, req, fakeFetch, ORIGIN } from './helpers.mjs';

const TOKEN = 'ghp_SECRET_TOKEN_VALUE';

test('plan(): allowlisted actions and strict input validation', () => {
  assert.deepEqual(plan({ action: 'validate' }), { workflow: 'validate.yml', inputs: {} });
  assert.deepEqual(plan({ action: 'publish', confirm: true }), { workflow: 'publish.yml', inputs: { action: 'publish' } });
  assert.deepEqual(plan({ action: 'publish', confirm: true, content_version: '2.5.4' }).inputs, { action: 'publish', content_version: '2.5.4' });
  assert.deepEqual(plan({ action: 'rollback', confirm: true, release_id: 'r0003' }).inputs, { action: 'rollback', release_id: 'r0003' });
  for (const bad of [{ action: 'publish' }, { action: 'publish', confirm: 'yes' }, { action: 'rollback', confirm: true },
    { action: 'rollback', confirm: true, release_id: '../x' }, { action: 'rollback', confirm: true, release_id: 'r3' },
    { action: 'publish', confirm: true, content_version: '2.5.4; rm -rf' }, { action: 'delete' }, {}, { action: ['publish'], confirm: true },
    { action: 'publish', confirm: true, content_version: 5 }]) assert.ok(plan(bad).error, JSON.stringify(bad));
});

test('dispatch: every privileged endpoint refuses anonymous callers', async () => {
  await setup();
  const f = fakeFetch({});
  for (const [fn, path, method] of [[dispatch, '/api/admin/dispatch', 'POST'], [runs, '/api/admin/runs', 'GET'], [data, '/api/admin/data', 'GET'],
    [preview, '/api/admin/preview?id=bird_a', 'GET'], [verify, '/api/admin/verify', 'GET']]) {
    const res = await fn(req(path, { method, body: method === 'POST' ? { action: 'validate' } : undefined }), {}, { fetchImpl: f });
    assert.equal(res.status, 401, path);
  }
  assert.equal(f.calls.length, 0);                                                         // nothing reached GitHub
});

test('dispatch: triggers the workflow with the token only server-side', async () => {
  await setup();
  const s = await doLogin(login);
  const f = fakeFetch({ '/dispatches': { status: 204 } });
  const res = await dispatch(authed(s, '/api/admin/dispatch', { method: 'POST', body: { action: 'rollback', confirm: true, release_id: 'r0002' } }), {}, { fetchImpl: f });
  assert.equal(res.status, 202);
  const text = await res.text();
  assert.ok(!text.includes(TOKEN));
  for (const [k, v] of res.headers) assert.ok(!String(v).includes(TOKEN), k);
  assert.equal(f.calls.length, 1);
  const call = f.calls[0];
  assert.equal(call.url, 'https://api.github.com/repos/acme/content/actions/workflows/publish.yml/dispatches');
  assert.equal(call.init.headers.authorization, `Bearer ${TOKEN}`);
  assert.deepEqual(JSON.parse(call.init.body), { ref: 'main', inputs: { action: 'rollback', release_id: 'r0002' } });
  assert.match(JSON.parse(text).note, /not a result/);                                   // 202 is "queued", never "published"
});

test('dispatch: bad input never reaches GitHub; GitHub failures are reported as failures', async () => {
  await setup();
  const s = await doLogin(login);
  const f = fakeFetch({ '/dispatches': { status: 404 } });
  const call = (body) => dispatch(authed(s, '/api/admin/dispatch', { method: 'POST', body }), {}, { fetchImpl: f });
  assert.equal((await call({ action: 'publish' })).status, 400);
  assert.equal((await call({ action: 'nope' })).status, 400);
  assert.equal(f.calls.length, 0);
  const res = await call({ action: 'validate' });
  assert.equal(res.status, 502);
  assert.equal((await res.json()).ok, false);
});

test('dispatch: CSRF protected and not configured without GitHub settings', async () => {
  await setup();
  const s = await doLogin(login);
  const f = fakeFetch({ '/dispatches': { status: 204 } });
  const noCsrf = req('/api/admin/dispatch', { method: 'POST', body: { action: 'validate' }, headers: { cookie: s.cookie } });
  assert.equal((await dispatch(noCsrf, {}, { fetchImpl: f })).status, 403);
  delete process.env.GITHUB_TOKEN;
  assert.equal((await dispatch(authed(s, '/api/admin/dispatch', { method: 'POST', body: { action: 'validate' } }), {}, { fetchImpl: f })).status, 503);
  assert.equal(f.calls.length, 0);
});

test('runs: lists real runs and the real steps of one run', async () => {
  await setup();
  const s = await doLogin(login);
  const run = { id: 7, run_number: 3, path: '.github/workflows/publish.yml', event: 'workflow_dispatch', status: 'completed', conclusion: 'failure',
    created_at: '2026-12-20T10:00:00Z', updated_at: '', head_sha: 'abc', html_url: 'https://github.com/acme/content/actions/runs/7', triggering_actor: { login: 'bot' } };
  const f = fakeFetch({ '/workflows/validate.yml/runs': { json: { workflow_runs: [] } }, '/workflows/publish.yml/runs': { json: { workflow_runs: [run] } },
    '/actions/runs/7/jobs': { json: { jobs: [{ name: 'publish', status: 'completed', conclusion: 'failure', steps: [{ name: 'Validate content', status: 'completed', conclusion: 'success' }, { name: 'Verify deployment', status: 'completed', conclusion: 'failure' }] }] } },
    '/actions/runs/7': { json: run } });
  const list = await (await runs(authed(s, '/api/admin/runs'), {}, { fetchImpl: f })).json();
  assert.equal(list.runs[0].conclusion, 'failure');
  const one = await (await runs(authed(s, '/api/admin/runs?run_id=7'), {}, { fetchImpl: f })).json();
  assert.equal(one.jobs[0].steps[1].conclusion, 'failure');
  assert.equal((await runs(authed(s, '/api/admin/runs?run_id=7;drop'), {}, { fetchImpl: f })).status, 400);
});

test('data: reports are flagged stale when content changed after they were generated', async () => {
  await setup();
  const s = await doLogin(login);
  const reports = { 'catalog_full.json': { items: [] }, 'history.json': { releases: [] }, 'validation.json': { ok: true }, 'meta.json': { content_commit: 'old' } };
  const published = { manifest_version: 1, content_version: '2.5.1', content: [] };
  const f = async (url, init) => {
    const name = Object.keys(reports).find((n) => url.includes('/contents/' + n));
    if (name) return new Response(JSON.stringify(reports[name]), { status: 200 });
    if (url.includes('/contents/public/content/manifest.json')) return new Response(JSON.stringify(published), { status: 200 });
    if (url.includes('/commits')) return new Response(JSON.stringify([{ sha: 'new' }]), { status: 200 });
    return new Response('', { status: 404 });
  };
  let body = await (await data(authed(s, '/api/admin/data'), {}, { fetchImpl: f })).json();
  assert.equal(body.stale, true);
  assert.deepEqual(body.live_manifest, published);
  reports['meta.json'].content_commit = 'new';
  body = await (await data(authed(s, '/api/admin/data'), {}, { fetchImpl: f })).json();
  assert.equal(body.stale, false);
});

test('verify: live manifest, signature and every enabled item are checked against the recorded release', async () => {
  await setup();
  const s = await doLogin(login);
  const itemBytes = Buffer.from('{"id":"bird_a","name":"A"}\n');
  const itemSha = createHash('sha256').update(itemBytes).digest('hex');
  const manifestBytes = Buffer.from(JSON.stringify({ manifest_version: 1, content_version: '2.5.1', minimum_game_version: '2.5.0',
    content: [{ id: 'bird_a', type: 'bird_skin', version: 1, file: 'items/birds/bird_a.json', sha256: itemSha, size: itemBytes.length, enabled: true },
      { id: 'bird_gone', type: 'bird_skin', version: 1, file: 'items/birds/bird_gone.json', sha256: 'f'.repeat(64), size: 3, enabled: false }] }, null, 4) + '\n');
  const manifestSha = createHash('sha256').update(manifestBytes).digest('hex');
  const { publicKey, privateKey } = generateKeyPairSync('ed25519');
  const publicHex = publicKey.export({ format: 'der', type: 'spki' }).subarray(-32).toString('hex');
  const signature = edSign(null, manifestBytes, privateKey);
  assert.equal(verifyEd25519(manifestBytes, signature, publicHex), true);
  assert.equal(decodeSignature(signature).length, 64);
  assert.equal(decodeSignature(Buffer.from(signature.toString('hex'))).length, 64);
  const history = { current: 'r0002', releases: [{ release_id: 'r0002', content_version: '2.5.1', manifest_sha256: manifestSha, signature: { status: 'signed' } }] };
  const ghFetch = fakeFetch({ '/contents/history.json': { json: history } });
  const live = async (url) => {
    const path = new URL(url).pathname;
    const json = (v) => new Response(JSON.stringify(v), { status: 200, headers: { 'content-type': 'application/json' } });
    if (path === '/data/status.json') return json({ signing: { configured_public_key: publicHex } });
    if (path === '/content/manifest.json') return new Response(manifestBytes, { status: 200, headers: { 'content-type': 'application/json' } });
    if (path === '/content/signatures/manifest.sig') return new Response(signature, { status: 200, headers: { 'content-type': 'application/octet-stream' } });
    if (path === '/content/items/birds/bird_a.json') return new Response(itemBytes, { status: 200, headers: { 'content-type': 'application/json' } });
    return new Response('nope', { status: 404 });
  };
  const res = await verify(authed(s, '/api/admin/verify'), {}, { fetchImpl: ghFetch, liveFetchImpl: live });
  const body = await res.json();
  assert.equal(res.status, 200);
  assert.equal(body.ok, true, JSON.stringify(body));
  assert.equal(body.release_id, 'r0002');
  assert.equal(body.live.entries_checked, 1);
  assert.ok(body.checks.some((c) => c.name === 'Ed25519 signature verifies' && c.ok));
  assert.ok(body.checks.some((c) => c.name === 'Item bird_a' && c.ok));

  // a single changed item byte, a missing signature and a stale release must all fail the check
  const badItem = Buffer.from('{"id":"bird_a","name":"B"}\n');
  const liveBadItem = async (url) => (new URL(url).pathname === '/content/items/birds/bird_a.json'
    ? new Response(badItem, { status: 200, headers: { 'content-type': 'application/json' } }) : live(url));
  let failed = await (await verify(authed(s, '/api/admin/verify'), {}, { fetchImpl: ghFetch, liveFetchImpl: liveBadItem })).json();
  assert.equal(failed.ok, false);
  assert.ok(failed.checks.some((c) => c.name === 'Item bird_a' && !c.ok));
  const liveNoSig = async (url) => (new URL(url).pathname === '/content/signatures/manifest.sig' ? new Response('', { status: 404 }) : live(url));
  failed = await (await verify(authed(s, '/api/admin/verify'), {}, { fetchImpl: ghFetch, liveFetchImpl: liveNoSig })).json();
  assert.equal(failed.ok, false);
  assert.ok(failed.checks.some((c) => c.name === 'Ed25519 signature verifies' && !c.ok));
  const staleHistory = { current: 'r0002', releases: [{ release_id: 'r0002', content_version: '2.5.0', manifest_sha256: '0'.repeat(64), signature: { status: 'signed' } }] };
  failed = await (await verify(authed(s, '/api/admin/verify'), {}, { fetchImpl: fakeFetch({ '/contents/history.json': { json: staleHistory } }), liveFetchImpl: live })).json();
  assert.equal(failed.ok, false);
  assert.ok(failed.errors.length >= 2);
  assert.equal(new URL(ORIGIN).protocol, 'https:');
});

test('verify: refused when GitHub settings or the site origin are missing', async () => {
  await setup();
  const s = await doLogin(login);
  delete process.env.GITHUB_TOKEN;
  assert.equal((await verify(authed(s, '/api/admin/verify'), {}, {})).status, 503);
  await setup();
  const s2 = await doLogin(login);
  delete process.env.SITE_ORIGIN;
  assert.equal((await verify(authed(s2, '/api/admin/verify'), {}, {})).status, 503);
});

test('preview: validates ids and serves only PNG with nosniff', async () => {
  await setup();
  const s = await doLogin(login);
  const f = fakeFetch({ '/contents/previews/bird_a.png': { body: 'PNGDATA' } });
  assert.equal((await preview(authed(s, '/api/admin/preview?id=../../secret'), {}, { fetchImpl: f })).status, 400);
  assert.equal((await preview(authed(s, '/api/admin/preview?id=BIRD'), {}, { fetchImpl: f })).status, 400);
  const ok = await preview(authed(s, '/api/admin/preview?id=bird_a'), {}, { fetchImpl: f });
  assert.equal(ok.status, 200);
  assert.equal(ok.headers.get('content-type'), 'image/png');
  assert.equal(ok.headers.get('x-content-type-options'), 'nosniff');
  assert.equal((await preview(authed(s, '/api/admin/preview?id=bird_missing'), {}, { fetchImpl: f })).status, 404);
});
