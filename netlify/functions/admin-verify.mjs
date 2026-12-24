// Live deployment verification for the admin dashboard. Compares the live site (manifest, signature and every enabled item)
// with the current release recorded in the reports branch. Read-only; uses the same server-side GitHub token as the
// other admin endpoints and never trusts the browser's point of view.
import { createHash, createPublicKey, verify as cryptoVerify } from 'node:crypto';
import { requireAdmin } from '../lib/auth.mjs';
import { error, json, methodNotAllowed } from '../lib/http.mjs';
import { ghConfig, getFileText } from '../lib/github.mjs';

export const config = { path: '/api/admin/verify' };

const DER_ED25519_SPKI = Buffer.from('302a300506032b6570032100', 'hex');
const sha256 = (buf) => createHash('sha256').update(buf).digest('hex');

export function decodeSignature(blob) {
  if (!Buffer.isBuffer(blob) && !(blob instanceof Uint8Array)) return null;
  const raw = Buffer.from(blob);
  if (raw.length === 64) return raw;
  const text = raw.toString('utf8').trim();
  if (/^[0-9a-fA-F]{128}$/.test(text)) return Buffer.from(text, 'hex');
  if (/^[A-Za-z0-9+/]{86}==$/.test(text)) { const out = Buffer.from(text, 'base64'); return out.length === 64 ? out : null; }
  return null;
}

export function verifyEd25519(manifestBytes, signature, publicKeyHex) {
  try {
    const key = createPublicKey({ key: Buffer.concat([DER_ED25519_SPKI, Buffer.from(publicKeyHex, 'hex')]), format: 'der', type: 'spki' });
    return cryptoVerify(null, manifestBytes, key, signature);
  } catch { return false; }
}

async function getLive(fetchImpl, url, as = 'bytes') {
  const res = await fetchImpl(url, { headers: { 'user-agent': 'HappyBird-ContentServer-Verify/1.0', 'accept-encoding': 'identity' }, signal: AbortSignal.timeout(8000) });
  if (!res.ok) throw Object.assign(new Error(`HTTP ${res.status} for ${url}`), { live: true });
  const ctype = (res.headers.get('content-type') || '').toLowerCase();
  if (ctype.includes('html')) throw Object.assign(new Error(`HTML received for ${url}`), { live: true });
  if (as === 'json') return res.json();
  return Buffer.from(await res.arrayBuffer());
}

export async function checkLive(cfg, origin, deps = {}) {
  const f = deps.fetchImpl;
  const live = deps.liveFetchImpl || fetch;
  const checks = [];
  const add = (name, ok, detail) => { checks.push({ name, ok: !!ok, detail: detail || '' }); return ok; };
  const historyRes = await getFileText(cfg, 'history.json', cfg.reportsBranch, f);
  if (!historyRes) return json(200, { ok: false, checks, errors: ['no release history exists yet (publish a release first)'] });
  const history = JSON.parse(await historyRes.text());
  const current = (history.releases || []).find((r) => r.release_id === history.current);
  if (!current) return json(200, { ok: false, checks, errors: ['no current release is recorded in history.json'] });
  const base = `${origin.replace(/\/+$/, '')}/content/`;
  let manifestBytes;
  try {
    manifestBytes = await getLive(live, base + 'manifest.json');
  } catch (e) {
    add('Manifest reachable', false, e.message);
    return json(200, { ok: false, release_id: current.release_id, checks, errors: [e.message] });
  }
  const liveSha = sha256(manifestBytes);
  add('Live manifest matches release ' + current.release_id, liveSha === current.manifest_sha256,
    liveSha === current.manifest_sha256 ? `SHA-256 ${liveSha}` : `live ${liveSha}, expected ${current.manifest_sha256}`);
  let manifest = null;
  try {
    manifest = JSON.parse(manifestBytes.toString('utf8'));
    add('Manifest is valid JSON', true, `content_version ${manifest.content_version}`);
    add('Content version matches the release', manifest.content_version === current.content_version,
      `live ${manifest.content_version}, release ${current.content_version}`);
  } catch (e) {
    add('Manifest is valid JSON', false, e.message);
    return json(200, { ok: false, release_id: current.release_id, checks, errors: ['manifest is not valid JSON'] });
  }
  let configuredKey = '';
  try {
    const status = await getLive(live, `${origin.replace(/\/+$/, '')}/data/status.json`, 'json');
    configuredKey = (status && status.signing && status.signing.configured_public_key) || '';
  } catch { /* optional */ }
  const signingRequired = !!configuredKey || (current.signature && current.signature.status === 'signed');
  if (signingRequired) {
    try {
      const sigBlob = await getLive(live, base + 'signatures/manifest.sig');
      const sig = decodeSignature(sigBlob);
      const good = !!configuredKey && !!sig && verifyEd25519(manifestBytes, sig, configuredKey);
      add('Ed25519 signature verifies', good, good ? 'signature matches the configured public key' : (sig ? 'signature is invalid or the public key is missing' : 'signature is malformed'));
    } catch (e) {
      add('Ed25519 signature verifies', false, e.message);
    }
  } else {
    add('Signature', true, 'unsigned release (signing is not configured)');
  }
  const entries = Array.isArray(manifest.content) ? manifest.content : [];
  let checked = 0;
  for (const entry of entries) {
    if (entry.enabled === false) continue;
    checked += 1;
    try {
      const raw = await getLive(live, base + entry.file);
      const ok = raw.length === entry.size && sha256(raw) === entry.sha256;
      let parsedOk = true;
      try { parsedOk = JSON.parse(raw.toString('utf8')).id === entry.id; } catch { parsedOk = false; }
      add(`Item ${entry.id}`, ok && parsedOk, ok && parsedOk ? `${raw.length} bytes, SHA-256 matches, id matches` : 'file differs from the manifest or is not valid JSON');
    } catch (e) {
      add(`Item ${entry.id}`, false, e.message);
    }
  }
  const errors = checks.filter((c) => !c.ok).map((c) => `${c.name}: ${c.detail}`);
  return json(200, { ok: checks.length > 0 && errors.length === 0, release_id: current.release_id,
    expected: { manifest_sha256: current.manifest_sha256, content_version: current.content_version },
    live: { manifest_sha256: liveSha, content_version: manifest.content_version, entries_checked: checked },
    checks, errors, checked_at: new Date().toISOString() });
}

export default async (req, _ctx, deps = {}) => {
  if (req.method !== 'GET') return methodNotAllowed('GET');
  const auth = requireAdmin(req);
  if (auth.response) return auth.response;
  const cfg = ghConfig();
  if (!cfg.ready) return error(503, 'GitHub is not configured (GITHUB_REPO / GITHUB_TOKEN)');
  const origin = process.env.SITE_ORIGIN || '';
  if (!/^https:\/\/[a-z0-9.-]+(:\d+)?$/i.test(origin)) return error(503, 'SITE_ORIGIN is not configured as an https origin');
  try {
    return await checkLive(cfg, origin, deps);
  } catch (e) {
    return error(e.status || 502, e.message || 'GitHub request failed');
  }
};
