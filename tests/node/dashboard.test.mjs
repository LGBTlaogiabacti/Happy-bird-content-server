// Runs the REAL admin dashboard script (public/admin/admin.js) in jsdom against mocked server APIs.
// jsdom is optional (not a dependency of the project): `npm install --no-save jsdom` to enable; otherwise these tests are skipped.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

let JSDOM = null;
try { ({ JSDOM } = await import('jsdom')); } catch { /* skipped below */ }
const skip = JSDOM ? false : 'jsdom is not installed';
const root = join(fileURLToPath(import.meta.url), '..', '..', '..');
const html = readFileSync(join(root, 'public/admin/index.html'), 'utf8').replace(/<script[^>]*><\/script>/, '');
const js = readFileSync(join(root, 'public/admin/admin.js'), 'utf8');

const item = (id, over = {}) => ({ id, area: 'items', type: id.startsWith('pipe') ? 'pipe_skin' : 'bird_skin', path: `content/items/x/${id}.json`, size: 500, sha256: 'a'.repeat(64),
  valid: true, errors: [], warnings: [], name: id, rarity: 'rare', price: { coins: 600 }, tags: ['t'], order: 1, description: '', status: 'published', published_version: 1,
  preview: true, preview_public: true, source: `{"id": "${id}"}`, ...over });
const CATALOG = { validation: { ok: true, publishable: 3, publishable_valid: 3, errors: 0 }, validation_errors: [], duplicates: [], stray_files: [], unreferenced_files: [], missing_files: [],
  manifest: { content_version: '2.5.1', entries: 3 },
  items: [item('bird_a', { name: 'Alpha', rarity: 'epic' }), item('bird_b', { status: 'new', published_version: null }), item('pipe_c', { name: '<img src=x onerror=window.__xss=1>' }),
    item('bird_draft', { area: 'drafts', status: 'draft', published_version: null })] };
const rel = (id, over = {}) => ({ release_id: id, type: 'publish', rollback_of: null, content_version: '2.5.0', created_at: '2026-12-20T10:00:00Z', items_total: 3, items_enabled: 3, publisher: 'bot',
  compatible_game_versions: '2.5.x', minimum_game_version: '2.5.0', validation: { status: 'passed' }, signature: { status: 'unsigned', public_key_fingerprint: '' }, deployment: { status: 'verified' }, ...over });
const HISTORY = { current: 'r0002', releases: [rel('r0001'), rel('r0002', { content_version: '2.5.1', deployment: { status: 'pending' } })] };
const MANIFEST = { manifest_version: 1, content_version: '2.5.1', minimum_game_version: '2.5.0', last_updated: '2026-12-24',
  content: [{ id: 'bird_a', type: 'bird_skin', version: 2, file: 'items/birds/bird_a.json', sha256: 'b'.repeat(64), size: 501, enabled: true },
    { id: 'bird_old', type: 'bird_skin', version: 1, file: 'items/birds/bird_old.json', sha256: 'c'.repeat(64), size: 400, enabled: false }] };
let verifyResult = { ok: true, release_id: 'r0002', checked_at: '2026-12-24T10:00:00Z', live: { entries_checked: 3 },
  checks: [{ name: 'Live manifest matches release r0002', ok: true, detail: 'SHA-256 bbb' }, { name: 'Ed25519 signature verifies', ok: true, detail: 'signature matches the configured public key' }], errors: [] };

function setup({ configured = true, authenticated = true, runsScript = [] } = {}) {
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'https://content.test/admin/', pretendToBeVisual: true });
  const w = dom.window; const calls = [];
  let runPoll = 0;
  w.setTimeout = (fn) => setImmediate(fn);
  w.confirm = () => true;
  w.fetch = async (url, init = {}) => {
    const u = new URL(url, 'https://content.test'); calls.push({ path: u.pathname + u.search, method: init.method || 'GET', headers: init.headers || {}, body: init.body });
    const res = (status, body) => ({ ok: status < 400, status, json: async () => body });
    switch (u.pathname) {
      case '/api/auth/session': return res(200, { ok: true, configured, authenticated, csrf: authenticated ? 'CSRF1' : null });
      case '/api/auth/login': return JSON.parse(init.body).password === 'right' ? res(200, { ok: true, csrf: 'CSRF1' }) : res(401, { ok: false, error: 'wrong password' });
      case '/api/auth/logout': return res(200, { ok: true });
      case '/api/health': return res(200, { ok: true, admin_configured: true, github_configured: true });
      case '/api/admin/data': return res(200, { ok: true, catalog: CATALOG, history: HISTORY, validation: {}, meta: {}, live_manifest: MANIFEST, stale: false, reports_available: true });
      case '/api/admin/verify': return res(200, verifyResult);
      case '/api/admin/dispatch': return res(202, { ok: true, accepted: true, workflow: 'publish.yml' });
      case '/api/admin/runs':
        if (u.searchParams.get('run_id')) { const step = runsScript[Math.min(runPoll++, runsScript.length - 1)]; return res(200, step); }
        return res(200, { ok: true, runs: [{ id: 99, number: 5, workflow: 'publish.yml', event: 'workflow_dispatch', status: 'queued', conclusion: null, created_at: new Date(Date.now() + 1000).toISOString(), url: 'https://github.com/x/y/actions/runs/99' }] });
      default: return res(404, { ok: false, error: 'nope' });
    }
  };
  w.eval(js);
  return { w, d: w.document, calls };
}
const until = async (cond, what) => { for (let i = 0; i < 200; i++) { if (cond()) return; await new Promise((r) => setTimeout(r, 5)); } assert.fail('timed out waiting for ' + what); };
const click = (w, el) => el.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
const run = (status, conclusion, steps) => ({ ok: true, run: { id: 99, status, conclusion, number: 5 }, jobs: [{ name: 'build', steps }] });

test('not configured: login is disabled with an explanation', { skip }, async () => {
  const { d } = setup({ configured: false, authenticated: false });
  await until(() => !d.getElementById('login-view').hidden, 'login view');
  assert.equal(d.getElementById('login-btn').disabled, true);
  assert.match(d.getElementById('login-msg').textContent, /not configured/);
});

test('sign in: wrong password shows the error, right password opens the app', { skip }, async () => {
  const { w, d, calls } = setup({ authenticated: false });
  await until(() => !d.getElementById('login-view').hidden, 'login view');
  assert.equal(d.getElementById('app').hidden, true);
  d.getElementById('password').value = 'wrong'; click(w, d.getElementById('login-btn'));
  await until(() => d.getElementById('login-msg').textContent === 'wrong password', 'error');
  d.getElementById('password').value = 'right'; click(w, d.getElementById('login-btn'));
  await until(() => !d.getElementById('app').hidden && d.querySelectorAll('#tab-overview .stat').length > 0, 'overview');
  assert.equal(d.getElementById('password').value, '');
  assert.ok(calls.some((c) => c.path === '/api/admin/data'));
});

test('overview shows real numbers from the data', { skip }, async () => {
  const { d } = setup();
  await until(() => d.querySelectorAll('#tab-overview .stat').length >= 11, 'stats');
  const stats = Object.fromEntries([...d.querySelectorAll('#tab-overview .stat')].map((s) => [s.querySelector('.k').textContent, s.querySelector('.v').textContent]));
  assert.equal(stats['Total items (source)'], '4'); assert.equal(stats['Published'], '2'); assert.equal(stats['Drafts'], '1');
  assert.equal(stats['Manifest content version'], '2.5.1'); assert.equal(stats['Latest release'], 'r0002');
  assert.equal(stats['Deployment of latest release'], 'pending');               // never shows "verified" for an unverified release
});

test('content manager: filter, search, details, and no markup injection', { skip }, async () => {
  const { w, d } = setup();
  await until(() => d.querySelectorAll('#rows tr').length === 4, 'rows');
  const status = d.querySelectorAll('#tab-content select')[2]; status.value = 'draft'; status.dispatchEvent(new w.Event('change'));
  await until(() => d.querySelectorAll('#rows tr').length === 1, 'filtered');
  status.value = ''; status.dispatchEvent(new w.Event('change'));
  await until(() => d.querySelectorAll('#rows tr').length === 4, 'rows again');
  const search = d.querySelector('#tab-content input[type=search]'); search.value = 'alp'; search.dispatchEvent(new w.Event('input'));
  await until(() => d.querySelectorAll('#rows tr').length === 1, 'search');
  click(w, d.querySelector('#rows tr'));
  await until(() => d.querySelector('#detail img'), 'detail');
  assert.equal(d.querySelector('#detail img').getAttribute('src'), '/api/admin/preview?id=bird_a');
  assert.match(d.querySelector('#detail pre').textContent, /"id": "bird_a"/);
  search.value = 'pipe_c'; search.dispatchEvent(new w.Event('input'));
  await until(() => d.querySelectorAll('#rows tr').length === 1, 'xss row');
  assert.equal(d.querySelectorAll('#rows img').length, 0);                       // the hostile name stayed text
  assert.equal(w.__xss, undefined);
});

test('manifest preview: the published manifest on main is displayed with entries and raw JSON', { skip }, async () => {
  const { d } = setup();
  await until(() => d.querySelector('#manifest-preview tbody tr'), 'manifest preview');
  const panel = d.querySelector('#manifest-preview');
  assert.match(panel.textContent, /Content version2\.5\.1/);
  assert.match(panel.textContent, /1 enabled \/ 2 total/);
  const rows = [...panel.querySelectorAll('tbody tr')].map((r) => r.textContent);
  assert.equal(rows.length, 2);
  assert.match(rows[0], /bird_a.*bird_skin.*2.*yes.*501.*items\/birds\/bird_a\.json/);
  assert.match(rows[1], /bird_old.*no/);
  assert.match(panel.querySelector('details pre').textContent, /"content_version": "2\.5\.1"/);
});

test('live check: asks the server, shows real checks, and shows failures as failures', { skip }, async () => {
  verifyResult = { ...verifyResult };
  const { w, d, calls } = setup();
  await until(() => d.querySelector('#verify-panel button'), 'verify panel');
  click(w, d.querySelector('#verify-panel button'));
  await until(() => d.querySelector('#verify-summary'), 'verify result');
  assert.ok(calls.some((c) => c.path === '/api/admin/verify' && c.method === 'GET'));
  assert.match(d.querySelector('#verify-summary').textContent, /Live content matches release r0002/);
  assert.match(d.querySelector('#verify-panel').textContent, /Ed25519 signature verifies/);
  assert.equal(d.querySelector('#verify-panel .bad'), null);
  // a negative answer from the server must never be rendered as success
  verifyResult = { ok: false, release_id: 'r0002', checked_at: '2026-12-24T10:01:00Z', live: { entries_checked: 3 },
    checks: [{ name: 'Live manifest matches release r0002', ok: false, detail: 'live differs' }], errors: ['Live manifest matches release r0002: live differs'] };
  click(w, d.querySelector('#verify-panel button'));
  await until(() => /does NOT match/.test(d.querySelector('#verify-summary')?.textContent || ''), 'negative result');
  assert.match(d.querySelector('#verify-panel').textContent, /live differs/);
  assert.ok(!/Live content matches release/.test(d.querySelector('#verify-summary').textContent));
});

test('publish: needs confirmation, sends CSRF token, and a failed run is NEVER shown as success', { skip }, async () => {
  const failed = run('completed', 'failure', [{ name: 'Validate content', status: 'completed', conclusion: 'success' }, { name: 'Publish release', status: 'completed', conclusion: 'success' },
    { name: 'Wait for Netlify and verify live content', status: 'completed', conclusion: 'failure' }]);
  const running = run('in_progress', null, [{ name: 'Validate content', status: 'completed', conclusion: 'success' }, { name: 'Publish release', status: 'in_progress', conclusion: null }]);
  const { w, d, calls } = setup({ runsScript: [running, failed] });
  await until(() => d.querySelector('#tab-publish button.primary'), 'publish tab');
  const go = d.querySelector('#tab-publish button.primary');
  assert.equal(go.disabled, true);
  const box = d.getElementById('confirm'); box.checked = true; box.dispatchEvent(new w.Event('change'));
  assert.equal(go.disabled, false);
  click(w, go);
  await until(() => /finished with result: failure/.test(d.querySelector('#pipeline p').textContent), 'final status');
  const dispatch = calls.find((c) => c.path === '/api/admin/dispatch');
  assert.equal(dispatch.method, 'POST'); assert.equal(dispatch.headers['x-csrf-token'], 'CSRF1');
  assert.deepEqual(JSON.parse(dispatch.body), { action: 'publish', confirm: true });
  const steps = [...d.querySelectorAll('#steps li')].map((li) => li.textContent);
  assert.deepEqual(steps, ['Validatepassed', 'Generate manifest, hash, sign, verifypassed', 'Verify deploymentfailed']);
  assert.match(d.querySelector('#pipeline p').textContent, /Nothing was reported as published/);
  assert.ok(!/successfully/.test(d.querySelector('#pipeline').textContent));
});

test('publish: a successful run is reported only when GitHub says completed/success', { skip }, async () => {
  const ok = run('completed', 'success', [{ name: 'Validate content', status: 'completed', conclusion: 'success' }]);
  const { w, d } = setup({ runsScript: [ok] });
  await until(() => d.querySelector('#tab-publish button'), 'publish tab');
  const validate = [...d.querySelectorAll('#tab-publish button')].find((b) => b.textContent === 'Run validation');
  click(w, validate);
  await until(() => /completed successfully/.test(d.querySelector('#pipeline p').textContent), 'success');
});

test('releases: history is listed and rollback dispatches the selected release', { skip }, async () => {
  const done = run('completed', 'success', []);
  const { w, d, calls } = setup({ runsScript: [done] });
  await until(() => d.querySelectorAll('#tab-releases tbody tr').length === 2, 'history');
  const rows = [...d.querySelectorAll('#tab-releases tbody tr')];
  assert.match(rows[0].textContent, /r0002 \(current\)/);
  assert.equal(rows[0].querySelector('button'), null);                            // the current release cannot be rolled back to
  click(w, rows[1].querySelector('button'));
  await until(() => calls.some((c) => c.path === '/api/admin/dispatch'), 'dispatch');
  assert.deepEqual(JSON.parse(calls.find((c) => c.path === '/api/admin/dispatch').body), { action: 'rollback', confirm: true, release_id: 'r0001' });
});

test('an expired session returns to the login screen', { skip }, async () => {
  const { w, d } = setup();
  await until(() => d.querySelectorAll('#tab-overview .stat').length > 0, 'loaded');
  const original = w.fetch;
  w.fetch = async (url, init) => (String(url).includes('/api/admin/runs') ? { ok: false, status: 401, json: async () => ({ error: 'not signed in' }) } : original(url, init));
  click(w, d.querySelector('[data-tab=publish]'));
  const validate = [...d.querySelectorAll('#tab-publish button')].find((b) => b.textContent === 'Run validation');
  w.fetch = async () => ({ ok: false, status: 401, json: async () => ({ error: 'not signed in' }) });
  click(w, validate);
  await until(() => !d.getElementById('login-view').hidden, 'login view');
});
