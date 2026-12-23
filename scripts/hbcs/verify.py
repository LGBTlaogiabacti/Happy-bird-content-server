"""Verify a published content folder (local) or a live site (remote) the way the game would consume it."""
import os
import urllib.error
import urllib.parse
import urllib.request

from . import GAME_VERSION, game
from .content import sha256_hex

ALLOWED_TOP = ('manifest.json', 'items', 'signatures', 'metadata')


class Report(object):
    def __init__(self):
        self.errors, self.warnings, self.info = [], [], {}

    @property
    def ok(self):
        return not self.errors

    def to_dict(self):
        return {'ok': self.ok, 'errors': self.errors, 'warnings': self.warnings, 'info': self.info}


def _check_entries(report, manifest, read_file, game_version):
    enabled = disabled = 0
    for e in manifest.entries:
        if e.id in manifest.skipped and manifest.skipped[e.id] == 'disabled':
            disabled += 1
        elif e.id in manifest.skipped:
            report.warnings.append('%s: skipped by game %s (%s)' % (e.id, game_version, manifest.skipped[e.id]))
            continue
        else:
            enabled += 1
        raw = read_file(e.file)
        if raw is None:
            (report.warnings if e.enabled is False else report.errors).append(
                '%s: file %s is %s' % (e.id, e.file, 'missing (withdrawn entry)' if e.enabled is False else 'missing'))
            continue
        if len(raw) != e.size:
            report.errors.append('%s: size is %d, manifest says %d' % (e.id, len(raw), e.size))
        if sha256_hex(raw) != e.sha256:
            report.errors.append('%s: SHA-256 does not match the manifest' % e.id)
            continue
        if e.enabled:
            try:
                game.validate_item_bytes(raw, e.id, e.type, e.version)
            except Exception as error:
                report.errors.append('%s: rejected by the game validator: %s' % (e.id, game.error_text(error)))
    report.info.update(entries=len(manifest.entries), enabled=enabled, disabled=disabled)


def _check_signature(report, manifest_bytes, sig, public_key_hex, require):
    if public_key_hex:
        if sig is None:
            report.errors.append('a public key is configured but signatures/manifest.sig is missing (the game would reject it)')
            report.info['signature'] = 'missing'
            return
        ok, reason = game.verify_signature(manifest_bytes, sig, public_key_hex)
        report.info['signature'] = 'verified' if ok else 'invalid'
        if not ok:
            report.errors.append('signature check failed: %s' % reason)
    elif require:
        report.errors.append('a signature is required but no public key is configured')
        report.info['signature'] = 'unverifiable'
    else:
        report.info['signature'] = 'unsigned' if sig is None else 'present-unchecked'
        if sig is not None:
            report.warnings.append('a signature file exists but no public key was given, so it was not checked')


def verify_local(content_dir, public_key_hex='', require_signature=False, game_version=GAME_VERSION):
    report = Report()
    mpath = os.path.join(content_dir, 'manifest.json')
    if not os.path.isfile(mpath):
        report.errors.append('manifest.json is missing')
        return report
    with open(mpath, 'rb') as handle:
        raw = handle.read()
    report.info['manifest_sha256'] = sha256_hex(raw)
    report.info['manifest_bytes'] = len(raw)
    try:
        manifest = game.parse_manifest(raw, game_version)
    except Exception as error:
        report.errors.append('the game would reject manifest.json: %s' % game.error_text(error))
        return report
    report.info['content_version'] = manifest.content_version

    def read(rel):
        path = os.path.join(content_dir, *rel.split('/'))
        if not os.path.isfile(path):
            return None
        with open(path, 'rb') as handle:
            return handle.read()
    _check_entries(report, manifest, read, game_version)
    spath = os.path.join(content_dir, 'signatures', 'manifest.sig')
    sig = read('signatures/manifest.sig')
    _check_signature(report, raw, sig, public_key_hex, require_signature)
    referenced = set(e.file for e in manifest.entries)
    for base, dirs, files in os.walk(content_dir):
        rel_base = os.path.relpath(base, content_dir).replace(os.sep, '/')
        if rel_base == '.':
            for d in dirs:
                if d not in ALLOWED_TOP:
                    report.errors.append('unexpected folder %s/' % d)
        for name in files:
            rel = name if rel_base == '.' else '%s/%s' % (rel_base, name)
            if rel in ('manifest.json', 'signatures/manifest.sig') or rel.startswith('metadata/') and name.endswith('.json'):
                continue
            if rel.startswith('items/') and name.endswith('.json'):
                if rel not in referenced:
                    report.warnings.append('%s is published but not referenced by the manifest' % rel)
                continue
            report.errors.append('file type or location not allowed in the content folder: %s' % rel)
    return report


class _SameOrigin(urllib.request.HTTPRedirectHandler):
    """Like the game: follow redirects only inside the same origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl)[:2] != urllib.parse.urlsplit(req.full_url)[:2]:
            raise urllib.error.HTTPError(newurl, code, 'redirect to another origin refused', headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def default_fetch(url, timeout=20, context=None):
    req = urllib.request.Request(url, headers={'User-Agent': 'HappyBird-ContentServer-Verify/1.0', 'Accept-Encoding': 'identity'})
    opener = urllib.request.build_opener(_SameOrigin, urllib.request.HTTPSHandler(context=context))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, dict((k.lower(), v) for k, v in resp.getheaders()), resp.read(2 * 1024 * 1024)
    except urllib.error.HTTPError as error:
        return error.code, dict((k.lower(), v) for k, v in error.headers.items()), b''


def verify_remote(base_url, expected_manifest_sha=None, public_key_hex='', require_signature=False,
                  game_version=GAME_VERSION, fetch=default_fetch, allow_http=False):
    """Download the manifest, signature and every enabled item from `base_url` and check them like the game does."""
    report = Report()
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme != 'https' and not (allow_http and parts.scheme == 'http'):
        report.errors.append('base URL must be https')
        return report
    if not base_url.endswith('/'):
        base_url += '/'

    def get(rel):
        status, headers, body = fetch(base_url + rel)
        return status, headers, body
    status, headers, raw = get('manifest.json')
    if status != 200:
        report.errors.append('manifest.json returned HTTP %s' % status)
        return report
    if 'html' in headers.get('content-type', '').lower():
        report.errors.append('manifest.json is served as HTML')
    cache = headers.get('cache-control', '')
    report.info['manifest_cache_control'] = cache
    if 'immutable' in cache or 'max-age=31536000' in cache:
        report.errors.append('manifest.json must not be cached indefinitely (Cache-Control: %s)' % cache)
    report.info['manifest_sha256'] = sha256_hex(raw)
    if expected_manifest_sha and sha256_hex(raw) != expected_manifest_sha:
        report.errors.append('the live manifest is not the expected release (deployment not live yet, or stale)')
    try:
        manifest = game.parse_manifest(raw, game_version)
    except Exception as error:
        report.errors.append('the game would reject the live manifest: %s' % game.error_text(error))
        return report
    report.info['content_version'] = manifest.content_version

    def read(rel):
        st, hd, body = get(rel)
        if st == 404:
            return None
        if st != 200:
            report.errors.append('%s returned HTTP %s' % (rel, st))
            return None
        if 'html' in hd.get('content-type', '').lower():
            report.errors.append('%s is served as HTML' % rel)
            return None
        return body
    _check_entries(report, manifest, read, game_version)
    sig = read('signatures/manifest.sig') if (public_key_hex or require_signature) else None
    _check_signature(report, raw, sig, public_key_hex, require_signature)
    return report
