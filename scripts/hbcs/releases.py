"""Release engine: validate -> build manifest (game's builder) -> optionally sign -> verify -> snapshot -> history.

A release is immutable once recorded: releases/<id>/ holds the manifest, signature and every item file as published.
Rollback never rewrites history: it restores an old snapshot into the SOURCE tree and runs the normal publish pipeline,
producing a NEW release whose item versions are higher than anything published before (the game never downgrades).
"""
import datetime
import json
import os
import shutil
import tempfile

from . import GAME_VERSION, game, signing
from .content import scan_source, sha256_hex
from .project import KIND_DIR, KINDS, Project, ProjectError, dumps, read_json, write_bytes_atomic
from .verify import verify_local


class PublishError(Exception):
    def __init__(self, message, details=None):
        Exception.__init__(self, message)
        self.details = list(details or [])


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def bump_patch(version):
    parts = [int(p) for p in version.split('.')]
    parts[-1] += 1
    return '.'.join(str(p) for p in parts)


def serialize_manifest(manifest):
    """Exactly how the game's publisher tool writes manifest.json."""
    return (json.dumps(manifest, indent=4) + '\n').encode('utf-8')


def _entries(manifest_bytes):
    if not manifest_bytes:
        return {}
    data = json.loads(manifest_bytes.decode('utf-8'))
    return {e['id']: e for e in data.get('content', [])}


def _copy_tree(src, dst):
    if os.path.isdir(src):
        shutil.copytree(src, dst)
    else:
        os.makedirs(dst)


def release_dir(project, release_id):
    return os.path.join(project.releases, release_id)


def _signing_plan(project, key, key_file, require_signing):
    cfg = project.server_config()['signing']
    enabled = cfg.get('enabled', False) if require_signing is None else require_signing
    private = signing.load_private_key(key, key_file) if enabled or key or key_file else None
    if not enabled:
        return False, None, ''
    if private is None:
        raise PublishError('signing is enabled in config/server.json but no private key was provided '
                           '(set the CONTENT_SIGNING_KEY secret or pass --key-file)')
    derived = signing.public_key_hex(private)
    configured = (cfg.get('public_key') or '').lower()
    if configured and configured != derived:
        raise PublishError('the private key does not match "signing.public_key" in config/server.json '
                           '(published content would be rejected by games configured with the configured key)')
    return True, private, derived


def build_release(project=None, content_version=None, release_type='publish', rollback_of=None, publisher='',
                  source_commit='', now=None, force=False, key=None, key_file=None, require_signing=None, dry_run=False):
    """Returns {'status': 'published'|'unchanged', ...}. Raises PublishError; on failure NOTHING is written."""
    project = project or Project()
    now = now or utc_now()
    channel = project.active_channel()
    out_dir = project.channel_dir(channel)
    scan = scan_source(project)
    if not scan.ok:
        raise PublishError('validation failed; nothing was published', scan.errors)
    signed, private, public_hex = _signing_plan(project, key, key_file, require_signing)

    prev_path = os.path.join(out_dir, 'manifest.json')
    prev_bytes = open(prev_path, 'rb').read() if os.path.isfile(prev_path) else None
    prev = _entries(prev_bytes)
    prev_version = json.loads(prev_bytes.decode('utf-8'))['content_version'] if prev_bytes else None
    if content_version is None:
        content_version = bump_patch(prev_version) if prev_version else '2.5.0'
    if not game.is_valid_version(content_version):
        raise PublishError('content_version %r is not a dotted number such as 2.5.3' % (content_version,))
    if prev_version and game.compare_versions(content_version, prev_version) <= 0:
        raise PublishError('content_version %s must be higher than the published %s' % (content_version, prev_version))

    disabled = set(project.disabled_ids())
    source_ids = set(i['id'] for i in scan.publishable)
    enable = set(i for i, e in prev.items() if e.get('enabled') is False and i not in disabled and i in source_ids)
    with tempfile.TemporaryDirectory() as tmp:
        stage = os.path.join(tmp, 'content')
        for rec in scan.publishable:
            dest = os.path.join(stage, 'items', KIND_DIR[rec['type']], rec['id'] + '.json')
            write_bytes_atomic(dest, rec['raw'])
        if prev_bytes:
            write_bytes_atomic(os.path.join(stage, 'manifest.json'), prev_bytes)
        manifest, problems = game.builder().build(stage, content_version, channel['minimum_game_version'], disabled, enable)
    if problems:
        raise PublishError('the game\'s manifest builder rejected the content', problems)
    manifest['last_updated'] = now.strftime('%Y-%m-%d')
    new_bytes = serialize_manifest(manifest)
    new_entries = _entries(new_bytes)

    changes = {'added': sorted(i for i in new_entries if i not in prev),
               'updated': sorted(i for i in new_entries if i in prev and new_entries[i]['sha256'] != prev[i]['sha256']),
               'withdrawn': sorted(i for i, e in new_entries.items() if not e['enabled'] and (i not in prev or prev[i].get('enabled'))),
               'reactivated': sorted(i for i, e in new_entries.items() if e['enabled'] and i in prev and not prev[i].get('enabled'))}
    if not force and prev and new_entries == prev and not any(changes.values()):
        return {'status': 'unchanged', 'content_version': prev_version, 'message': 'nothing changed since the current release'}
    if not prev and not new_entries and not force:
        return {'status': 'unchanged', 'content_version': None, 'message': 'there is no content to publish'}

    if dry_run:
        return {'status': 'dry-run', 'content_version': content_version, 'changes': changes, 'manifest': manifest,
                'would_sign': signed, 'items': len(new_entries)}
    history = project.history()
    release_id = 'r%04d' % (len(history['releases']) + 1)
    work = out_dir + '.new'
    if os.path.exists(work):
        shutil.rmtree(work)
    try:
        _copy_tree(out_dir, work)
        for rec in scan.publishable:
            write_bytes_atomic(os.path.join(work, 'items', KIND_DIR[rec['type']], rec['id'] + '.json'), rec['raw'])
        write_bytes_atomic(os.path.join(work, 'manifest.json'), new_bytes)
        sig_path = os.path.join(work, 'signatures', 'manifest.sig')
        if signed:
            write_bytes_atomic(sig_path, signing.sign(new_bytes, private))
        elif os.path.exists(sig_path):
            os.remove(sig_path)                                         # never leave a stale signature next to a new manifest
        cat = os.path.join(project.metadata, 'categories.json')
        if os.path.isfile(cat):
            os.makedirs(os.path.join(work, 'metadata'), exist_ok=True)
            shutil.copyfile(cat, os.path.join(work, 'metadata', 'categories.json'))
        report = verify_local(work, public_key_hex=public_hex if signed else '', require_signature=signed)
        if not report.ok:
            raise PublishError('verification of the generated output failed; nothing was published', report.errors)
        backup = out_dir + '.old'
        if os.path.exists(backup):
            shutil.rmtree(backup)
        if os.path.isdir(out_dir):
            os.replace(out_dir, backup)
        os.replace(work, out_dir)
        if os.path.isdir(backup):
            shutil.rmtree(backup)
    finally:
        if os.path.exists(work):
            shutil.rmtree(work, ignore_errors=True)

    enabled_n = sum(1 for e in new_entries.values() if e['enabled'])
    record = {'release_id': release_id, 'type': release_type, 'rollback_of': rollback_of, 'content_version': content_version,
              'manifest_version': 1, 'manifest_sha256': sha256_hex(new_bytes), 'created_at': now.isoformat().replace('+00:00', 'Z'),
              'source_commit': source_commit, 'publisher': publisher, 'items_total': len(new_entries),
              'items_enabled': enabled_n, 'items_withdrawn': len(new_entries) - enabled_n,
              'channel': channel['id'], 'compatible_game_versions': channel['game_versions'],
              'minimum_game_version': channel['minimum_game_version'],
              'validation': {'status': 'passed', 'publishable_items': len(scan.publishable), 'warnings': len(scan.warnings)},
              'signature': {'status': 'signed' if signed else 'unsigned',
                            'public_key_fingerprint': signing.fingerprint(public_hex) if signed else ''},
              'deployment': {'status': 'pending', 'checked_at': None, 'detail': ''}, 'changes': changes}
    snap = release_dir(project, release_id)
    for e in new_entries.values():
        src = os.path.join(out_dir, *e['file'].split('/'))
        if os.path.isfile(src):
            dest = os.path.join(snap, *e['file'].split('/'))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copyfile(src, dest)
    write_bytes_atomic(os.path.join(snap, 'manifest.json'), new_bytes)
    if signed:
        shutil.copyfile(os.path.join(out_dir, 'signatures', 'manifest.sig'), os.path.join(snap, 'manifest.sig'))
    history['releases'].append(record)
    history['current'] = release_id
    write_bytes_atomic(project.history_file, dumps(history))
    return {'status': 'published', 'release': record, 'verification': report.to_dict()}


# -- deployment status --------------------------------------------------------------------------------------
def mark_deployment(project, release_id, status, detail='', now=None):
    if status not in ('verified', 'failed', 'pending', 'unverified'):
        raise ProjectError('bad deployment status')
    history = project.history()
    for rec in history['releases']:
        if rec['release_id'] == release_id:
            rec['deployment'] = {'status': status, 'checked_at': (now or utc_now()).isoformat().replace('+00:00', 'Z'),
                                 'detail': detail[:500]}
            write_bytes_atomic(project.history_file, dumps(history))
            return rec
    raise ProjectError('unknown release %s' % release_id)


# -- rollback -----------------------------------------------------------------------------------------------
def check_rollback(project, release_id):
    """Everything that must be true before restoring `release_id`. Returns (target_record, snapshot, problems)."""
    history = project.history()
    target = next((r for r in history['releases'] if r['release_id'] == release_id), None)
    problems = []
    if target is None:
        return None, None, ['unknown release %s' % release_id]
    if history.get('current') == release_id:
        problems.append('%s is already the current release' % release_id)
    snap = release_dir(project, release_id)
    mpath = os.path.join(snap, 'manifest.json')
    if not os.path.isfile(mpath):
        return target, None, problems + ['the snapshot of %s has no manifest.json' % release_id]
    raw = open(mpath, 'rb').read()
    if sha256_hex(raw) != target['manifest_sha256']:
        problems.append('the snapshot manifest does not match the recorded SHA-256 (history was tampered with or damaged)')
    try:
        manifest = game.parse_manifest(raw, GAME_VERSION)
    except Exception as error:
        return target, None, problems + ['the game would reject the old manifest: %s' % game.error_text(error)]
    if game.compare_versions(manifest.minimum_game_version, project.active_channel()['minimum_game_version']) > 0:
        problems.append('the old manifest needs game %s, newer than this channel supports' % manifest.minimum_game_version)
    files = {}
    for e in manifest.entries:
        path = os.path.join(snap, *e.file.split('/'))
        if not os.path.isfile(path):
            if e.enabled:
                problems.append('%s: item file %s referenced by the old manifest no longer exists' % (e.id, e.file))
            continue
        data = open(path, 'rb').read()
        if sha256_hex(data) != e.sha256 or len(data) != e.size:
            problems.append('%s: snapshot file does not match its manifest entry' % e.id)
            continue
        try:
            game.validate_item_bytes(data, e.id, e.type, e.version)
        except Exception as error:
            problems.append('%s: rejected by the current game validator: %s' % (e.id, game.error_text(error)))
            continue
        files[e.id] = (e, data)
    return target, {'manifest': manifest, 'files': files}, problems


def rollback(project=None, release_id=None, **kwargs):
    """Restore an earlier release as a NEW release. Source tree is restored on any failure."""
    project = project or Project()
    target, snap, problems = check_rollback(project, release_id)
    if problems:
        raise PublishError('rollback refused', problems)
    backup = tempfile.mkdtemp(prefix='hbcs-rollback-')
    try:
        shutil.copytree(project.content, os.path.join(backup, 'content'))
        manifest, files = snap['manifest'], snap['files']
        in_snapshot = set(e.id for e in manifest.entries)
        for kind, dirname in KINDS:                                    # items that did not exist then: park them as drafts
            folder = os.path.join(project.items, dirname)
            for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
                if name.endswith('.json') and name[:-5] not in in_snapshot:
                    dest = os.path.join(project.drafts, dirname, name)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    os.replace(os.path.join(folder, name), dest)
        for item_id, (e, data) in files.items():
            dest = os.path.join(project.items, KIND_DIR[e.type], item_id + '.json')
            write_bytes_atomic(dest, data)
            draft = os.path.join(project.drafts, KIND_DIR[e.type], item_id + '.json')
            if os.path.exists(draft):
                os.remove(draft)
        write_bytes_atomic(project.disabled_file, dumps({'disabled': sorted(e.id for e in manifest.entries if not e.enabled)}))
        result = build_release(project, release_type='rollback', rollback_of=release_id, force=True, **kwargs)
        return result
    except BaseException:
        shutil.rmtree(project.content)
        shutil.copytree(os.path.join(backup, 'content'), project.content)
        raise
    finally:
        shutil.rmtree(backup, ignore_errors=True)
