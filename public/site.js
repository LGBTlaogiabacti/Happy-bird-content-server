// Public site: renders ONLY real published data (public/data/*.json written by the release pipeline). All text goes through
// textContent, so nothing from the data files can inject markup.
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
const fact = (dl, label, value) => { const d = el('div'); d.append(el('dt', '', label), el('dd', '', value)); dl.append(d); };
const price = (p) => Object.entries(p || {}).map(([k, v]) => `${v.toLocaleString()} ${k}`).join(' / ');
const fetchJson = async (u) => { const r = await fetch(u, { cache: 'no-cache' }); if (!r.ok) throw new Error(`${u}: HTTP ${r.status}`); return r.json(); };

function card(item) {
  const c = el('article', 'card');
  if (item.preview) { const i = el('img'); i.src = '/' + item.preview; i.alt = `${item.name} preview`; i.loading = 'lazy'; c.append(i); }
  const b = el('div', 'body');
  b.append(el('h3', '', item.name), el('div', 'meta'));
  const meta = b.lastChild; const r = el('span', 'rarity ' + item.rarity, item.rarity); meta.append(r, document.createTextNode(` · ${price(item.price)} · v${item.version}`));
  if (item.description) b.append(el('p', 'meta', item.description));
  for (const t of item.tags || []) b.append(el('span', 'tag', t));
  c.append(b); return c;
}
function fill(gridId, countId, items, empty) {
  const g = $(gridId); $(countId).textContent = `(${items.length})`;
  if (!items.length) g.append(el('p', 'empty', empty)); else items.forEach((i) => g.append(card(i)));
}
async function sha256(buf) { return [...new Uint8Array(await crypto.subtle.digest('SHA-256', buf))].map((b) => b.toString(16).padStart(2, '0')).join(''); }

async function main() {
  const [status, catalog] = await Promise.all([fetchJson('/data/status.json'), fetchJson('/data/catalog.json')]);
  const rel = status.current_release;
  const base = location.origin + status.channel.path;
  const facts = $('facts');
  fact(facts, 'Content URL (base_url)', base);
  fact(facts, 'Supported game versions', status.channel.game_versions + ' (verified against ' + status.verified_against_game + ')');
  fact(facts, 'Latest content release', rel ? `${rel.release_id} · content ${rel.content_version}` : 'none yet');
  fact(facts, 'Skins available', `${status.counts.enabled} (${status.counts.bird_skin} bird, ${status.counts.pipe_skin} pipe)`);
  fill('birds-grid', 'bird-count', catalog.items.filter((i) => i.type === 'bird_skin'), 'No bird skins are published yet.');
  fill('pipes-grid', 'pipe-count', catalog.items.filter((i) => i.type === 'pipe_skin'), 'No pipe skins are published yet.');
  const mf = $('manifest-facts');
  fact(mf, 'Manifest', location.origin + status.manifest_path);
  fact(mf, 'Content version', rel ? rel.content_version : '-');
  fact(mf, 'Manifest SHA-256', rel ? rel.manifest_sha256 : '-');
  fact(mf, 'Signature', status.signing.status === 'signed' ? 'Ed25519 signed' : 'unsigned (SHA-256 integrity only)');
  fact(mf, 'Published', rel ? rel.created_at : '-');

  const list = $('status-list');
  const row = (label, cls, text) => { const li = el('li'); li.append(el('span', '', label), el('span', cls, text)); list.append(li); };
  row('Release metadata', 'ok', 'loaded');
  if (!rel) row('Manifest', 'warn', 'no release published');
  else {
    try {
      const r = await fetch(status.manifest_path, { cache: 'no-cache' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const live = await sha256(await r.arrayBuffer());
      live === rel.manifest_sha256 ? row('Live manifest matches the latest release', 'ok', 'yes') : row('Live manifest matches the latest release', 'warn', 'no (deployment in progress or stale)');
    } catch (e) { row('Live manifest', 'bad', 'unreachable: ' + e.message); }
    const d = rel.deployment.status;
    row('Last deployment check by the pipeline', d === 'verified' ? 'ok' : d === 'failed' ? 'bad' : 'warn', d);
  }
  const tb = document.querySelector('#release-table tbody');
  for (const r of status.recent_releases) {
    const tr = el('tr');
    [r.release_id, r.type, r.content_version, r.created_at.slice(0, 10), `${r.items_enabled}/${r.items_total}`, r.signature.status, r.deployment.status].forEach((v) => tr.append(el('td', '', v)));
    tb.append(tr);
  }
  $('generated').textContent = `Data generated ${status.generated_at}`;
}
main().catch((e) => { const p = el('p', 'bad', 'Could not load server data: ' + e.message); document.querySelector('main').prepend(p); });
