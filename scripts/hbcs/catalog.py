"""Derived, read-only data: public catalog/status for the public site and the full catalog for the admin dashboard."""
import json
import os
import shutil

from . import GAME_VERSION
from .content import scan_source
from .project import KIND_DIR, Project, dumps, read_json, write_bytes_atomic
from .releases import utc_now


def _published(project):
    out = project.channel_dir()
    path = os.path.join(out, 'manifest.json')
    if not os.path.isfile(path):
        return None, {}
    raw = open(path, 'rb').read()
    data = json.loads(raw.decode('utf-8'))
    return data, {e['id']: e for e in data.get('content', [])}


def _rm_missing(folder, keep):
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if name not in keep and name.endswith('.png'):
                os.remove(os.path.join(folder, name))


def refresh_outputs(project=None, with_previews=True, now=None):
    project = project or Project()
    now = now or utc_now()
    scan = scan_source(project)
    manifest, entries = _published(project)
    history = project.history()
    disabled = set(project.disabled_ids())
    pub_prev = os.path.join(project.public, 'previews')
    rep_prev = os.path.join(project.reports, 'previews')

    def location(item_id):
        e = entries.get(item_id)
        return pub_prev if e and e.get('enabled') else rep_prev

    failures = {}
    if with_previews:
        jobs = []
        for rec in scan.items:
            if rec['valid']:
                base = location(rec['id'])
                jobs.append((rec['id'], rec['type'], rec['raw'], os.path.join(base, rec['id'] + '.png'),
                             os.path.join(base, rec['id'] + '.icon.png')))
        try:
            from .previews import render_all
            failures = render_all(jobs)
        except Exception as error:                        # e.g. pygame not installed: the release itself must not fail
            failures = {'*': 'previews skipped: %s' % error}
    keep_pub = set()
    keep_rep = set()
    for rec in scan.items:
        target = keep_pub if location(rec['id']) == pub_prev else keep_rep
        target.update((rec['id'] + '.png', rec['id'] + '.icon.png'))
    for item_id in entries:
        if entries[item_id].get('enabled') and item_id not in set(r['id'] for r in scan.items):
            keep_pub.update((item_id + '.png', item_id + '.icon.png'))   # withdrawn-from-source but still enabled: keep art
    _rm_missing(pub_prev, keep_pub)
    _rm_missing(rep_prev, keep_rep)

    def preview_of(item_id):
        base = location(item_id)
        if os.path.isfile(os.path.join(base, item_id + '.png')):
            rel = ('previews/%s.png' % item_id) if base == pub_prev else None
            return rel, base == pub_prev
        return None, False

    # -- admin catalog (full) ------------------------------------------------------------------------
    full, seen = [], set()
    for rec in scan.items:
        e = entries.get(rec['id'])
        if rec['area'] == 'drafts':
            status = 'draft'
        elif not rec['valid']:
            status = 'invalid'
        elif rec['id'] in disabled or (e is not None and not e['enabled']):
            status = 'withdrawn'
        elif e is None:
            status = 'new'
        elif e['sha256'] != rec['sha256']:
            status = 'modified'
        else:
            status = 'published'
        seen.add(rec['id'])
        row = {k: v for k, v in rec.items() if k != 'raw'}
        row['source'] = rec['raw'].decode('utf-8', 'replace')
        row.update(status=status, published_version=(e or {}).get('version'), preview=rec['valid'] and
                   os.path.isfile(os.path.join(location(rec['id']), rec['id'] + '.png')),
                   preview_public=location(rec['id']) == pub_prev)
        full.append(row)
    for item_id, e in sorted(entries.items()):
        if item_id not in seen:
            full.append({'id': item_id, 'area': 'manifest-only', 'type': e['type'], 'path': e['file'], 'size': e['size'],
                         'sha256': e['sha256'], 'valid': True, 'errors': [], 'warnings': ['no source file; withdrawn'],
                         'name': item_id, 'rarity': '', 'price': {}, 'tags': [], 'order': 0, 'description': '',
                         'status': 'withdrawn', 'published_version': e['version'], 'preview': False, 'preview_public': False})
    unreferenced = [r['path'] for r in scan.publishable if r['id'] not in entries]
    missing = [e['file'] for e in entries.values() if e['enabled'] and not os.path.isfile(os.path.join(project.channel_dir(), *e['file'].split('/')))]
    admin = {'generated_at': now.isoformat().replace('+00:00', 'Z'), 'validation': scan.summary(),
             'validation_errors': scan.errors, 'duplicates': scan.duplicates, 'stray_files': scan.stray,
             'unreferenced_files': unreferenced, 'missing_files': missing, 'preview_failures': failures,
             'manifest': {'content_version': (manifest or {}).get('content_version'), 'entries': len(entries)},
             'items': full}
    write_bytes_atomic(os.path.join(project.reports, 'catalog_full.json'), dumps(admin))
    write_bytes_atomic(os.path.join(project.reports, 'validation.json'), dumps(scan.to_report()))

    # -- public catalog + status ---------------------------------------------------------------------
    pub_items = []
    for item_id, e in sorted(entries.items(), key=lambda kv: kv[0]):
        if not e['enabled']:
            continue
        path = os.path.join(project.channel_dir(), *e['file'].split('/'))
        data = read_json(path, {}) or {}
        pub_items.append({'id': item_id, 'type': e['type'], 'name': data.get('name', item_id), 'description': data.get('description', ''),
                          'rarity': data.get('rarity', 'common'), 'price': data.get('price', {}), 'tags': data.get('tags', []),
                          'version': e['version'], 'sha256': e['sha256'], 'size': e['size'],
                          'preview': 'previews/%s.png' % item_id if os.path.isfile(os.path.join(pub_prev, item_id + '.png')) else None,
                          'icon': 'previews/%s.icon.png' % item_id if os.path.isfile(os.path.join(pub_prev, item_id + '.icon.png')) else None})
    pub_items.sort(key=lambda r: (r['type'], r['name'].lower()))
    write_bytes_atomic(os.path.join(project.public, 'data', 'catalog.json'), dumps({'items': pub_items}))
    current = next((r for r in history['releases'] if r['release_id'] == history.get('current')), None)
    ch = project.active_channel()
    status = {'generated_at': admin['generated_at'], 'server': {'version': '1.0.0'},
              'channel': {'id': ch['id'], 'path': '/%s/' % ch['path'].strip('/'), 'game_versions': ch['game_versions'],
                          'minimum_game_version': ch['minimum_game_version']},
              'verified_against_game': GAME_VERSION, 'manifest_path': '/%s/manifest.json' % ch['path'].strip('/'),
              'current_release': current, 'counts': {'total': len(entries), 'enabled': len(pub_items),
                                                      'bird_skin': sum(1 for i in pub_items if i['type'] == 'bird_skin'),
                                                      'pipe_skin': sum(1 for i in pub_items if i['type'] == 'pipe_skin'),
                                                      'withdrawn': len(entries) - len(pub_items)},
              'signing': {'configured_public_key': project.server_config()['signing'].get('public_key', ''),
                          'status': (current or {}).get('signature', {}).get('status', 'none')},
              'recent_releases': [{k: r[k] for k in ('release_id', 'type', 'content_version', 'created_at', 'items_enabled',
                                                      'items_total', 'signature', 'deployment', 'rollback_of', 'validation',
                                                      'compatible_game_versions')} for r in reversed(history['releases'][-10:])]}
    write_bytes_atomic(os.path.join(project.public, 'data', 'status.json'), dumps(status))
    write_bytes_atomic(os.path.join(project.reports, 'history.json'), dumps(history))
    return {'admin': admin['validation'], 'public_items': len(pub_items), 'preview_failures': failures}
