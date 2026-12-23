"""Manifest parsing, validation and the update plan.

Manifest (version 1):
    {"manifest_version": 1, "content_version": "2.5.3", "last_updated": "2026-12-18", "minimum_game_version": "2.5.0",
     "content": [{"id", "type", "version", "file", "sha256", "size", "minimum_game_version", "enabled"}, ...]}

Compatibility policy
* STRUCTURAL defects reject the WHOLE manifest (bad JSON, missing/ill-typed fields, duplicate ids, bad hash, bad
  size/version, unsafe or wrong file path, too many entries, manifest needing a newer game).
* An individual entry is SKIPPED (and listed in `Manifest.skipped`) when its `type` is not supported by this game
  (future content types), when it needs a newer game version, or when it is disabled. A newer manifest can therefore
  add new content types without breaking older games.
* Unknown top-level / entry keys are ignored (they never reach runtime: only the fields below are read).
"""
import json
import re

from systems.online.config import safe_relative_path
from systems.online.paths import KIND_DIRS
from systems.online.states import OnlineError
from systems.online.versioning import at_least, is_valid_version, compare_versions

SUPPORTED_MANIFEST_VERSIONS = (1,)
SUPPORTED_TYPES = tuple(sorted(KIND_DIRS))
ID_RE = re.compile(r'^[a-z0-9_]{2,48}$')
SHA_RE = re.compile(r'^[0-9a-fA-F]{64}$')
FORBIDDEN_EXTENSIONS = ('.py', '.pyc', '.pyd', '.pyw', '.exe', '.dll', '.bat', '.cmd', '.ps1', '.com', '.msi', '.vbs',
                        '.js', '.jar', '.zip', '.7z', '.rar', '.so', '.dylib', '.sh', '.scr', '.lnk')


class ManifestEntry(object):
    __slots__ = ('id', 'type', 'version', 'file', 'sha256', 'size', 'minimum_game_version', 'enabled')

    def to_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}


class Manifest(object):
    def __init__(self):
        self.manifest_version = 1
        self.content_version = ''
        self.last_updated = ''
        self.minimum_game_version = '1.0'
        self.entries = []            # every structurally valid entry (including disabled / skipped ones)
        self.skipped = {}            # id -> reason code for entries this game will not install
        self.raw_count = 0

    def entry(self, item_id):
        for e in self.entries:
            if e.id == item_id:
                return e
        return None

    def installable(self):
        return [e for e in self.entries if e.id not in self.skipped]


def expected_path(kind, item_id):
    return 'items/%s/%s.json' % (KIND_DIRS[kind], item_id)


def validate_content_path(path, kind=None, item_id=None):
    """Raises OnlineError('invalid_manifest') when `path` is not a plain, expected .json path."""
    if not isinstance(path, str) or not safe_relative_path(path):
        raise OnlineError('invalid_manifest', 'unsafe file path %r' % (path,))
    lower = path.lower()
    if lower.endswith(FORBIDDEN_EXTENSIONS) or not lower.endswith('.json'):
        raise OnlineError('invalid_manifest', 'file type not allowed: %s' % path)
    if kind in KIND_DIRS and item_id and path != expected_path(kind, item_id):
        raise OnlineError('invalid_manifest', 'path %s must be %s' % (path, expected_path(kind, item_id)))


def _int(value, low, high, what):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise OnlineError('invalid_manifest', '%s must be an integer %d..%d' % (what, low, high))
    return value


def parse_manifest(raw, game_version, max_bytes=262144, max_items=500, max_item_bytes=16384):
    """Bytes -> Manifest. Raises OnlineError('invalid_manifest' | 'incompatible')."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > max_bytes:
        raise OnlineError('invalid_manifest', 'manifest too large or not bytes')
    try:
        text = bytes(raw).decode('utf-8')
        data = json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise OnlineError('invalid_manifest', 'not valid UTF-8 JSON: %s' % error)
    if not isinstance(data, dict):
        raise OnlineError('invalid_manifest', 'manifest must be an object')

    m = Manifest()
    version = data.get('manifest_version')
    if isinstance(version, bool) or version not in SUPPORTED_MANIFEST_VERSIONS:
        raise OnlineError('invalid_manifest', 'unsupported manifest_version %r' % (version,))
    m.manifest_version = version
    for key in ('content_version', 'minimum_game_version'):
        if not is_valid_version(data.get(key)):
            raise OnlineError('invalid_manifest', '%s missing or invalid' % key)
    m.content_version = data['content_version']
    m.minimum_game_version = data['minimum_game_version']
    stamp = data.get('last_updated', '')
    m.last_updated = stamp if isinstance(stamp, str) and len(stamp) <= 32 else ''
    if not at_least(game_version, m.minimum_game_version):
        raise OnlineError('incompatible', 'manifest needs game %s, this is %s' % (m.minimum_game_version, game_version))

    rows = data.get('content')
    if not isinstance(rows, list):
        raise OnlineError('invalid_manifest', '"content" must be a list')
    if len(rows) > max_items:
        raise OnlineError('invalid_manifest', 'too many entries (%d)' % len(rows))
    m.raw_count = len(rows)
    seen = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise OnlineError('invalid_manifest', 'entry %d is not an object' % index)
        item_id = row.get('id')
        if not isinstance(item_id, str) or not ID_RE.match(item_id):
            raise OnlineError('invalid_manifest', 'entry %d has an invalid id' % index)
        if item_id in seen:
            raise OnlineError('invalid_manifest', 'duplicate id %s' % item_id)
        seen.add(item_id)
        kind = row.get('type')
        if not isinstance(kind, str) or not re.match(r'^[a-z_]{1,32}$', kind):
            raise OnlineError('invalid_manifest', '%s: invalid type' % item_id)
        e = ManifestEntry()
        e.id, e.type = item_id, kind
        e.version = _int(row.get('version'), 1, 10 ** 6, '%s.version' % item_id)
        file_path = row.get('file')
        sha = row.get('sha256')
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            raise OnlineError('invalid_manifest', '%s: sha256 must be 64 hex characters' % item_id)
        e.sha256 = sha.lower()
        e.size = _int(row.get('size'), 1, max_item_bytes, '%s.size' % item_id)
        mgv = row.get('minimum_game_version', m.minimum_game_version)
        if not is_valid_version(mgv):
            raise OnlineError('invalid_manifest', '%s: invalid minimum_game_version' % item_id)
        e.minimum_game_version = mgv
        enabled = row.get('enabled', True)
        if not isinstance(enabled, bool):
            raise OnlineError('invalid_manifest', '%s: enabled must be true/false' % item_id)
        e.enabled = enabled
        supported = kind in SUPPORTED_TYPES
        validate_content_path(file_path, kind if supported else None, item_id if supported else None)
        e.file = file_path
        m.entries.append(e)
        if not supported:
            m.skipped[item_id] = 'unsupported_type'
        elif not enabled:
            m.skipped[item_id] = 'disabled'
        elif not at_least(game_version, mgv):
            m.skipped[item_id] = 'incompatible'
    return m


def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError('duplicate key %r' % key)
        out[key] = value
    return out


def _reject_constant(name):
    raise ValueError('constant %s is not allowed' % name)


class UpdatePlan(object):
    """What a manifest means for this installation."""

    def __init__(self):
        self.new = []            # ManifestEntry: not installed yet
        self.updated = []        # ManifestEntry: installed, newer version (or same version, different hash)
        self.unchanged = []      # ids already up to date
        self.withdrawn = []      # ids installed locally but disabled / removed remotely (kept, never deleted)
        self.reactivate = []     # ids that were withdrawn and are available again
        self.skipped = {}        # id -> reason (incompatible, unsupported_type, older_version, quarantined)
        self.warnings = []

    @property
    def actionable(self):
        return list(self.new) + list(self.updated)

    @property
    def total_bytes(self):
        return sum(e.size for e in self.actionable)

    @property
    def has_changes(self):
        return bool(self.new or self.updated or self.withdrawn or self.reactivate)


def plan_updates(manifest, installed):
    """Compare a Manifest with `installed` ({id: record dict with version / sha256 / status})."""
    plan = UpdatePlan()
    plan.skipped.update({k: v for k, v in manifest.skipped.items() if k not in installed or v != 'disabled'})
    by_id = {e.id: e for e in manifest.entries}
    for entry in manifest.entries:
        rec = installed.get(entry.id)
        reason = manifest.skipped.get(entry.id)
        if reason in ('unsupported_type', 'incompatible'):
            continue
        if reason == 'disabled':
            if rec is not None and rec.get('status') != 'withdrawn':
                plan.withdrawn.append(entry.id)
            continue
        if rec is None:
            plan.new.append(entry)
            continue
        same = rec.get('sha256') == entry.sha256 and rec.get('version') == entry.version
        if rec.get('status') == 'quarantined' and same:
            plan.skipped[entry.id] = 'quarantined'            # do not re-download something that already failed to load
            continue
        try:
            newer = entry.version > int(rec.get('version', 0))
        except (TypeError, ValueError):
            newer = True
        if newer:
            plan.updated.append(entry)
        elif entry.version == rec.get('version') and entry.sha256 != rec.get('sha256'):
            plan.warnings.append('%s: same version, different hash - updating' % entry.id)
            plan.updated.append(entry)
        elif entry.version < int(rec.get('version', 0)):
            plan.skipped[entry.id] = 'older_version'
        else:
            plan.unchanged.append(entry.id)
            if rec.get('status') == 'withdrawn':
                plan.reactivate.append(entry.id)
    for item_id, rec in installed.items():
        if item_id not in by_id and rec.get('status') == 'active':
            plan.withdrawn.append(item_id)
    return plan
