"""ContentInstaller + InstalledStore: atomic install, backup, rollback and quarantine.

installed_manifest.json
    {"schema": 1, "content_version": "2.5.3", "latest_available": "2.5.3", "last_check": ts, "last_success": ts,
     "items": {id: {"type", "version", "sha256", "installed_at", "source", "compat", "status", "file", "note",
                    "backup": {"version", "sha256", "file"} | null}}}
status: active | withdrawn (disabled/removed remotely: kept, never deleted) | quarantined (failed to load: not loaded)

Install order (docs/V2.5.0_SECURITY_MODEL.md section 5):
    verified temp file -> re-hash -> validate -> back up the installed version -> atomic replace -> update the
    installed manifest (atomic) -> history.  Any failure restores the previous file; the game keeps running.
"""
import hashlib
import os
import shutil
import threading
import time

from systems.online.content_validator import validate_item_bytes
from systems.online.paths import atomic_write_json, move_file, read_json_file
from systems.online.states import OnlineError

SCHEMA = 1
KEEP_BACKUPS = 2


def sha256_file(path, limit=1 << 20):
    digest = hashlib.sha256()
    size = 0
    with open(path, 'rb') as handle:
        while True:
            block = handle.read(16384)
            if not block:
                break
            size += len(block)
            if size > limit:
                raise OnlineError('too_large', 'file larger than %d bytes' % limit)
            digest.update(block)
    return digest.hexdigest()


class InstalledStore(object):
    """The installed manifest. Thread-safe: the worker writes, the main thread reads."""

    def __init__(self, path, clock=time.time):
        self.path = path
        self.clock = clock
        self._lock = threading.RLock()
        self.lock = self._lock
        raw = read_json_file(path, {})
        raw = raw if isinstance(raw, dict) else {}
        self.meta = {k: raw.get(k, d) for k, d in (('content_version', ''), ('latest_available', ''),
                                                    ('last_check', 0.0), ('last_success', 0.0))}
        self._items = {}
        rows = raw.get('items')
        if isinstance(rows, dict):
            for item_id, rec in rows.items():
                clean = self._clean(item_id, rec)
                if clean is not None:
                    self._items[item_id] = clean

    @staticmethod
    def _clean(item_id, rec):
        if not isinstance(item_id, str) or not isinstance(rec, dict):
            return None
        try:
            backup = rec.get('backup')
            if isinstance(backup, dict):
                backup = {'version': int(backup['version']), 'sha256': str(backup['sha256']), 'file': str(backup['file'])}
            else:
                backup = None
            status = rec.get('status', 'active')
            return {'type': str(rec['type']), 'version': int(rec['version']), 'sha256': str(rec['sha256']).lower(),
                    'installed_at': float(rec.get('installed_at', 0)), 'source': str(rec.get('source', 'remote'))[:24],
                    'compat': str(rec.get('compat', ''))[:12], 'file': str(rec.get('file', '')),
                    'status': status if status in ('active', 'withdrawn', 'quarantined') else 'active',
                    'note': str(rec.get('note', ''))[:160], 'backup': backup}
        except (KeyError, TypeError, ValueError):
            return None

    def items(self):
        with self._lock:
            return {k: dict(v) for k, v in self._items.items()}

    def get(self, item_id):
        with self._lock:
            rec = self._items.get(item_id)
            return dict(rec) if rec else None

    def put(self, item_id, rec):
        with self._lock:
            self._items[item_id] = rec

    def remove(self, item_id):
        with self._lock:
            self._items.pop(item_id, None)

    def set_meta(self, **values):
        with self._lock:
            self.meta.update(values)

    def save(self):
        with self._lock:
            payload = {'schema': SCHEMA, 'items': dict(self._items)}
            payload.update(self.meta)
            atomic_write_json(self.path, payload)

    def count(self, status=None):
        with self._lock:
            return sum(1 for r in self._items.values() if status is None or r['status'] == status)


def _locked(method):
    """Serialise the mutating installer steps: the worker (install) and the main thread (recover) both use them."""
    def wrapper(self, *args, **kwargs):
        with self.store.lock:
            return method(self, *args, **kwargs)
    wrapper.__name__ = method.__name__
    wrapper.__doc__ = method.__doc__
    return wrapper


class ContentInstaller(object):
    def __init__(self, paths, store, history, rules, game_version, clock=time.time):
        self.paths = paths
        self.store = store
        self.history = history
        self.rules = rules
        self.game_version = game_version
        self.clock = clock

    # -- install --------------------------------------------------------------------------------------------
    @_locked
    def install(self, entry, temp_path):
        """Install a verified temp file. Returns 'installed' or 'updated'. Raises OnlineError; the old version survives."""
        try:
            with open(temp_path, 'rb') as handle:
                raw = handle.read(self.rules.max_item_bytes + 1)
        except OSError as error:
            raise OnlineError('storage', 'cannot read temporary file: %s' % error)
        if hashlib.sha256(raw).hexdigest() != entry.sha256:          # defence in depth: re-check right before installing
            raise OnlineError('hash_mismatch', '%s changed after download' % entry.id)
        validate_item_bytes(raw, entry.id, entry.type, entry.version, self.rules)

        dest = self.paths.item_file(entry.type, entry.id)
        previous = self.store.get(entry.id)
        backup = None
        had_file = os.path.exists(dest)
        try:
            if had_file and previous is not None:
                backup = self._make_backup(entry.id, previous, dest)
            move_file(temp_path, dest)
            record = {'type': entry.type, 'version': entry.version, 'sha256': entry.sha256, 'installed_at': self.clock(),
                      'source': 'remote', 'compat': entry.minimum_game_version, 'status': 'active',
                      'file': entry.file, 'note': '', 'backup': backup or (previous or {}).get('backup')}
            self.store.put(entry.id, record)
            self.store.save()
        except Exception as error:
            self._restore_after_failed_install(entry.id, dest, had_file, backup, previous)
            if isinstance(error, OnlineError):
                raise
            raise OnlineError('storage', 'install of %s failed: %s' % (entry.id, error))
        status = 'updated' if previous is not None else 'installed'
        self.history.record(entry.id, entry.version, status)
        return status

    def _make_backup(self, item_id, previous, current_file):
        folder = self.paths.backup_dir(item_id)
        os.makedirs(folder, exist_ok=True)
        name = 'v%d-%s.json' % (previous['version'], previous['sha256'][:8])
        target = os.path.join(folder, name)
        shutil.copyfile(current_file, target)
        self._prune_backups(folder, keep=name)
        return {'version': previous['version'], 'sha256': previous['sha256'], 'file': '%s/%s' % (item_id, name)}

    def _prune_backups(self, folder, keep):
        files = sorted((os.path.getmtime(os.path.join(folder, n)), n) for n in os.listdir(folder))
        for _mtime, name in files[:-KEEP_BACKUPS]:
            if name != keep:
                try:
                    os.remove(os.path.join(folder, name))
                except OSError:
                    pass

    def _restore_after_failed_install(self, item_id, dest, had_file, backup, previous):
        try:
            if had_file and backup:
                shutil.copyfile(os.path.join(self.paths.backup, backup['file']), dest)
            elif not had_file and os.path.exists(dest):
                os.remove(dest)
            if previous is not None:
                self.store.put(item_id, previous)
            else:
                self.store.remove(item_id)
        except OSError:
            pass

    # -- rollback / quarantine ------------------------------------------------------------------------------
    @_locked
    def rollback(self, item_id, reason='rolled back'):
        """Restore the last known good backup of `item_id`. True on success (the item is active again)."""
        rec = self.store.get(item_id)
        if rec is None or not rec.get('backup'):
            return False
        backup = rec['backup']
        source = os.path.join(self.paths.backup, backup['file'])
        try:
            if '..' in backup['file'].replace('\\', '/').split('/'):
                return False
            with open(source, 'rb') as handle:
                raw = handle.read(self.rules.max_item_bytes + 1)
            if hashlib.sha256(raw).hexdigest() != backup['sha256']:
                return False
            validate_item_bytes(raw, item_id, rec['type'], backup['version'], self.rules)
            dest = self.paths.item_file(rec['type'], item_id)
            tmp = os.path.join(self.paths.temporary, '%s.rollback' % item_id)
            with open(tmp, 'wb') as handle:
                handle.write(raw)
            move_file(tmp, dest)
        except (OSError, OnlineError):
            return False
        rec = dict(rec, version=backup['version'], sha256=backup['sha256'], status='active', note=reason[:160], backup=None,
                   installed_at=self.clock())
        self.store.put(item_id, rec)
        try:
            self.store.save()
        except OSError:
            pass
        self.history.record(item_id, backup['version'], 'rolled_back', 'Update rolled back.', reason)
        return True

    @_locked
    def quarantine(self, item_id, reason):
        """Stop loading `item_id` (the files are kept for inspection). Ownership is never touched."""
        rec = self.store.get(item_id)
        if rec is None:
            return False
        rec['status'] = 'quarantined'
        rec['note'] = reason[:160]
        self.store.put(item_id, rec)
        try:
            self.store.save()
        except OSError:
            pass
        self.history.record(item_id, rec['version'], 'quarantined', 'Invalid content file.', reason)
        return True

    @_locked
    def recover(self, item_id, reason):
        """A loaded definition turned out bad: restore the last good backup, else quarantine. Returns 'restored' / 'quarantined'."""
        if self.rollback(item_id, reason):
            return 'restored'
        self.quarantine(item_id, reason)
        return 'quarantined'

    @_locked
    def set_status(self, item_id, status, note=''):
        rec = self.store.get(item_id)
        if rec is None or rec['status'] == status:
            return False
        rec['status'] = status
        rec['note'] = note[:160]
        self.store.put(item_id, rec)
        if status == 'withdrawn':
            self.history.record(item_id, rec['version'], 'withdrawn', 'Content is no longer offered.', note)
        return True
