// Runs the REAL public site script (public/site.js) in jsdom against mocked data files. Skipped when jsdom is not installed.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { webcrypto, createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

let JSDOM = null;
try { ({ JSDOM } = await import('jsdom')); } catch { /* skipped */ }
const skip = JSDOM ? false : 'jsdom is not installed';
const root = join(fileURLToPath(import.meta.url), '..', '..', '..');
const html = readFileSync(join(root, 'public/index.html'), 'utf8').replace(/<script[^>]*><\/script>/, '');
const js = readFileSync(join(root, 'public/site.js'), 'utf8');
const MANIFEST = Buffer.from('{"manifest_version":1}\n');
const sha = createHash('sha256').update(MANIFEST).digest('hex');
const release = (over = {}) => ({ release_id: 'r0001', type: 'publish', content_version: '2.5.0', created_at: '2026-12-20T10:00:00Z', manifest_sha256: sha, items_enabled: 2, items_total: 2,
  signature: { status: 'unsigned' }, deployment: { status: 'pending' }, ...over });
const STATUS = { generated_at: '2026-12-20T10:00:00Z', verified_against_game: '2.5.0', manifest_path: '/content/manifest.json', channel: { path: '/content/', game_versions: '2.5.x', minimum_game_version: '2.5.0' },
  current_release: release(), counts: { enabled: 2, bird_skin: 1, pipe_skin: 1 }, signing: { status: 'unsigned' }, recent_releases: [release()] };
const CATALOG = { items: [{ id: 'bird_a', type: 'bird_skin', name: '<img src=x onerror=window.__xss=1>', description: 'd', rarity: 'epic', price: { coins: 600 }, tags: ['t1'], version: 2, preview: 'previews/bird_a.png' },
  { id: 'pipe_b', type: 'pipe_skin', name: 'Gold', description: '', rarity: 'rare', price: { coins: 1500 }, tags: [], version: 1, preview: null }] };

function load({ manifest = MANIFEST, manifestStatus = 200, data = {} } = {}) {
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'https://content.test/' });
  const w = dom.window; Object.defineProperty(w, 'crypto', { value: webcrypto, configurable: true });
  w.fetch = async (url) => {
    const u = String(url);
    const ok = (body) => ({ ok: true, status: 200, json: async () => body });
    if (u === '/data/status.json') return ok(data.status || STATUS);
    if (u === '/data/catalog.json') return ok(data.catalog || CATALOG);
    if (u === '/content/manifest.json') return { ok: manifestStatus === 200, status: manifestStatus, arrayBuffer: async () => manifest.buffer.slice(manifest.byteOffset, manifest.byteOffset + manifest.byteLength) };
    return { ok: false, status: 404, json: async () => ({}) };
  };
  w.eval(js);
  return w;
}
const until = async (cond, what) => { for (let i = 0; i < 200; i++) { if (cond()) return; await new Promise((r) => setTimeout(r, 5)); } assert.fail('timed out waiting for ' + what); };

test('public site renders real catalog data safely and confirms the live manifest', { skip }, async () => {
  const w = load(); const d = w.document;
  await until(() => d.querySelectorAll('#status-list li').length >= 3, 'status rows');
  assert.equal(d.querySelectorAll('#birds-grid .card').length, 1);
  assert.equal(d.querySelectorAll('#pipes-grid .card').length, 1);
  assert.equal(d.getElementById('bird-count').textContent, '(1)');
  assert.equal(d.querySelectorAll('#birds-grid img').length, 1);                        // only the preview image; hostile name is text
  assert.equal(w.__xss, undefined);
  assert.match(d.getElementById('facts').textContent, /https:\/\/content\.test\/content\//);
  assert.match(d.getElementById('manifest-facts').textContent, new RegExp(sha));
  const rows = [...d.querySelectorAll('#status-list li')].map((l) => l.textContent);
  assert.ok(rows.some((r) => /Live manifest matches the latest release.*yes/.test(r)));
  assert.ok(rows.some((r) => /deployment check by the pipeline.*pending/.test(r)));    // never claims "verified" without the pipeline's verification
  assert.equal(d.querySelectorAll('#release-table tbody tr').length, 1);
});

test('public site reports a stale or unreachable live manifest instead of hiding it', { skip }, async () => {
  let w = load({ manifest: Buffer.from('something else') }); let d = w.document;
  await until(() => d.querySelectorAll('#status-list li').length >= 3, 'rows');
  assert.ok([...d.querySelectorAll('#status-list li')].some((l) => /no \(deployment in progress or stale\)/.test(l.textContent)));
  w = load({ manifestStatus: 503 }); d = w.document;
  await until(() => d.querySelectorAll('#status-list li').length >= 2, 'rows');
  assert.ok([...d.querySelectorAll('#status-list li')].some((l) => /unreachable: HTTP 503/.test(l.textContent)));
});

test('public site with no release yet says so and shows empty states', { skip }, async () => {
  const w = load({ data: { status: { ...STATUS, current_release: null, recent_releases: [], counts: { enabled: 0, bird_skin: 0, pipe_skin: 0 } }, catalog: { items: [] } } }); const d = w.document;
  await until(() => d.querySelectorAll('#status-list li').length >= 2, 'rows');
  assert.match(d.getElementById('birds-grid').textContent, /No bird skins are published yet/);
  assert.ok([...d.querySelectorAll('#status-list li')].some((l) => /no release published/.test(l.textContent)));
});

test('public site shows an error banner when the data files cannot be loaded', { skip }, async () => {
  const dom = new JSDOM(html, { runScripts: 'outside-only', url: 'https://content.test/' });
  dom.window.fetch = async () => ({ ok: false, status: 500, json: async () => ({}) });
  dom.window.eval(js);
  await until(() => /Could not load server data/.test(dom.window.document.querySelector('main').textContent), 'banner');
});
