"""Scan and validate the SOURCE content (content/items = publishable, content/drafts = never published).

Checks per file: allowed location, allowed extension (.json only), no symlinks / nested folders, file name == item id,
size limit, then the game's own strict validator. Across files: duplicate ids, ids that collide with built-in game items.
"""
import glob
import hashlib
import json
import os
import re

from . import game
from .project import DIR_KIND, KIND_DIR, KINDS, Project, read_json

MAX_ITEM_BYTES = 16384
ID_RE = re.compile(r'^[a-z0-9_]{2,48}$')
PREFIX = {'bird_skin': 'bird_', 'pipe_skin': 'pipe_'}
PLACEHOLDER_FILES = ('.gitkeep',)


def sha256_hex(raw):
    return hashlib.sha256(raw).hexdigest()


def builtin_ids():
    """Ids of the game's built-in items (remote content may never use them)."""
    ids = set()
    for path in glob.glob(os.path.join(game.VENDOR, 'data', 'items', '*.json')):
        data = read_json(path, None)
        rows = data.get('items') if isinstance(data, dict) else data
        for row in rows or []:
            if isinstance(row, dict) and isinstance(row.get('id'), str):
                ids.add(row['id'])
    return ids


class Scan(object):
    def __init__(self):
        self.items = []          # per-file records
        self.stray = []          # {path, problem}
        self.duplicates = []     # {id, paths}
        self.warnings = []

    @property
    def publishable(self):
        return [i for i in self.items if i['area'] == 'items']

    @property
    def errors(self):
        out = []
        for i in self.publishable:
            for e in i['errors']:
                out.append('%s: %s' % (i['path'], e))
        out.extend('%s: %s' % (s['path'], s['problem']) for s in self.stray if s['area'] == 'items')
        out.extend('duplicate id %s in %s' % (d['id'], ', '.join(d['paths'])) for d in self.duplicates if d['blocking'])
        return out

    @property
    def ok(self):
        return not self.errors

    def summary(self):
        pub = self.publishable
        drafts = [i for i in self.items if i['area'] == 'drafts']
        return {'ok': self.ok,
                'publishable': len(pub), 'publishable_valid': sum(1 for i in pub if i['valid']),
                'drafts': len(drafts), 'drafts_valid': sum(1 for i in drafts if i['valid']),
                'bird_skin': sum(1 for i in self.items if i['type'] == 'bird_skin'),
                'pipe_skin': sum(1 for i in self.items if i['type'] == 'pipe_skin'),
                'errors': len(self.errors)}

    def to_report(self):
        return {'summary': self.summary(), 'errors': self.errors, 'duplicates': self.duplicates, 'stray_files': self.stray,
                'warnings': self.warnings,
                'items': [{k: v for k, v in i.items() if k != 'raw'} for i in self.items]}


def _record(area, kind, name, rel, raw):
    item_id = name[:-5]
    rec = {'id': item_id, 'area': area, 'type': kind, 'path': rel, 'size': len(raw), 'sha256': sha256_hex(raw),
           'valid': False, 'errors': [], 'warnings': [], 'name': '', 'rarity': '', 'price': {}, 'tags': [], 'order': 0,
           'description': '', 'raw': raw}
    if not ID_RE.match(item_id):
        rec['errors'].append('file name is not a valid item id (lowercase letters, digits, underscore, 2-48 characters)')
        return rec
    if not item_id.startswith(PREFIX[kind]):
        rec['warnings'].append('id should start with "%s"' % PREFIX[kind])
    if len(raw) > MAX_ITEM_BYTES:
        rec['errors'].append('file is %d bytes; the game accepts at most %d' % (len(raw), MAX_ITEM_BYTES))
        return rec
    try:                                                   # the server owns `version` (the manifest), not the item file
        probe = json.loads(raw.decode('utf-8')) if raw else None
        if isinstance(probe, dict) and 'version' in probe:
            rec['errors'].append('remove "version" from the item file: the manifest owns it and the builder bumps it')
            return rec
    except (ValueError, UnicodeDecodeError):
        pass                                               # the game validator reports the precise reason below
    try:
        data = game.validate_item_bytes(raw, item_id, kind, 1).data
    except Exception as error:                             # OnlineError carries code + detail
        rec['errors'].append(game.error_text(error))
        return rec
    rec.update(valid=True, name=data['name'], description=data.get('description', ''), rarity=data['rarity'],
               price=data['price'], tags=data.get('tags', []), order=data.get('order', 0))
    return rec


def scan_source(project=None):
    project = project or Project()
    scan = Scan()
    builtin = builtin_ids()
    for area, base in (('items', project.items), ('drafts', project.drafts)):
        if not os.path.isdir(base):
            continue
        for entry in sorted(os.listdir(base)):
            full = os.path.join(base, entry)
            rel = '%s/%s' % (os.path.relpath(base, project.root).replace(os.sep, '/'), entry)
            if entry in PLACEHOLDER_FILES:
                continue
            if entry not in DIR_KIND or os.path.islink(full) or not os.path.isdir(full):
                scan.stray.append({'area': area, 'path': rel, 'problem': 'only the folders birds/ and pipes/ are allowed here'})
                continue
            kind = DIR_KIND[entry]
            for name in sorted(os.listdir(full)):
                path = os.path.join(full, name)
                prel = '%s/%s' % (rel, name)
                if name in PLACEHOLDER_FILES:
                    continue
                if os.path.islink(path) or not os.path.isfile(path):
                    scan.stray.append({'area': area, 'path': prel, 'problem': 'symlinks and nested folders are not allowed'})
                    continue
                if not name.endswith('.json') or name.lower().endswith(tuple(game.mod('systems.online.manifest_manager').FORBIDDEN_EXTENSIONS)):
                    scan.stray.append({'area': area, 'path': prel, 'problem': 'only .json files may be published'})
                    continue
                with open(path, 'rb') as handle:
                    raw = handle.read(MAX_ITEM_BYTES + 2)
                rec = _record(area, kind, name, prel, raw)
                if rec['id'] in builtin:
                    rec['valid'] = False
                    rec['errors'].append('id belongs to a built-in game item; remote content can never replace it')
                scan.items.append(rec)
    by_id = {}
    for rec in scan.items:
        by_id.setdefault(rec['id'], []).append(rec)
    for item_id, recs in sorted(by_id.items()):
        if len(recs) > 1:
            blocking = any(r['area'] == 'items' for r in recs)
            scan.duplicates.append({'id': item_id, 'paths': [r['path'] for r in recs], 'blocking': blocking})
            for r in recs:
                r['valid'] = False
                r['errors'].append('duplicate id (also in %s)' % ', '.join(p for p in (x['path'] for x in recs) if p != r['path']))
    known = set(by_id)
    for item_id in project.disabled_ids():
        if item_id not in known:
            scan.warnings.append('content/metadata/disabled.json lists "%s" which is not in the source tree' % item_id)
    return scan
