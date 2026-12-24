import json
import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

from hbcs.project import Project   # noqa: E402


def bird(item_id='bird_test', name='Test Bird', coins=500, rarity='rare', **extra):
    data = {'id': item_id, 'name': name, 'description': 'A test bird.', 'category': 'bird_skin', 'rarity': rarity,
            'price': {'coins': coins}, 'tags': ['test'],
            'render': {'recipe': {'base': 'blue', 'ops': [{'op': 'colorize', 'target': 'body', 'color': [80, 200, 120]}]}}, 'order': 10}
    data.update(extra)
    return (json.dumps(data, indent=4) + '\n').encode('utf-8')


def pipe(item_id='pipe_test', name='Test Pipe', coins=700, **extra):
    data = {'id': item_id, 'name': name, 'description': 'A test pipe.', 'category': 'pipe_skin', 'rarity': 'epic',
            'price': {'coins': coins}, 'render': {'ops': [{'op': 'colorize', 'target': 'all', 'color': [200, 60, 60]}]}, 'order': 5}
    data.update(extra)
    return (json.dumps(data, indent=4) + '\n').encode('utf-8')


class Env(object):
    """A throw-away project root (config copied from the real project, no content, no releases)."""

    def __init__(self, root):
        self.root = str(root)
        shutil.copytree(os.path.join(ROOT, 'config'), os.path.join(self.root, 'config'))
        # Unit tests provide their own keys and must not depend on the deployed project's signing configuration.
        cfg_path = os.path.join(self.root, 'config', 'server.json')
        cfg = json.load(open(cfg_path))
        cfg['signing'] = {'enabled': False, 'public_key': ''}
        json.dump(cfg, open(cfg_path, 'w'))
        for sub in ('items/birds', 'items/pipes', 'drafts/birds', 'drafts/pipes', 'metadata'):
            os.makedirs(os.path.join(self.root, 'content', sub))
        self.project = Project(self.root)

    def put(self, area, kind_dir, item_id, raw):
        path = os.path.join(self.root, 'content', area, kind_dir, item_id + '.json')
        with open(path, 'wb') as handle:
            handle.write(raw)
        return path

    def bird(self, item_id='bird_test', area='items', **kw):
        return self.put(area, 'birds', item_id, bird(item_id, **kw))

    def pipe(self, item_id='pipe_test', area='items', **kw):
        return self.put(area, 'pipes', item_id, pipe(item_id, **kw))

    def set_config(self, **server):
        path = os.path.join(self.root, 'config', 'server.json')
        cfg = json.load(open(path))
        cfg.update(server)
        json.dump(cfg, open(path, 'w'))

    def manifest(self):
        return json.load(open(os.path.join(self.project.channel_dir(), 'manifest.json')))

    def entry(self, item_id):
        return next(e for e in self.manifest()['content'] if e['id'] == item_id)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path / 'proj')
