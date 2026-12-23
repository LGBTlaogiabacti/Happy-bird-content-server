"""The downloaded_content/ folder and atomic file helpers.

    downloaded_content/
        manifest.json              the last manifest that passed every check (cache)
        installed_manifest.json    what is installed (version, sha256, status, backup info) + check times
        online_settings.json       the player's toggles
        items/birds/<id>.json      installed bird skins
        items/pipes/<id>.json      installed pipe skins
        cache/  temporary/  backup/<id>/  history/update_history.json

It lives NEXT TO THE SAVE FILE (the writable folder), never inside the read-only bundle of a packaged build.
"""
import json
import os
import shutil
import tempfile

KIND_DIRS = {'bird_skin': 'birds', 'pipe_skin': 'pipes'}


class ContentPaths(object):
    def __init__(self, root):
        self.root = str(root)
        j = os.path.join
        self.manifest = j(self.root, 'manifest.json')
        self.signature = j(self.root, 'manifest.sig')
        self.installed_manifest = j(self.root, 'installed_manifest.json')
        self.settings = j(self.root, 'online_settings.json')
        self.items = j(self.root, 'items')
        self.cache = j(self.root, 'cache')
        self.temporary = j(self.root, 'temporary')
        self.backup = j(self.root, 'backup')
        self.history_dir = j(self.root, 'history')
        self.history = j(self.history_dir, 'update_history.json')

    def ensure(self):
        """Create the folder tree. False when the disk is not writable (the game then stays offline-only)."""
        try:
            for kind_dir in KIND_DIRS.values():
                os.makedirs(os.path.join(self.items, kind_dir), exist_ok=True)
            for folder in (self.cache, self.temporary, self.backup, self.history_dir):
                os.makedirs(folder, exist_ok=True)
            probe = os.path.join(self.temporary, '.write_test')
            with open(probe, 'wb') as handle:
                handle.write(b'ok')
            os.remove(probe)
            return True
        except OSError:
            return False

    def item_file(self, kind, item_id):
        return os.path.join(self.items, KIND_DIRS[kind], item_id + '.json')

    def backup_dir(self, item_id):
        return os.path.join(self.backup, item_id)

    def clean_temporary(self):
        """Remove leftovers of an interrupted download."""
        try:
            names = os.listdir(self.temporary)
        except OSError:
            return
        for name in names:
            try:
                os.remove(os.path.join(self.temporary, name))
            except OSError:
                pass

    def storage_bytes(self):
        total = 0
        for base, _dirs, files in os.walk(self.root):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(base, name))
                except OSError:
                    pass
        return total


def atomic_write_bytes(path, data):
    """Write `data` to a temporary file in the same folder, flush it to disk, then swap it in."""
    folder = os.path.dirname(path) or '.'
    os.makedirs(folder, exist_ok=True)
    handle, tmp = tempfile.mkstemp(prefix='.tmp_', suffix='.part', dir=folder)
    try:
        with os.fdopen(handle, 'wb') as out:
            out.write(data)
            out.flush()
            try:
                os.fsync(out.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def atomic_write_json(path, obj):
    atomic_write_bytes(path, json.dumps(obj, indent=1, sort_keys=True).encode('utf-8'))


def read_json_file(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def move_file(src, dst):
    """Atomic when both are on the same volume (they are: both live under downloaded_content/)."""
    try:
        os.replace(src, dst)
    except OSError:
        shutil.move(src, dst)
