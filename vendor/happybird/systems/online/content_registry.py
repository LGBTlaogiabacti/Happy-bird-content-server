"""ContentRegistry: merges BUILT-IN items and INSTALLED remote items into the one ItemDatabase the shop already uses.

MAIN THREAD ONLY (it mutates the item database). The worker thread never calls it; OnlineContentService.poll() does,
when the game is not in the middle of a run.

reload() - for every installed record that should be visible:
    1. read the file from disk (never trust it: it could have been damaged since the install)
    2. check its SHA-256 against the installed manifest
    3. run the strict validator again
    4. refuse ids that belong to built-in content (logged as a security rejection)
    5. register it (ItemDatabase.upsert_raw) - same id + same hash is skipped, so nothing is rebuilt needlessly
  A record that fails 1-5 is restored from its last good backup, or quarantined; other items are unaffected.
  Withdrawn content (disabled / removed on the server) stays available to players who OWN it and disappears from the
  shop for everyone else. Ownership records are never touched.
"""
import hashlib
import os

from systems.online.content_validator import validate_item_bytes
from systems.online.states import OnlineError

REMOTE_ORDER_BASE = 100000        # remote items always sort after the built-in ones (built-ins use 10..~1100)


class ChangeSet(object):
    def __init__(self):
        self.added = []
        self.updated = []
        self.removed = []

    @property
    def changed(self):
        return bool(self.added or self.updated or self.removed)

    @property
    def affected(self):
        return list(self.added) + list(self.updated) + list(self.removed)

    def __repr__(self):
        return '<ChangeSet +%s ~%s -%s>' % (self.added, self.updated, self.removed)


class ContentRegistry(object):
    def __init__(self, paths, store, installer, rules, log=None):
        self.paths = paths
        self.store = store
        self.installer = installer
        self.rules = rules
        self.log = log or (lambda message: None)
        self.db = None
        self._builtin = set()
        self._loaded = {}            # item id -> sha256 currently registered
        self.errors = []

    def attach(self, item_db):
        """Remember which ids are built-in (everything in the database right now) and use this database."""
        self.db = item_db
        self._builtin = set(item_db.items)

    def is_builtin(self, item_id):
        return item_id in self._builtin

    @property
    def loaded_ids(self):
        return sorted(self._loaded)

    def _read_valid(self, item_id, rec):
        """(sanitised dict, sha) or raises OnlineError."""
        path = self.paths.item_file(rec['type'], item_id)
        try:
            with open(path, 'rb') as handle:
                raw = handle.read(self.rules.max_item_bytes + 1)
        except OSError as error:
            raise OnlineError('invalid_content', 'file missing or unreadable: %s' % error)
        sha = hashlib.sha256(raw).hexdigest()
        if sha != rec['sha256']:
            raise OnlineError('hash_mismatch', 'installed file does not match the installed manifest')
        return validate_item_bytes(raw, item_id, rec['type'], rec['version'], self.rules).data, sha

    def _load_record(self, item_id, rec):
        for attempt in (0, 1):
            try:
                if item_id in self._builtin:
                    raise OnlineError('invalid_content', 'id belongs to a built-in item')
                return self._read_valid(item_id, rec)
            except OnlineError as error:
                self.errors.append('%s: %s' % (item_id, error))
                self.log('rejected %s on load: %s' % (item_id, error))
                if item_id in self._builtin or attempt == 1:
                    self.installer.quarantine(item_id, str(error))
                    return None
                if self.installer.recover(item_id, str(error)) != 'restored':
                    return None
                rec = self.store.get(item_id)
                if rec is None:
                    return None
        return None

    def reload(self, owns=None):
        """Bring the item database in line with the installed content. Never raises. Returns a ChangeSet."""
        changes = ChangeSet()
        if self.db is None:
            return changes
        wanted = {}
        with self.store.lock:
            for item_id, rec in sorted(self.store.items().items()):
                if rec['status'] == 'quarantined':
                    continue
                if rec['status'] == 'withdrawn' and not (owns is not None and owns(item_id)):
                    continue
                try:
                    loaded = self._load_record(item_id, rec)
                except Exception as error:                     # a bug here must never stop the game
                    self.errors.append('%s: unexpected %s' % (item_id, error))
                    loaded = None
                if loaded is not None:
                    wanted[item_id] = loaded
        for item_id, (data, sha) in wanted.items():
            if self._loaded.get(item_id) == sha and item_id in self.db.items:
                continue
            raw = dict(data)
            raw['order'] = REMOTE_ORDER_BASE + int(data.get('order', 0))
            item, problems = self.db.upsert_raw(raw, 'remote:%s' % item_id, revision=int(sha[:8], 16),
                                                protected=self._builtin)
            if item is None:
                self.errors.append('%s: %s' % (item_id, '; '.join(problems)))
                self.log('rejected %s by the item database: %s' % (item_id, '; '.join(problems)))
                self.installer.recover(item_id, '; '.join(problems))
                self._loaded.pop(item_id, None)
                continue
            (changes.updated if item_id in self._loaded else changes.added).append(item_id)
            self._loaded[item_id] = sha
        for item_id in list(self._loaded):
            if item_id not in wanted or item_id not in self.db.items:
                if self.db.remove(item_id):
                    changes.removed.append(item_id)
                del self._loaded[item_id]
        return changes
