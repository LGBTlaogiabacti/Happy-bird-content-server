// Admin dashboard. Every number and status shown here comes from the server APIs (GitHub reports branch + workflow runs).
// Nothing is marked successful because a request was sent: results come only from the completed workflow run.
const $ = (id) => document.getElementById(id);
const h = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) { if (k === 'class') e.className = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (v !== false && v != null) e.setAttribute(k, v === true ? '' : v); }
  for (const kid of kids.flat()) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return e;
};
const S = { msg: null, csrf: null, data: null, health: null, runs: [], filter: { q: '', type: '', rarity: '', status: '' }, sort: 'id', sel: null, tracking: null,
  verify: null, verifyError: null, verifyBusy: false };

async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(path, { method, headers: { ...(body ? { 'content-type': 'application/json' } : {}), ...(S.csrf ? { 'x-csrf-token': S.csrf } : {}) }, body: body ? JSON.stringify(body) : undefined });
  let json = null; try { json = await res.json(); } catch { /* not json */ }
  if (res.status === 401) { showLogin(); throw new Error('session expired'); }
  if (!res.ok) throw new Error((json && json.error) || `HTTP ${res.status}`);
  return json;
}
const when = (s) => (s ? s.replace('T', ' ').replace('Z', ' UTC') : '-');
const price = (p) => Object.entries(p || {}).map(([k, v]) => `${v} ${k}`).join(' / ') || '-';
const pill = (t, cls = '') => h('span', { class: 'pill ' + cls }, t);
const statusClass = (s) => ({ published: 'ok', new: 'warn', modified: 'warn', draft: 'muted', withdrawn: 'muted', invalid: 'bad' }[s] || '');

// ---------------------------------------------------------------- session
function showLogin() { $('app').hidden = true; $('login-view').hidden = false; S.csrf = null; }
async function boot() {
  const s = await (await fetch('/api/auth/session')).json();
  if (!s.configured) { $('login-view').hidden = false; $('login-msg').textContent = 'The admin API is not configured yet (see docs/DEPLOYMENT.md).'; $('login-btn').disabled = true; return; }
  if (!s.authenticated) return showLogin();
  S.csrf = s.csrf; $('login-view').hidden = true; $('app').hidden = false; await refresh();
}
$('login-btn').addEventListener('click', async () => {
  $('login-msg').textContent = '';
  try {
    const res = await fetch('/api/auth/login', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ password: $('password').value }) });
    const j = await res.json();
    if (!res.ok) throw new Error(j.error || 'sign-in failed');
    $('password').value = ''; S.csrf = j.csrf; $('login-view').hidden = true; $('app').hidden = false; await refresh();
  } catch (e) { $('login-msg').textContent = e.message; }
});
$('password').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('login-btn').click(); });
$('logout-btn').addEventListener('click', async () => { await api('/api/auth/logout', { method: 'POST' }).catch(() => {}); showLogin(); });
$('tabs').addEventListener('click', (e) => { const t = e.target.dataset.tab; if (!t) return; for (const b of $('tabs').children) b.classList.toggle('on', b === e.target); for (const n of ['overview', 'content', 'publish', 'releases']) $('tab-' + n).hidden = n !== t; });

async function refresh() {
  const banner = $('banner'); banner.hidden = true; banner.className = 'banner';
  try {
    [S.data, S.health] = await Promise.all([api('/api/admin/data'), fetch('/api/health').then((r) => r.json())]);
    S.runs = (await api('/api/admin/runs')).runs;
  } catch (e) { banner.hidden = false; banner.classList.add('bad'); banner.textContent = 'Could not load data: ' + e.message; }
  if (S.data && !S.data.reports_available) { banner.hidden = false; banner.textContent = 'No reports exist yet. Run validation from the Publish tab to generate them.'; }
  else if (S.data && S.data.stale) { banner.hidden = false; banner.textContent = 'Content in the repository changed after the last validation. The numbers below describe the older state; run validation again.'; }
  renderOverview(); renderContent(); renderPublish(); renderReleases();
}

// ---------------------------------------------------------------- overview
const stat = (k, v, s) => h('div', { class: 'stat' }, h('div', { class: 'k' }, k), h('div', { class: 'v' }, v), s ? h('div', { class: 's' }, s) : null);
function items() { return (S.data && S.data.catalog && S.data.catalog.items) || []; }
function renderOverview() {
  const root = $('tab-overview'); root.replaceChildren();
  const cat = S.data && S.data.catalog; const hist = S.data && S.data.history; const cur = hist && hist.releases.find((r) => r.release_id === hist.current);
  const n = (f) => items().filter(f).length;
  const v = cat && cat.validation;
  const lastRun = S.runs[0];
  root.append(h('h2', {}, 'Overview'), h('div', { class: 'cards' },
    stat('Total items (source)', items().filter((i) => i.area !== 'manifest-only').length, `${n((i) => i.type === 'bird_skin')} bird, ${n((i) => i.type === 'pipe_skin')} pipe`),
    stat('Published', n((i) => i.status === 'published'), `${n((i) => i.status === 'new' || i.status === 'modified')} waiting to publish`),
    stat('Drafts', n((i) => i.status === 'draft'), 'never published'),
    stat('Withdrawn', n((i) => i.status === 'withdrawn'), 'kept by players who own them'),
    stat('Manifest content version', cat && cat.manifest.content_version || '-', cat ? `${cat.manifest.entries} entries` : ''),
    stat('Latest release', cur ? cur.release_id : '-', cur ? `${cur.type}, ${when(cur.created_at)}` : 'none'),
    stat('Deployment of latest release', cur ? cur.deployment.status : '-', cur && cur.deployment.checked_at ? 'checked ' + when(cur.deployment.checked_at) : 'not verified yet'),
    stat('Signature', cur ? cur.signature.status : '-', cur && cur.signature.public_key_fingerprint ? 'key ' + cur.signature.public_key_fingerprint : 'SHA-256 integrity only'),
    stat('Content validation', v ? (v.ok ? 'passing' : 'failing') : '-', v ? `${v.publishable_valid}/${v.publishable} publishable valid, ${v.errors} errors` : ''),
    stat('Compatibility', cur ? cur.compatible_game_versions : '2.5.x', cur ? 'minimum game ' + cur.minimum_game_version : ''),
    stat('System health', S.health && S.health.admin_configured && S.health.github_configured ? 'configured' : 'incomplete', lastRun ? `last workflow: ${lastRun.workflow} ${lastRun.conclusion || lastRun.status}` : 'no workflow runs yet')));
  if (cat && cat.validation_errors.length) root.append(h('div', { class: 'panel' }, h('h3', {}, 'Validation errors'), h('ul', {}, cat.validation_errors.map((e) => h('li', { class: 'bad' }, e)))));
  root.append(verifyPanel());
}

// ---------------------------------------------------------------- live deployment check (server-side, read-only)
function verifyPanel() {
  const panel = h('div', { class: 'panel', id: 'verify-panel' }, h('h3', {}, 'Live deployment check'),
    h('p', { class: 'muted' }, 'Compares the live manifest, its Ed25519 signature and every enabled item with the current release recorded in the reports branch.'),
    h('div', { class: 'row' }, h('button', { disabled: S.verifyBusy, onclick: verifyLive }, S.verifyBusy ? 'Checking live site...' : 'Verify live site now')));
  if (S.verifyError) panel.append(h('p', { class: 'bad', id: 'verify-error' }, 'Live check failed: ' + S.verifyError));
  if (S.verify) {
    const v = S.verify;
    panel.append(h('h3', { class: v.ok ? 'ok' : 'bad', id: 'verify-summary' }, v.ok ? `Live content matches release ${v.release_id || ''}` : 'Live content does NOT match the recorded release'));
    if (v.checked_at) panel.append(h('p', { class: 'muted' }, 'Checked ' + when(v.checked_at)));
    if (v.checks && v.checks.length) panel.append(h('div', { class: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Check', 'Result', 'Detail'].map((c) => h('th', {}, c)))),
      h('tbody', {}, v.checks.map((c) => h('tr', {}, h('td', {}, c.name), h('td', { class: c.ok ? 'ok' : 'bad' }, c.ok ? 'ok' : 'failed'), h('td', {}, c.detail)))))));
    if (v.errors && v.errors.length) panel.append(h('ul', {}, v.errors.map((e) => h('li', { class: 'bad' }, e))));
  }
  return panel;
}
async function verifyLive() {
  if (S.verifyBusy) return;
  S.verifyBusy = true; S.verifyError = null; S.verify = null; renderOverview();
  try { S.verify = await api('/api/admin/verify'); } catch (e) { S.verifyError = e.message; } finally { S.verifyBusy = false; renderOverview(); }
}

// ---------------------------------------------------------------- content manager
function renderContent() {
  const root = $('tab-content'); root.replaceChildren();
  const f = S.filter;
  const rarities = [...new Set(items().map((i) => i.rarity).filter(Boolean))];
  const on = (key) => (e) => { S.filter[key] = e.target.value; renderContent(); };
  const sel = (key, opts, label) => h('select', { onchange: on(key), 'aria-label': label }, h('option', { value: '' }, label), opts.map((o) => h('option', { value: o, selected: f[key] === o }, o)));
  root.append(h('h2', {}, 'Content'), h('div', { class: 'tools' },
    h('input', { type: 'search', placeholder: 'Search id or name', value: f.q, oninput: (e) => { S.filter.q = e.target.value; renderRows(); } }),
    sel('type', ['bird_skin', 'pipe_skin'], 'All types'), sel('rarity', rarities, 'All rarities'),
    sel('status', ['published', 'new', 'modified', 'draft', 'withdrawn', 'invalid'], 'All statuses'),
    h('select', { onchange: (e) => { S.sort = e.target.value; renderRows(); }, 'aria-label': 'Sort' }, ['id', 'name', 'rarity', 'status', 'price'].map((o) => h('option', { value: o, selected: S.sort === o }, 'Sort by ' + o)))));
  const t = h('table', {}, h('thead', {}, h('tr', {}, ['Id', 'Name', 'Type', 'Rarity', 'Price', 'Status', 'Valid'].map((c) => h('th', {}, c)))), h('tbody', { id: 'rows' }));
  root.append(h('div', { class: 'panel scroll' }, t), h('div', { id: 'detail' }));
  renderRows(); renderDetail();
  const cat = S.data && S.data.catalog;
  if (cat) root.append(h('div', { class: 'panel' }, h('h3', {}, 'Integrity checks'), h('dl', { class: 'kv' },
    h('dt', {}, 'Duplicate ids'), h('dd', {}, cat.duplicates.length ? cat.duplicates.map((d) => d.id + ' (' + d.paths.join(', ') + ')').join('; ') : 'none'),
    h('dt', {}, 'Stray files'), h('dd', {}, cat.stray_files.length ? cat.stray_files.map((s) => s.path + ': ' + s.problem).join('; ') : 'none'),
    h('dt', {}, 'Missing files'), h('dd', {}, cat.missing_files.length ? cat.missing_files.join(', ') : 'none (enabled manifest entries all have their file)'),
    h('dt', {}, 'Unreferenced'), h('dd', {}, cat.unreferenced_files.length ? cat.unreferenced_files.join(', ') + ' (not in the manifest yet)' : 'none'),
    h('dt', {}, 'Binary assets'), h('dd', {}, 'Happy Bird v2.5.0 items are JSON-only recipes; there are no asset files to check.'))));
  root.append(manifestPreview());
}
function manifestPreview() {
  const m = S.data && S.data.live_manifest;
  if (!m) return h('div', { class: 'panel', id: 'manifest-preview' }, h('h3', {}, 'Published manifest (main branch)'), h('p', { class: 'muted' }, 'No published manifest was found on the main branch.'));
  const entries = Array.isArray(m.content) ? m.content : [];
  return h('div', { class: 'panel', id: 'manifest-preview' }, h('h3', {}, 'Published manifest (main branch)'),
    h('p', { class: 'muted' }, 'What the game reads from the static host after the next deployment. Use "Verify live site now" on the Overview tab to compare it with the live CDN.'),
    h('dl', { class: 'kv' }, h('dt', {}, 'Content version'), h('dd', {}, m.content_version || '-'), h('dt', {}, 'Manifest version'), h('dd', {}, String(m.manifest_version ?? '-')),
      h('dt', {}, 'Minimum game version'), h('dd', {}, m.minimum_game_version || '-'), h('dt', {}, 'Last updated'), h('dd', {}, m.last_updated || '-'),
      h('dt', {}, 'Entries'), h('dd', {}, `${entries.filter((e) => e.enabled !== false).length} enabled / ${entries.length} total`)),
    h('div', { class: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Id', 'Type', 'Version', 'Enabled', 'Size', 'File', 'SHA-256'].map((c) => h('th', {}, c)))),
      h('tbody', {}, entries.map((e) => h('tr', {}, h('td', {}, e.id), h('td', {}, e.type), h('td', {}, String(e.version)), h('td', { class: e.enabled === false ? 'bad' : 'ok' }, e.enabled === false ? 'no' : 'yes'),
        h('td', {}, String(e.size)), h('td', {}, e.file), h('td', {}, e.sha256)))))),
    h('details', {}, h('summary', {}, 'Raw manifest JSON'), h('pre', {}, JSON.stringify(m, null, 2))));
}
function visible() {
  const f = S.filter; const q = f.q.trim().toLowerCase();
  const list = items().filter((i) => (!q || i.id.includes(q) || (i.name || '').toLowerCase().includes(q)) && (!f.type || i.type === f.type) && (!f.rarity || i.rarity === f.rarity) && (!f.status || i.status === f.status));
  const key = { id: (i) => i.id, name: (i) => (i.name || '').toLowerCase(), rarity: (i) => i.rarity, status: (i) => i.status, price: (i) => Object.values(i.price || {})[0] || 0 }[S.sort];
  return list.sort((a, b) => (key(a) > key(b) ? 1 : key(a) < key(b) ? -1 : 0));
}
function renderRows() {
  const body = $('rows'); if (!body) return; body.replaceChildren();
  const list = visible();
  if (!list.length) body.append(h('tr', {}, h('td', { colspan: 7, class: 'muted' }, items().length ? 'No items match the filters.' : 'No data yet.')));
  for (const i of list) body.append(h('tr', { class: 'pick' + (S.sel === i.id ? ' sel' : ''), onclick: () => { S.sel = i.id; renderRows(); renderDetail(); } },
    h('td', {}, i.id), h('td', {}, i.name), h('td', {}, i.type), h('td', {}, i.rarity), h('td', {}, price(i.price)), h('td', {}, pill(i.status, statusClass(i.status))), h('td', { class: i.valid ? 'ok' : 'bad' }, i.valid ? 'yes' : 'no')));
}
function renderDetail() {
  const box = $('detail'); if (!box) return; box.replaceChildren();
  const i = items().find((x) => x.id === S.sel); if (!i) return;
  const view = h('div', { class: 'panel detail' });
  const left = h('div', {});
  if (i.preview) left.append(h('img', { src: '/api/admin/preview?id=' + encodeURIComponent(i.id), alt: i.name + ' preview' }));
  else left.append(h('p', { class: 'muted' }, i.valid ? 'No preview was generated for this item.' : 'No preview: the item is invalid.'));
  left.append(h('dl', { class: 'kv' }, h('dt', {}, 'Name'), h('dd', {}, i.name || '-'), h('dt', {}, 'Rarity'), h('dd', {}, i.rarity || '-'), h('dt', {}, 'Price'), h('dd', {}, price(i.price)),
    h('dt', {}, 'Tags'), h('dd', {}, (i.tags || []).join(', ') || '-'), h('dt', {}, 'Order'), h('dd', {}, String(i.order)), h('dt', {}, 'Path'), h('dd', {}, i.path),
    h('dt', {}, 'Size'), h('dd', {}, i.size + ' bytes'), h('dt', {}, 'SHA-256'), h('dd', {}, i.sha256), h('dt', {}, 'Published version'), h('dd', {}, i.published_version ?? 'not published'),
    h('dt', {}, 'Status'), h('dd', {}, i.status)));
  if (i.errors.length) left.append(h('ul', {}, i.errors.map((e) => h('li', { class: 'bad' }, e))));
  if (i.warnings && i.warnings.length) left.append(h('ul', {}, i.warnings.map((e) => h('li', { class: 'warn' }, e))));
  view.append(left, h('div', {}, h('h3', {}, 'Source JSON'), h('pre', {}, i.source || '(no source file)')));
  box.append(view);
}

// ---------------------------------------------------------------- publish
const STEP_LABELS = { 'Validate content': 'Validate', 'Check rollback': 'Verify rollback target', 'Publish release': 'Generate manifest, hash, sign, verify',
  'Commit and push release': 'Commit release', 'Update reports branch': 'Update admin reports', 'Wait for Netlify and verify live content': 'Verify deployment', 'Record deployment result': 'Record deployment result' };
function stepState(s) { if (s.status !== 'completed') return [s.status === 'in_progress' ? 'running' : 'queued', 'warn']; return s.conclusion === 'success' ? ['passed', 'ok'] : s.conclusion === 'skipped' ? ['skipped', 'muted'] : ['failed', 'bad']; }

function renderPublish() {
  const root = $('tab-publish'); root.replaceChildren();
  const pending = items().filter((i) => ['new', 'modified', 'withdrawn'].includes(i.status));
  const cat = S.data && S.data.catalog;
  const confirm = h('input', { type: 'checkbox', id: 'confirm' }); const ver = h('input', { id: 'ver', placeholder: 'content version (optional, e.g. 2.5.3)', size: 30 });
  const go = h('button', { class: 'primary', disabled: true, onclick: () => start({ action: 'publish', confirm: true, ...(ver.value.trim() ? { content_version: ver.value.trim() } : {}) }) }, 'Publish');
  confirm.addEventListener('change', () => { go.disabled = !confirm.checked || !!S.tracking; });
  root.append(h('h2', {}, 'Publish'),
    h('div', { class: 'panel' }, h('h3', {}, '1. Inspect changes'), pending.length ? h('table', {}, h('tbody', {}, pending.map((i) => h('tr', {}, h('td', {}, i.id), h('td', {}, pill(i.status, statusClass(i.status))), h('td', {}, i.name))))) : h('p', { class: 'muted' }, cat ? 'Nothing is waiting to be published (as of the last validation).' : 'No report yet.'),
      h('p', { class: 'muted' }, 'Items are edited in GitHub (content/items). Previews of every item are in the Content tab.')),
    h('div', { class: 'panel' }, h('h3', {}, '2. Validate'), h('div', { class: 'row' }, h('button', { disabled: !!S.tracking, onclick: () => start({ action: 'validate' }) }, 'Run validation'),
      h('span', { class: 'muted' }, 'Runs the game\'s own validator in GitHub Actions and refreshes the reports.'))),
    h('div', { class: 'panel' }, h('h3', {}, '3. Publish'), h('p', { class: 'muted' }, 'Generates the manifest, signs it when signing is enabled, commits it and waits for the live site to serve it. Publishing stops if validation fails.'),
      h('div', { class: 'row' }, h('label', {}, confirm, ' I reviewed the changes'), ver, go)),
    h('div', { class: 'panel', id: 'pipeline' }, h('h3', {}, 'Pipeline'), h('p', { class: S.msg ? S.msg[1] : 'muted' }, S.msg ? S.msg[0] : S.tracking ? 'Following the run...' : 'No run in progress.'), h('ol', { class: 'steps', id: 'steps' })),
    h('div', { class: 'panel' }, h('h3', {}, 'Recent workflow runs'), runsTable()));
  if (S.last) showRun(S.last);
}
function runsTable() {
  if (!S.runs.length) return h('p', { class: 'muted' }, 'No workflow runs yet.');
  return h('div', { class: 'scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Run', 'Workflow', 'Event', 'Status', 'Started', 'Link'].map((c) => h('th', {}, c)))),
    h('tbody', {}, S.runs.map((r) => h('tr', {}, h('td', {}, '#' + r.number), h('td', {}, r.workflow), h('td', {}, r.event), h('td', { class: r.conclusion === 'success' ? 'ok' : r.conclusion ? 'bad' : 'warn' }, r.conclusion || r.status), h('td', {}, when(r.created_at)), h('td', {}, h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer' }, 'open')))))));
}
async function start(body) {
  if (S.tracking) return;
  const requestedAt = Date.now();
  try {
    const res = await api('/api/admin/dispatch', { method: 'POST', body });
    S.tracking = { workflow: res.workflow, since: requestedAt - 10000 };
    S.last = null; renderPublish(); setMsg('Requested. Waiting for GitHub to start the run (this is not a result).');
    await follow();
  } catch (e) { setMsg('Request failed: ' + e.message, 'bad'); S.tracking = null; }
}
function setMsg(text, cls = 'muted') { S.msg = [text, cls]; const p = document.querySelector('#pipeline p'); if (p) { p.textContent = text; p.className = cls; } }
async function follow() {
  const t = S.tracking; const deadline = Date.now() + 30 * 60_000; let runId = null;
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, runId ? 8000 : 4000));
    try {
      if (!runId) {
        const { runs } = await api('/api/admin/runs');
        const r = runs.find((x) => x.workflow === t.workflow && Date.parse(x.created_at) >= t.since); if (!r) continue; runId = r.id;
      }
      const info = await api('/api/admin/runs?run_id=' + runId); S.last = info; showRun(info);
      if (info.run.status === 'completed') {
        setMsg(info.run.conclusion === 'success' ? 'Run completed successfully.' : 'Run finished with result: ' + info.run.conclusion + '. Nothing was reported as published.', info.run.conclusion === 'success' ? 'ok' : 'bad');
        S.tracking = null; await refresh(); return;
      }
    } catch (e) { setMsg('Could not read the run status: ' + e.message, 'bad'); }
  }
  setMsg('Stopped waiting after 30 minutes. Check the run on GitHub; the real status is shown there.', 'warn'); S.tracking = null;
}
function showRun(info) {
  const ol = $('steps'); if (!ol) return; ol.replaceChildren();
  for (const job of info.jobs) for (const s of job.steps) {
    if (!STEP_LABELS[s.name]) continue; const [txt, cls] = stepState(s);
    ol.append(h('li', {}, h('span', {}, STEP_LABELS[s.name]), h('span', { class: cls }, txt)));
  }
  if (!ol.children.length) ol.append(h('li', { class: 'muted' }, 'Waiting for the first step...'));
}

// ---------------------------------------------------------------- releases & rollback
function renderReleases() {
  const root = $('tab-releases'); root.replaceChildren(); root.append(h('h2', {}, 'Release history'));
  const hist = S.data && S.data.history;
  if (!hist || !hist.releases.length) { root.append(h('p', { class: 'muted' }, 'No releases yet.')); return; }
  const rows = [...hist.releases].reverse().map((r) => h('tr', {}, h('td', {}, r.release_id + (r.release_id === hist.current ? ' (current)' : '')), h('td', {}, r.type + (r.rollback_of ? ' of ' + r.rollback_of : '')), h('td', {}, r.content_version),
    h('td', {}, r.compatible_game_versions), h('td', {}, when(r.created_at)), h('td', {}, `${r.items_enabled}/${r.items_total}`), h('td', {}, r.publisher || '-'), h('td', { class: r.validation.status === 'passed' ? 'ok' : 'bad' }, r.validation.status),
    h('td', {}, r.signature.status), h('td', { class: r.deployment.status === 'verified' ? 'ok' : r.deployment.status === 'failed' ? 'bad' : 'warn' }, r.deployment.status),
    h('td', {}, r.release_id === hist.current ? '' : h('button', { class: 'danger', disabled: !!S.tracking, onclick: () => rollback(r) }, 'Roll back to this'))));
  root.append(h('div', { class: 'panel scroll' }, h('table', {}, h('thead', {}, h('tr', {}, ['Release', 'Type', 'Content version', 'Game versions', 'Date', 'Items', 'Publisher', 'Validation', 'Signature', 'Deployment', ''].map((c) => h('th', {}, c)))), h('tbody', {}, rows))),
    h('p', { class: 'muted' }, 'Rollback creates a new release from the old snapshot. The workflow first verifies the old manifest, its files and compatibility, and refuses if anything is missing. History is never rewritten.'));
}
async function rollback(r) {
  if (!window.confirm(`Create a new release that restores ${r.release_id} (content ${r.content_version})?`)) return;
  document.querySelector('[data-tab=publish]').click(); await start({ action: 'rollback', confirm: true, release_id: r.release_id });
}
boot().catch((e) => { $('login-view').hidden = false; $('login-msg').textContent = e.message; });
