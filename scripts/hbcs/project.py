"""Project layout. Every path is derived from one root so tests can run against a temporary copy."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KINDS = (('bird_skin', 'birds'), ('pipe_skin', 'pipes'))
KIND_DIR = dict(KINDS)
DIR_KIND = {v: k for k, v in KINDS}


class ProjectError(Exception):
    pass


def read_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_bytes_atomic(path, data):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'wb') as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def dumps(obj):
    """Stable JSON used for every generated file (sorted keys only where order is not meaningful)."""
    return (json.dumps(obj, indent=2, ensure_ascii=False) + '\n').encode('utf-8')


class Project(object):
    def __init__(self, root=None):
        self.root = os.path.abspath(root or os.environ.get('HBCS_ROOT') or ROOT)
        j = os.path.join
        self.config_dir = j(self.root, 'config')
        self.content = j(self.root, 'content')
        self.items = j(self.content, 'items')
        self.drafts = j(self.content, 'drafts')
        self.metadata = j(self.content, 'metadata')
        self.disabled_file = j(self.metadata, 'disabled.json')
        self.public = j(self.root, 'public')
        self.releases = j(self.root, 'releases')
        self.history_file = j(self.releases, 'history.json')
        self.reports = j(self.root, 'reports')

    # -- configuration ------------------------------------------------------------------------------
    def server_config(self):
        cfg = {'signing': {'enabled': False, 'public_key': ''}, 'site_url': '', 'supported_game_version': '2.5.0'}
        cfg.update(read_json(os.path.join(self.config_dir, 'server.json'), {}) or {})
        return cfg

    def active_channel(self):
        data = read_json(os.path.join(self.config_dir, 'channels.json'), {}) or {}
        active = [c for c in data.get('channels', []) if c.get('active')]
        if len(active) != 1:
            raise ProjectError('exactly one active channel is supported in v1.0 (found %d). No released game can select a '
                               'channel yet; see docs/VERSION_COMPATIBILITY.md' % len(active))
        ch = active[0]
        path = ch.get('path', '')
        if (not path or path.startswith('/') or '..' in path.split('/') or '\\' in path
                or not all(c.isalnum() or c in '-_./' for c in path)):
            raise ProjectError('unsafe channel path %r' % path)
        return ch

    def channel_dir(self, channel=None):
        return os.path.join(self.public, *(channel or self.active_channel())['path'].strip('/').split('/'))

    def disabled_ids(self):
        data = read_json(self.disabled_file, {}) or {}
        ids = data.get('disabled', []) if isinstance(data, dict) else []
        return sorted(set(i for i in ids if isinstance(i, str)))

    def history(self):
        return read_json(self.history_file, {'schema': 1, 'current': None, 'releases': []})
