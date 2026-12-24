"""Happy Bird v2.5.0 (the REAL game source, headless) consuming content published by THIS server over a REAL local HTTPS
connection with real certificate verification. Content is produced by the server's own CLI (scripts/release_tools.py),
in a subprocess, exactly as the publishing workflow does it.

What this proves: logic and data flow. What it does not: how it looks on a monitor, Windows 7, or the real internet."""
import json
import os
import shutil
import subprocess
import sys

import pygame
import pytest

from conftest import GAME, SERVER
from game_harness import Driver, make_workdir
from online_helpers import ContentServer, wait_idle

FIXTURE = os.path.join(GAME, 'tests', 'fixtures', 'save_v4_real.json')
SCRIPTS = os.path.join(SERVER, 'scripts')


def bird(item_id, name='Test Bird', coins=600, base='blue', rarity='rare', color=(80, 200, 120)):
    return {'id': item_id, 'name': name, 'description': 'A test bird.', 'category': 'bird_skin', 'rarity': rarity,
            'price': {'coins': coins}, 'tags': ['test'], 'order': 10,
            'render': {'recipe': {'base': base, 'ops': [{'op': 'colorize', 'target': 'body', 'color': list(color)},
                                                        {'op': 'speckle', 'target': 'body', 'color': [255, 255, 255]}]}}}


def pipe(item_id, name='Test Pipe', coins=900):
    return {'id': item_id, 'name': name, 'description': 'A test pipe.', 'category': 'pipe_skin', 'rarity': 'epic',
            'price': {'coins': coins},
            'render': {'ops': [{'op': 'colorize', 'target': 'all', 'top': [255, 235, 120], 'bottom': [210, 150, 20]}],
                       'night_ops': [{'op': 'colorize', 'target': 'all', 'top': [200, 175, 80], 'bottom': [140, 95, 15]}]}}


class Site(object):
    """A content-server project in a temp folder, driven through the server's own CLI."""

    def __init__(self, tmp, server):
        self.root = str(tmp / 'site')
        self.server = server
        shutil.copytree(os.path.join(SERVER, 'config'), os.path.join(self.root, 'config'))
        # This suite starts unsigned and enables signing explicitly where it tests signatures, so it is independent
        # of the deployed project's own signing key.
        cfg_path = os.path.join(self.root, 'config', 'server.json')
        cfg = json.load(open(cfg_path))
        cfg['signing'] = {'enabled': False, 'public_key': ''}
        json.dump(cfg, open(cfg_path, 'w'))
        for sub in ('items/birds', 'items/pipes', 'drafts/birds', 'drafts/pipes', 'metadata'):
            os.makedirs(os.path.join(self.root, 'content', sub))
        server.routes.clear()
        self.env = dict(os.environ)
        self.env.pop('CONTENT_SIGNING_KEY', None)

    def put(self, data, area='items'):
        d = os.path.join(self.root, 'content', area, 'birds' if data['category'] == 'bird_skin' else 'pipes')
        with open(os.path.join(d, data['id'] + '.json'), 'w') as handle:
            json.dump(data, handle, indent=4)
            handle.write('\n')

    def remove(self, item_id):
        for base, _d, files in os.walk(os.path.join(self.root, 'content', 'items')):
            if item_id + '.json' in files:
                os.remove(os.path.join(base, item_id + '.json'))

    def disable(self, *ids):
        with open(os.path.join(self.root, 'content', 'metadata', 'disabled.json'), 'w') as handle:
            json.dump({'disabled': list(ids)}, handle)

    def configure_signing(self, public_key):
        path = os.path.join(self.root, 'config', 'server.json')
        cfg = json.load(open(path))
        cfg['signing'] = {'enabled': bool(public_key), 'public_key': public_key}
        json.dump(cfg, open(path, 'w'))

    def cli(self, script, *args, check=True):
        proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), '--root', self.root] + list(args),
                              capture_output=True, text=True, env=self.env)
        if check and proc.returncode:
            raise AssertionError('%s %s failed:\n%s%s' % (script, args, proc.stdout, proc.stderr))
        return proc

    def publish(self, *args):
        self.cli('release_tools.py', 'publish', '--no-previews', *args)
        self.serve()

    def rollback(self, release_id, *args):
        self.cli('release_tools.py', 'rollback', '--to', release_id, '--no-previews', *args)
        self.serve()

    def serve(self):
        self.server.routes.clear()
        base = os.path.join(self.root, 'public', 'content')
        for folder, _d, files in os.walk(base):
            for name in files:
                rel = os.path.relpath(os.path.join(folder, name), base).replace(os.sep, '/')
                ctype = 'application/json; charset=utf-8' if name.endswith('.json') else 'application/octet-stream'
                self.server.set(rel, open(os.path.join(folder, name), 'rb').read(), content_type=ctype,
                                headers={'Cache-Control': 'public, max-age=60, must-revalidate'})

    def manifest(self):
        return json.load(open(os.path.join(self.root, 'public', 'content', 'manifest.json')))


@pytest.fixture(scope='module')
def server(tmp_path_factory):
    srv = ContentServer(tmp_path_factory.mktemp('tls'))
    yield srv
    srv.stop()


@pytest.fixture
def site(tmp_path, server):
    return Site(tmp_path, server)


def config_text(server, **extra):
    values = {'enabled': True, 'base_url': server.base_url if server is not None else 'https://YOUR_OFFICIAL_DOMAIN/content/',
              'manifest_path': 'manifest.json', 'connect_timeout': 3, 'read_timeout': 3, 'max_retries': 1,
              'retry_backoff': 0.0, 'auto_update': True, 'check_on_startup': False, 'startup_delay': 0.0}
    values.update(extra)
    return json.dumps(values)


def new_game(tmp, server, **cfg):
    save_text = open(FIXTURE, encoding='utf-8').read()
    return Driver(make_workdir(tmp, save_text, {'data/online/content_config.json': config_text(server, **cfg)}))


def reopen(old, server=None, **cfg):
    workdir = old.workdir
    old.close()
    with open(os.path.join(workdir, 'data', 'online', 'content_config.json'), 'w', encoding='utf-8') as handle:
        handle.write(config_text(server, **cfg))
    return Driver(workdir)


def check(d, server):
    """One check + download, then let the game apply it (it is in the menu, so applying is safe)."""
    svc = d.shop.online
    svc.connection.client.ssl_context = server.ssl_context        # trust the test certificate; verification stays ON
    assert svc.request_check(download=True)
    wait_idle(svc)
    d.frames(4)
    return svc.snapshot()


def installed_files(d):
    out = {}
    base = os.path.join(d.workdir, 'downloaded_content', 'items')
    for folder, _d, files in os.walk(base):
        for name in files:
            out[name] = open(os.path.join(folder, name), 'rb').read()
    return out


def starter(site):
    site.put(bird('bird_alpha', 'Alpha Bird', 600))
    site.put(bird('bird_beta', 'Beta Bird', 900, rarity='epic', color=(150, 90, 255)))
    site.put(pipe('pipe_gold_test', 'Gold Test Pipe', 1500))
    site.publish()


# ------------------------------------------------------------------ 1-3: connect, manifest, items, shop
def test_game_connects_downloads_and_shows_the_content_in_the_shop(site, server, tmp_path):
    starter(site)
    d = new_game(tmp_path / 'g', server)
    try:
        d.frames(20)
        assert d.M.items.get('bird_alpha') is None                    # not there before the update
        snap = check(d, server)
        assert snap['state'] == 'UP_TO_DATE', snap
        assert snap['signature'] == 'unsigned'
        for item_id in ('bird_alpha', 'bird_beta', 'pipe_gold_test'):
            item = d.M.items.get(item_id)
            assert item is not None and item.remote
        assert d.M.items.get('bird_beta').rarity == 'epic' and d.M.items.get('bird_beta').price == {'coins': 900}
        birds = [e.id for e in d.M.catalog.entries('birds')]
        assert 'bird_alpha' in birds and 'bird_beta' in birds
        assert not d.M.inventory.owns('bird_alpha')                    # downloading never grants ownership
        assert 'NEW' in d.M.catalog.entry_for('item', 'bird_alpha').tags
        # the downloaded files are byte-identical to what the server published
        pub = os.path.join(site.root, 'public', 'content', 'items', 'birds', 'bird_alpha.json')
        assert installed_files(d)['bird_alpha.json'] == open(pub, 'rb').read()
    finally:
        d.close()


def test_preview_composes_and_purchase_equip_persist_offline(site, server, tmp_path):
    starter(site)
    d = new_game(tmp_path / 'g', server)
    try:
        d.frames(20)
        check(d, server)
        from systems.items.cosmetic_manager import resolve_loadout
        loadout = resolve_loadout({'bird_skin': ['bird_alpha']}, d.M.items, d.M.equipment.layers())
        skin = d.shop.runtime.skin_factory.compose(loadout)
        assert skin.frames and all(f.get_width() > 0 for f in skin.frames)           # the Shop preview path
        d.M.currency.credit('coins', 10000)
        assert d.M.purchases.buy_item('bird_alpha').ok and d.M.purchases.buy_item('pipe_gold_test').ok
        assert not d.M.purchases.buy_item('bird_alpha').ok                            # no duplicate purchase
        assert d.M.equipment.equip('bird_alpha').ok and d.M.equipment.equip('pipe_gold_test').ok
        d.frames(5)
        assert d.shop.runtime.loadout.skin.id == 'bird_alpha'
        d.shop.flush()
        server.routes.clear()                                                           # the server disappears
        d2 = reopen(d, server=None)                                                     # restart without any network
        try:
            d2.frames(30)
            assert d2.M.items.get('bird_alpha').remote and d2.M.items.get('bird_beta').remote   # cached content works offline
            assert d2.M.inventory.owns('bird_alpha') and d2.M.equipment.is_equipped('bird_alpha')
            assert d2.M.equipment.is_equipped('pipe_gold_test')
            assert d2.shop.runtime.loadout.skin.id == 'bird_alpha'
        finally:
            d2.close()
    finally:
        pass


# ------------------------------------------------------------------ preview accuracy: server PNG == game's own Shop icon
def test_server_previews_are_pixel_identical_to_the_games_shop_icons(site, server, tmp_path):
    site.put(bird('bird_p_blue', 'Blue', base='blue'))
    site.put(bird('bird_p_red', 'Red', base='red', color=(255, 90, 90)))
    site.put(bird('bird_p_yellow', 'Yellow', base='yellow', color=(120, 90, 255)))
    site.put(bird('bird_p_black', 'Black', base='black', color=(255, 140, 0)))
    site.put(bird('bird_p_ghost', 'Ghost', base='ghost', color=(120, 255, 200)))
    site.put(pipe('pipe_p_gold', 'Gold'))
    site.publish()
    site.cli('render_previews.py')
    d = new_game(tmp_path / 'g', server)
    try:
        d.frames(20)
        check(d, server)
        icons = d.shop.ui.icons
        ids = ['bird_p_blue', 'bird_p_red', 'bird_p_yellow', 'bird_p_black', 'bird_p_ghost', 'pipe_p_gold']
        for item_id in ids:
            game_icon = icons.icon(d.M.items.get(item_id), 3)
            server_icon = pygame.image.load(os.path.join(site.root, 'public', 'previews', item_id + '.icon.png'))
            assert game_icon.get_size() == server_icon.get_size()
            assert pygame.image.tostring(game_icon.convert_alpha(), 'RGBA') == pygame.image.tostring(server_icon.convert_alpha(), 'RGBA'), item_id
    finally:
        d.close()


# ------------------------------------------------------------------ integrity
def test_modified_item_is_refused_by_the_games_sha256_check(site, server, tmp_path):
    starter(site)
    route = server.routes['/content/items/birds/bird_alpha.json']
    body = bytearray(route.body)
    body[body.index(b'600')] = ord('7')                       # same size, different content
    route.body = bytes(body)
    d = new_game(tmp_path / 'g', server)
    try:
        d.frames(10)
        snap = check(d, server)
        assert snap['state'] != 'UP_TO_DATE'
        assert d.M.items.get('bird_alpha') is None or d.M.items.get('bird_alpha').price != {'coins': 700}
        assert 'bird_alpha.json' not in installed_files(d) or installed_files(d)['bird_alpha.json'] != bytes(body)
    finally:
        d.close()


# ------------------------------------------------------------------ signatures
def make_key(tmp_path):
    out = tmp_path / 'keys'
    proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, 'release_tools.py'), 'generate-key', '--out', str(out)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return str(out / 'private.key'), proc.stdout.strip().splitlines()[-1].strip()


def test_signed_manifest_is_verified_and_bad_signatures_are_rejected(site, server, tmp_path):
    key_file, public = make_key(tmp_path)
    site.configure_signing(public)
    site.put(bird('bird_alpha'))
    site.publish('--key-file', key_file)
    sig_path = '/content/signatures/manifest.sig'
    good_sig = server.routes[sig_path].body
    d = new_game(tmp_path / 'g1', server, public_key=public)
    try:
        d.frames(10)
        snap = check(d, server)
        assert snap['state'] == 'UP_TO_DATE' and snap['signature'] == 'verified'
        assert d.M.items.get('bird_alpha') is not None
    finally:
        d.close()
    cases = {'tampered signature': lambda: setattr(server.routes[sig_path], 'body', good_sig[:-1] + bytes([good_sig[-1] ^ 1])),
             'missing signature': lambda: server.routes.pop(sig_path)}
    for name, mutate in cases.items():
        site.serve()
        mutate()
        d = new_game(tmp_path / ('g_' + name.split()[0]), server, public_key=public)
        try:
            d.frames(10)
            snap = check(d, server)
            assert snap['state'] != 'UP_TO_DATE', name
            assert d.M.items.get('bird_alpha') is None, name
        finally:
            d.close()
    # signed by a DIFFERENT key (an attacker who controls the site but not the real private key)
    other_key, other_public = make_key(tmp_path / 'other')
    site.configure_signing(other_public)
    site.put(bird('bird_evil', 'Evil'))
    site.publish('--key-file', other_key)
    d = new_game(tmp_path / 'g_otherkey', server, public_key=public)
    try:
        d.frames(10)
        snap = check(d, server)
        assert snap['state'] != 'UP_TO_DATE' and d.M.items.get('bird_evil') is None
    finally:
        d.close()
    # unsigned release while the game demands signatures
    site.configure_signing('')
    site.put(bird('bird_evil2', 'Evil2'))
    site.publish()
    d = new_game(tmp_path / 'g_unsigned', server, public_key=public)
    try:
        d.frames(10)
        snap = check(d, server)
        assert snap['state'] != 'UP_TO_DATE' and d.M.items.get('bird_evil2') is None
    finally:
        d.close()


# ------------------------------------------------------------------ unpublish / withdrawal
def test_withdrawn_items_vanish_from_the_shop_but_owned_ones_are_kept(site, server, tmp_path):
    starter(site)
    d = new_game(tmp_path / 'g', server)
    try:
        d.frames(20)
        check(d, server)
        d.M.currency.credit('coins', 10000)
        assert d.M.purchases.buy_item('bird_alpha').ok and d.M.equipment.equip('bird_alpha').ok
        d.shop.flush()
        site.disable('bird_alpha', 'bird_beta')
        site.publish()
        snap = check(d, server)
        assert snap['state'] in ('UP_TO_DATE', 'UPDATE_AVAILABLE'), snap
        assert d.M.inventory.owns('bird_alpha') and d.M.equipment.is_equipped('bird_alpha')
        assert d.M.items.get('bird_alpha') is not None and d.shop.runtime.bird_skin() is not None
        d.shop.flush()
        d2 = reopen(d, server=None)
        try:
            d2.frames(30)
            assert d2.M.inventory.owns('bird_alpha') and d2.M.equipment.is_equipped('bird_alpha')
            assert d2.M.items.get('bird_beta') is None                          # not owned -> gone from the shop
            assert d2.M.items.get('pipe_gold_test') is not None                 # still published
        finally:
            d2.close()
    finally:
        pass


# ------------------------------------------------------------------ rollback
def test_rollback_release_reaches_the_game_as_an_update(site, server, tmp_path):
    site.put(bird('bird_alpha', coins=500))
    site.put(bird('bird_beta', 'Beta', coins=900))
    site.publish()                                                              # r0001
    site.put(bird('bird_alpha', coins=650))
    site.put(pipe('pipe_gold_test'))
    site.publish()                                                              # r0002
    d = new_game(tmp_path / 'g', server)
    try:
        d.frames(20)
        check(d, server)
        assert d.M.items.get('bird_alpha').price == {'coins': 650} and d.M.items.get('pipe_gold_test') is not None
        site.rollback('r0001')                                                  # r0003
        m = site.manifest()
        assert [e['version'] for e in m['content'] if e['id'] == 'bird_alpha'] == [3]
        snap = check(d, server)
        assert snap['state'] == 'UP_TO_DATE', snap
        assert d.M.items.get('bird_alpha').price == {'coins': 500}              # old content, delivered as version 3
        d.shop.flush()
        d2 = reopen(d, server=None)
        try:
            d2.frames(20)
            assert d2.M.items.get('pipe_gold_test') is None                     # did not exist in r0001, not owned
            assert d2.M.items.get('bird_alpha').price == {'coins': 500}
        finally:
            d2.close()
    finally:
        pass


# ------------------------------------------------------------------ server failures
@pytest.mark.parametrize('failure', ['http500', 'garbage', 'html', 'truncated', 'empty', 'missing_item', 'wrong_size'])
def test_server_failures_never_corrupt_installed_content(site, server, tmp_path, failure):
    starter(site)
    d = new_game(tmp_path / 'g', server)
    try:
        d.frames(20)
        assert check(d, server)['state'] == 'UP_TO_DATE'
        before = installed_files(d)
        d.M.currency.credit('coins', 5000)
        assert d.M.purchases.buy_item('bird_alpha').ok
        site.put(bird('bird_alpha', coins=777))
        site.put(bird('bird_gamma', 'Gamma'))
        site.publish()                                                          # a new release is available...
        route = server.routes['/content/manifest.json']
        if failure == 'http500':
            route.status = 500
        elif failure == 'garbage':
            route.body = b'\x00\x01 not json'
        elif failure == 'html':
            route.body, route.content_type = b'<html>captive portal</html>', 'text/html'
        elif failure == 'truncated':
            route.truncate = len(route.body) // 2
        elif failure == 'empty':
            route.body = b''
        elif failure == 'missing_item':
            server.routes.pop('/content/items/birds/bird_gamma.json')
        elif failure == 'wrong_size':
            server.routes['/content/items/birds/bird_gamma.json'].body += b' '
        snap = check(d, server)
        assert snap['state'] != 'UP_TO_DATE', failure
        assert installed_files(d).get('bird_alpha.json') == before['bird_alpha.json'] or failure in ('missing_item', 'wrong_size')
        assert d.M.inventory.owns('bird_alpha') and d.M.items.get('bird_beta') is not None
        assert d.M.items.get('bird_gamma') is None
        d.frames(10)                                                            # the game keeps running
        site.serve()                                                            # the server recovers
        snap = check(d, server)
        assert snap['state'] == 'UP_TO_DATE' and d.M.items.get('bird_gamma') is not None
        assert d.M.items.get('bird_alpha').price == {'coins': 777} and d.M.inventory.owns('bird_alpha')
    finally:
        d.close()
