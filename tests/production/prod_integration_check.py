#!/usr/bin/env python3
"""Production integration checks: the REAL game (v2.5.0 source, headless) against the LIVE production server.

This is NOT part of the automatic test suite (it needs the internet and production credentials for the admin checks).
Run it manually with a Python environment that has pygame + cryptography:

    HAPPYBIRD_GAME_DIR=/path/to/HappyBird_v2.5.0 \
      python tests/production/prod_integration_check.py --phase pre --json-out /tmp/prod_pre.json

`--phase pre` is run while the disposable probe item `bird_e2e_probe_1224` is published (release r0003). It keeps a
throw-away game folder under --state-dir so `--phase post` can later prove that an owner of the probe keeps it after
the rollback (the probe becomes disabled/withdrawn) while a fresh game only installs the 3 real items.

The script never prints passwords, cookies or CSRF tokens. It never changes production content: the admin section
only performs read-only/negative requests and a login/logout using the password file supplied with --admin-password-file.
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[2]
GAME_ROOT = Path(os.environ.get('HAPPYBIRD_GAME_DIR', str(Path.home() / 'GitHub/happybird_v2.5.0/HappyBird_v2.5.0'))).resolve()
PROD = 'https://happy-bird-server-content.netlify.app'
REPO = 'LGBTlaogiabacti/Happy-bird-content-server'
REPORTS_HISTORY = 'https://raw.githubusercontent.com/%s/reports/history.json' % REPO
PROBE = 'bird_e2e_probe_1224'
REAL_IDS = ('bird_emerald', 'bird_galaxy', 'pipe_gold')

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
sys.path.insert(0, str(GAME_ROOT / 'tests'))
sys.path.insert(0, str(GAME_ROOT))

from game_harness import Driver, make_workdir          # noqa: E402
from online_helpers import ContentServer, wait_idle    # noqa: E402

FIXTURE_SAVE = GAME_ROOT / 'tests' / 'fixtures' / 'save_v4_real.json'


class Blocked(Exception):
    pass


class Skip(Exception):
    pass


def http(url, method='GET', headers=None, data=None, timeout=45):
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={'User-Agent': 'HappyBird-Production-Integration-Check/1.0',
                                          'Accept-Encoding': 'identity', **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return {'status': res.status, 'headers': {k.lower(): v for k, v in res.headers.items()}, 'body': res.read()}
    except urllib.error.HTTPError as err:
        return {'status': err.code, 'headers': {k.lower(): v for k, v in err.headers.items()}, 'body': err.read()}


def header(res, name):
    return res['headers'].get(name.lower(), '')


def live_manifest_bytes():
    res = http(PROD + '/content/manifest.json')
    assert res['status'] == 200, 'GET manifest.json answered %s' % res['status']
    return res['body']


def live_snapshot():
    raw = live_manifest_bytes()
    manifest = json.loads(raw.decode('utf-8'))
    sig = http(PROD + '/content/signatures/manifest.sig')
    return raw, manifest, sig


def shipped_config():
    return json.loads((GAME_ROOT / 'data' / 'online' / 'content_config.json').read_text(encoding='utf-8'))


def write_config(workdir, cfg):
    with open(os.path.join(str(workdir), 'data', 'online', 'content_config.json'), 'w', encoding='utf-8') as handle:
        json.dump(cfg, handle, indent=4)
        handle.write('\n')


def write_default_config(workdir):
    shutil.copyfile(str(GAME_ROOT / 'data' / 'online' / 'content_config.json'),
                    os.path.join(str(workdir), 'data', 'online', 'content_config.json'))


def new_game(workroot, cfg_overrides=None):
    workroot = Path(workroot)
    if workroot.exists():
        shutil.rmtree(str(workroot))
    workroot.mkdir(parents=True)
    extra = None
    if cfg_overrides is not None:
        cfg = shipped_config()
        cfg.update(cfg_overrides)
        extra = {'data/online/content_config.json': json.dumps(cfg, indent=4)}
    return Driver(make_workdir(workroot, FIXTURE_SAVE.read_text(encoding='utf-8'), extra))


def reopen_game(old, cfg=None):
    workdir = old.workdir
    old.close()
    if cfg is not None:
        write_config(workdir, cfg)
    return Driver(workdir)


def wait_startup_download(d, timeout=90):
    d.frames(150)                                     # 2.5 simulated seconds: covers the 1.5 s startup delay
    wait_idle(d.shop.online, timeout)
    d.frames(10)


def remote_items(d):
    return sorted(i.id for i in d.M.items.all() if i.remote)


def installed_files(d):
    out = {}
    base = os.path.join(d.workdir, 'downloaded_content', 'items')
    for folder, _dirs, files in os.walk(base):
        for name in files:
            out[name] = open(os.path.join(folder, name), 'rb').read()
    return out


class Suite:
    def __init__(self):
        self.rows = []

    def run(self, sid, title, fn, direct=True):
        t0 = time.time()
        try:
            detail = fn()
            status = 'PASS'
        except Blocked as error:
            status, detail = 'BLOCKED', str(error)
        except Skip as error:
            status, detail = 'SKIP', str(error)
        except Exception as error:                    # noqa: BLE001 - a failing scenario is recorded, never hidden
            status, detail = 'FAIL', '%s: %s' % (type(error).__name__, error)
        row = {'id': sid, 'title': title, 'status': status, 'detail': str(detail or '')[:900],
               'seconds': round(time.time() - t0, 2), 'direct_production': direct}
        self.rows.append(row)
        print('[%s] %s %s -- %s' % (status, sid, title, row['detail']), flush=True)
        return status == 'PASS'

    def summary(self):
        counts = {}
        for row in self.rows:
            counts[row['status']] = counts.get(row['status'], 0) + 1
        return counts


def need(condition, message):
    if not condition:
        raise AssertionError(message)


# ======================================================================================================================
# Phase PRE: production with the disposable probe published
# ======================================================================================================================
def run_pre(suite, state_dir, args):
    state = {'phase': 'pre', 'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'production': PROD}
    ctx = {}
    admin_password = None
    if args.admin_password_file:
        path = Path(args.admin_password_file).expanduser()
        if path.is_file():
            admin_password = path.read_text(encoding='utf-8').strip()

    def g01():
        res = http(PROD + '/api/health')
        need(res['status'] == 200, 'health answered %s' % res['status'])
        body = json.loads(res['body'])
        need(body.get('ok') is True and body.get('admin_configured') is True, body)
        ctx['health'] = body
        return 'health=%s over HTTPS' % json.dumps(body, sort_keys=True)

    def g02():
        raw, manifest, sig = live_snapshot()
        need(manifest.get('manifest_version') == 1, 'bad manifest_version')
        need(isinstance(manifest.get('content'), list) and manifest['content'], 'empty content')
        raw_res = http(PROD + '/content/manifest.json')
        ctype = header(raw_res, 'content-type')
        cache = header(raw_res, 'cache-control')
        need('json' in ctype.lower(), 'manifest content-type=%r' % ctype)
        need('must-revalidate' in cache and 'immutable' not in cache, 'manifest cache-control=%r' % cache)
        need(sig['status'] == 200, 'signature HTTP %s' % sig['status'])
        need(len(sig['body']) == 64, 'signature length %d (expected raw 64 bytes)' % len(sig['body']))
        enabled = [e['id'] for e in manifest['content'] if e.get('enabled')]
        need(PROBE in enabled and set(REAL_IDS).issubset(set(enabled)), 'enabled=%r' % enabled)
        need(manifest.get('content_version') == '2.5.2', 'expected probe release 2.5.2, got %r' % manifest.get('content_version'))
        ctx['manifest_bytes'], ctx['manifest'], ctx['signature'] = raw, manifest, sig['body']
        ctx['live_version'] = manifest['content_version']
        hist = http(REPORTS_HISTORY)
        if hist['status'] == 200:
            h = json.loads(hist['body'])
            cur = next(r for r in h['releases'] if r['release_id'] == h['current'])
            need(cur['signature']['status'] == 'signed' and cur['deployment']['status'] == 'verified',
                 'current release signature/deployment=%s/%s' % (cur['signature']['status'], cur['deployment']['status']))
            need(cur['manifest_sha256'] == hashlib.sha256(raw).hexdigest(), 'release manifest hash differs from live')
            state['pre_release'] = {'id': cur['release_id'], 'content_version': cur['content_version'],
                                    'manifest_sha256': cur['manifest_sha256'], 'deployment': cur['deployment']['status']}
        else:
            state['pre_release'] = None
        return 'content_version=%s enabled=%s manifest_bytes=%d signature=64B cache=%s' % (
            manifest['content_version'], sorted(enabled), len(raw), cache)

    def g03():
        need('manifest_bytes' in ctx, 'G02 failed')
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        except ImportError:
            raise Skip('cryptography is not installed')
        cfg = shipped_config()
        key_hex = cfg.get('public_key', '')
        need(len(key_hex) == 64, 'shipped public_key is not 64 hex chars')
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex)).verify(ctx['signature'], ctx['manifest_bytes'])
        # also prove a single flipped byte is rejected with the same key
        tampered = bytearray(ctx['manifest_bytes'])
        tampered[-2] = ord(' ') if tampered[-2] != ord(' ') else ord('\n')
        rejected = False
        try:
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex)).verify(ctx['signature'], bytes(tampered))
        except Exception:
            rejected = True
        need(rejected, 'verification did not reject a modified manifest')
        return 'Ed25519 verified over %d exact manifest bytes with key %s...; modified copy rejected' % (
            len(ctx['manifest_bytes']), key_hex[:12])

    def g04():
        cfg = shipped_config()
        need(cfg.get('base_url') == PROD + '/content/', 'base_url=%r' % cfg.get('base_url'))
        need(cfg.get('enabled') is True, 'enabled is not true')
        need(cfg.get('require_signature') is True, 'require_signature is not true')
        need(len(cfg.get('public_key', '')) == 64, 'public_key missing')
        status = http(PROD + '/data/status.json')
        need(status['status'] == 200, 'status.json HTTP %s' % status['status'])
        st = json.loads(status['body'])
        need(st.get('signing', {}).get('configured_public_key') == cfg['public_key'], 'status.json key mismatch')
        need('YOUR_OFFICIAL_DOMAIN' not in json.dumps(cfg), 'placeholder domain still present')
        return 'base_url=%s key=%s... require_signature=true; status.json signing key matches' % (
            cfg['base_url'], cfg['public_key'][:12])

    def g05():
        if ctx.get('prod_failed'):
            raise Blocked('a previous production game scenario failed')
        workroot = Path(state_dir) / 'pre'
        t0 = time.time()
        d = new_game(workroot)                        # untouched shipped config: startup check + auto update
        ctx['prod'] = d
        ctx['prod_workdir'] = d.workdir
        ctx['prod_workroot'] = str(workroot / 'game')
        d.frames(150)
        ctx['startup_frames_seconds'] = round(time.time() - t0, 2)
        wait_idle(d.shop.online, 90)
        d.frames(10)
        snap = d.shop.online.snapshot()
        need(snap['state'] == 'UP_TO_DATE', 'state=%s message=%s failed=%s' % (snap['state'], snap['message'], snap['failed_count']))
        need(snap['signature'] == 'verified', 'signature mode=%r' % snap['signature'])
        need(snap['installed_version'] == ctx['live_version'], 'installed=%s live=%s' % (snap['installed_version'], ctx['live_version']))
        got = remote_items(d)
        need(got == sorted([PROBE] + list(REAL_IDS)), 'remote items=%r' % got)
        need(snap['failed_count'] == 0 and snap['quarantined_count'] == 0, 'failed/quarantined=%s/%s' % (
            snap['failed_count'], snap['quarantined_count']))
        ctx['snap_after_install'] = snap
        return 'startup auto-check installed %d items (%s), version %s, signature=verified, elapsed %.2fs' % (
            len(got), ', '.join(got), snap['installed_version'], time.time() - t0)

    def g06():
        need('startup_frames_seconds' in ctx, 'G05 failed')
        elapsed = ctx['startup_frames_seconds']
        need(elapsed < 15.0, '150 startup frames took %.2fs -- the frame loop appears to have been blocked' % elapsed)
        # prove the service was really doing a background startup check (configured, not placeholder)
        d = ctx['prod']
        need(d.shop.online.config.configured and not d.shop.online.config.placeholder, 'online config is not configured')
        return '150 frames (including the 1.5s startup trigger and background download) completed in %.2fs; game kept rendering' % elapsed

    def g07():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        files = installed_files(d)
        manifest = ctx['manifest']
        checked = 0
        for entry in manifest['content']:
            if not entry.get('enabled'):
                continue
            live = http(PROD + '/content/' + entry['file'])
            need(live['status'] == 200, '%s live HTTP %s' % (entry['id'], live['status']))
            need(len(live['body']) == entry['size'], '%s live size differs' % entry['id'])
            need(hashlib.sha256(live['body']).hexdigest() == entry['sha256'], '%s live hash differs' % entry['id'])
            name = os.path.basename(entry['file'])
            need(name in files, 'installed file missing: %s' % name)
            need(files[name] == live['body'], 'installed %s differs from production bytes' % name)
            checked += 1
        need(checked == 4, 'checked %d enabled items' % checked)
        installed_manifest = json.load(open(os.path.join(d.workdir, 'downloaded_content', 'manifest.json'), encoding='utf-8'))
        need(installed_manifest.get('content_version') == manifest['content_version'], 'cached manifest version differs')
        return '%d enabled item files are byte-identical to production (sha256 + size match the signed manifest)' % checked

    def g08():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        manifest = ctx['manifest']
        for entry in manifest['content']:
            if not entry.get('enabled'):
                continue
            raw = http(PROD + '/content/' + entry['file'])['body']
            remote = json.loads(raw.decode('utf-8'))
            item = d.M.items.get(entry['id'])
            need(item is not None and item.remote, '%s not registered as remote' % entry['id'])
            need(item.name == remote['name'], '%s name %r != %r' % (entry['id'], item.name, remote['name']))
            need(item.description == remote.get('description', ''), '%s description differs' % entry['id'])
            need(item.category == remote['category'], '%s category differs' % entry['id'])
            need(item.rarity == remote.get('rarity'), '%s rarity differs' % entry['id'])
            need(item.price == remote.get('price', {}), '%s price differs' % entry['id'])
        return 'all 4 items registered with production name/description/category/rarity/price'

    def g09():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        entry = d.M.catalog.entry_for('item', PROBE)
        need(entry is not None, 'probe has no catalog entry')
        need(entry.price == {'coins': 321}, 'probe price=%r' % (entry.price,))
        need('NEW' in entry.tags, 'probe catalog tags=%r (missing NEW)' % (entry.tags,))
        need(entry.status in ('buy', 'poor'), 'probe status=%r' % entry.status)
        need(not d.M.inventory.owns(PROBE), 'probe is owned before purchase')
        birds = [e.id for e in d.M.catalog.entries('birds')]
        need(PROBE in birds, 'probe not listed in birds category')
        return 'probe listed in birds shop (price=321 coins, status=%s, tags include NEW) and NOT owned automatically' % entry.status

    def g10():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        balance = d.M.currency.balance('coins')
        topup = max(0, 5000 - balance)
        if topup:
            d.M.currency.credit('coins', topup)
        before = d.M.currency.balance('coins')
        first = d.M.purchases.buy_item(PROBE)
        after = d.M.currency.balance('coins')
        need(first.ok, 'purchase failed: %s %s' % (first.code, first.message))
        need(before - after == 321, 'coins deducted %d, expected 321' % (before - after))
        need(d.M.inventory.owns(PROBE), 'inventory does not own probe after purchase')
        second = d.M.purchases.buy_item(PROBE)
        need(not second.ok, 'duplicate purchase unexpectedly succeeded')
        d.shop.flush()
        return 'bought %s for 321 coins (%d -> %d); owned=true; duplicate rejected (%s)' % (PROBE, before, after, second.code)

    def g11():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        result = d.M.equipment.equip(PROBE)
        need(result.ok, 'equip failed: %s %s' % (result.code, result.message))
        d.frames(4)
        need(d.M.equipment.is_equipped(PROBE), 'equipment does not report probe equipped')
        loadout = d.shop.runtime.loadout
        need(loadout is not None and loadout.skin is not None and loadout.skin.id == PROBE,
             'runtime loadout skin=%r' % (getattr(getattr(loadout, 'skin', None), 'id', None),))
        skin = d.shop.runtime.bird_skin()
        need(skin is not None and skin.frames, 'probe bird skin did not compose frames')
        d.shop.flush()
        return 'probe equipped; runtime loadout.skin.id=%s and composed %d bird frames' % (PROBE, len(skin.frames))

    def g12():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        before = d.M.currency.balance('coins')
        if before < 2000:
            d.M.currency.credit('coins', 2000)
            before = d.M.currency.balance('coins')
        result = d.M.purchases.buy_item('pipe_gold')
        need(result.ok, 'pipe purchase failed: %s %s' % (result.code, result.message))
        after = d.M.currency.balance('coins')
        need(before - after == 1500, 'pipe coins deducted %d, expected 1500' % (before - after))
        equip = d.M.equipment.equip('pipe_gold')
        need(equip.ok, 'pipe equip failed: %s' % equip.code)
        d.frames(4)
        loadout = d.shop.runtime.loadout
        need(loadout.pipe is not None and loadout.pipe.id == 'pipe_gold', 'runtime pipe=%r' % (
            getattr(loadout.pipe, 'id', None),))
        already_applied = loadout.pipe.id == 'pipe_gold' and d.g.assets.pipes.get('green') is not \
            d.shop.runtime.pipe_cache.original.get('green')
        need(d.shop.runtime.apply_world(force=True) is True, 'apply_world failed for the pipe skin')
        pipes = d.g.assets.pipes
        need(isinstance(pipes, dict) and 'green' in pipes and 'red' in pipes, 'pipe surfaces missing')
        need(pipes['green'].get_width() > 0 and pipes['red'].get_width() > 0, 'pipe surface has no pixels')
        need(pipes['green'] is not d.shop.runtime.pipe_cache.original['green'] and
             pipes['red'] is not d.shop.runtime.pipe_cache.original['red'],
             'pipe surfaces are still the original default art, not the gold skin')
        d.shop.flush()
        return 'bought pipe_gold for 1500 coins, equipped it (auto-applied=%s), recolored day+night pipe surfaces active' % already_applied

    def g13():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        runtime = d.shop.runtime
        skin = runtime.skin_factory.compose(runtime.loadout)
        need(skin.frames and all(frame.get_width() > 0 and frame.get_height() > 0 for frame in skin.frames),
             'composed probe bird has empty frames')
        pipes = runtime.pipe_cache.pipes_for(runtime.loadout.pipe)
        need(all(surface.get_width() > 0 and surface.get_height() > 0 for surface in pipes.values()),
             'preview pipe surfaces are empty')
        return 'shop preview composed %d probe bird frames and %d pipe surfaces with the real renderer' % (
            len(skin.frames), len(pipes))

    def g14():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        svc = d.shop.online
        before = svc.snapshot()
        revs_before = {i.id: i.revision for i in d.M.items.all() if i.remote}
        ok = svc.request_check(download=True)
        need(ok, 'request_check refused while up to date')
        wait_idle(svc, 45)
        d.frames(8)
        snap = svc.snapshot()
        need(snap['state'] == 'UP_TO_DATE', 'state=%s message=%s' % (snap['state'], snap['message']))
        need(snap['signature'] == 'verified', 'signature=%r' % snap['signature'])
        need(snap['installed_version'] == ctx['live_version'] and snap['latest_version'] == ctx['live_version'],
             'installed/latest=%s/%s' % (snap['installed_version'], snap['latest_version']))
        need(snap['installed_count'] == before['installed_count'] == 4, 'installed_count changed')
        revs_after = {i.id: i.revision for i in d.M.items.all() if i.remote}
        need(revs_after == revs_before, 'item revisions changed: %r -> %r' % (revs_before, revs_after))
        need(d.M.inventory.owns(PROBE) and d.M.equipment.is_equipped(PROBE), 'purchase/equipment lost')
        return 'second check: UP_TO_DATE, verified signature, version %s, 4 items unchanged, no duplicate registration' % ctx['live_version']

    def g15():
        need('prod' in ctx, 'G05 failed')
        d = ctx['prod']
        cfg = shipped_config()
        cfg['enabled'] = False
        off = reopen_game(d, cfg)
        ctx['prod'] = off
        try:
            off.frames(30)
            snap = off.shop.online.snapshot()
            need(snap['reason'] == 'disabled', 'offline reason=%r' % snap['reason'])
            need(snap['state'] == 'OFFLINE', 'offline state=%r' % snap['state'])
            need(remote_items(off) == sorted([PROBE] + list(REAL_IDS)), 'cached remote items=%r' % remote_items(off))
            need(off.M.inventory.owns(PROBE) and off.M.inventory.owns('pipe_gold'), 'ownership lost offline')
            need(off.M.equipment.is_equipped(PROBE) and off.M.equipment.is_equipped('pipe_gold'), 'equipment lost offline')
            need(off.shop.runtime.loadout.skin.id == PROBE, 'runtime skin not probe offline')
            need(off.shop.runtime.bird_skin() is not None, 'probe skin not composed offline')
            need(off.shop.online.request_check(download=True) is False, 'request_check accepted while disabled')
            off.frames(10)
            need(off.shop.online.snapshot()['reason'] == 'disabled', 'offline state changed after refused check')
            return 'with online disabled: 4 cached remote items, probe+pipe ownership and probe skin survive restart; network is refused'
        except Exception:
            ctx['prod_failed'] = True
            raise

    def g16():
        need('prod' in ctx and not ctx.get('prod_failed'), 'G15 failed')
        off = ctx['prod']
        import pygame
        off.g.on_key(pygame.K_b, 'b')
        off.frames(10)
        need(off.g.view == 'shop', 'shop did not open offline (view=%r)' % off.g.view)
        off.g.on_key(pygame.K_ESCAPE)
        off.frames(3)
        off.g.on_key(pygame.K_i, 'i')
        off.frames(10)
        need(off.g.view == 'inventory', 'inventory did not open offline (view=%r)' % off.g.view)
        off.g.on_key(pygame.K_ESCAPE)
        off.frames(3)
        need(off.g.view == 'game' and off.g.state == 'ready', 'menu not ready offline (view=%s state=%s)' % (off.g.view, off.g.state))
        off.start_run()
        need(off.g.state == 'play', 'run did not start offline')
        off.fly(2.0)
        off.finish_run()
        off.frames(60)
        off.g.on_action(flap=False)
        off.frames(60)
        need(off.g.state == 'ready', 'did not return to ready after offline run (state=%s)' % off.g.state)
        need(off.shop.runtime.loadout.skin.id == PROBE, 'probe skin lost during offline play')
        off.shop.flush()
        return 'offline: shop and inventory open, a real run (2.0s flied + finish) played and returned to ready with probe skin'

    def g17():
        need('prod' in ctx and not ctx.get('prod_failed'), 'G15 failed')
        off = ctx['prod']
        cfg = shipped_config()
        cfg['base_url'] = 'https://YOUR_OFFICIAL_DOMAIN/content/'
        game = reopen_game(off, cfg)
        ctx['prod'] = game
        try:
            game.frames(30)
            svc = game.shop.online
            snap = svc.snapshot()
            need(svc.config.placeholder is True, 'placeholder host not detected')
            need(snap['reason'] == 'not_configured' and snap['state'] == 'OFFLINE',
                 'placeholder state=%s reason=%s' % (snap['state'], snap['reason']))
            need('not configured' in snap['message'].lower(), 'placeholder message=%r' % snap['message'])
            need(svc.request_check(download=True) is False, 'placeholder endpoint accepted a check')
            need(remote_items(game) == sorted([PROBE] + list(REAL_IDS)), 'cached items missing with placeholder')
            need(game.M.inventory.owns(PROBE) and game.M.equipment.is_equipped(PROBE), 'owned/equipped probe lost')
            game.frames(10)
            return 'placeholder endpoint: config.placeholder=true, state=OFFLINE reason=not_configured, check refused, cached content still loads'
        finally:
            workdir = game.workdir
            game.shop.flush()
            game.close()
            ctx.pop('prod', None)
            write_default_config(workdir)         # restore the shipped production config for phase POST

    def g18():
        workroot = Path(state_dir) / 'manual'
        cfg = shipped_config()
        cfg['auto_update'] = False
        cfg['check_on_startup'] = False
        d = new_game(workroot, cfg)
        try:
            d.frames(20)
            need(remote_items(d) == [], 'remote items present before any check: %r' % remote_items(d))
            svc = d.shop.online
            need(svc.request_check() is True, 'check-only request refused')
            wait_idle(svc, 45)
            d.frames(8)
            snap = svc.snapshot()
            need(snap['state'] == 'UPDATE_AVAILABLE', 'after check-only state=%s' % snap['state'])
            pending = snap['pending']
            need(pending >= 4, 'pending=%s after check-only' % pending)
            need(remote_items(d) == [], 'items installed even though auto_update=false and only check requested')
            need(svc.request_check(download=True) is True, 'explicit download request refused')
            wait_idle(svc, 60)
            d.frames(10)
            snap = svc.snapshot()
            need(snap['state'] == 'UP_TO_DATE', 'after explicit download state=%s message=%s' % (snap['state'], snap['message']))
            need(snap['installed_version'] == ctx['live_version'] and snap['signature'] == 'verified',
                 'installed=%s signature=%s' % (snap['installed_version'], snap['signature']))
            need(remote_items(d) == sorted([PROBE] + list(REAL_IDS)), 'manual mode installed %r' % remote_items(d))
            ctx['manual'] = {
                'workdir': d.workdir, 'builtins': sorted(i.id for i in d.M.items.all() if not i.remote),
                'owned': sorted(d.M.inventory.owned_ids()), 'equipped': sorted(d.M.equipment.all_equipped_ids()),
                'save_keys': sorted(d.g.save.data.keys()), 'save_version': d.g.save.data.get('version'),
                'remote': remote_items(d), 'coins': d.M.currency.balance('coins'),
            }
            d.shop.flush()
            return 'manual mode: check-only reported UPDATE_AVAILABLE (pending=%d, 0 installed); explicit download installed 4 items, verified, version %s' % (
                pending, snap['installed_version'])
        finally:
            d.shop.flush()
            d.close()

    def g19():
        need('manual' in ctx, 'G18 failed')
        workroot = Path(state_dir) / 'baseline'
        d = new_game(workroot, {'enabled': False})
        try:
            d.frames(30)
            base = {
                'builtins': sorted(i.id for i in d.M.items.all() if not i.remote),
                'owned': sorted(d.M.inventory.owned_ids()), 'equipped': sorted(d.M.equipment.all_equipped_ids()),
                'save_keys': sorted(d.g.save.data.keys()), 'save_version': d.g.save.data.get('version'),
            }
        finally:
            d.shop.flush()
            d.close()
        man = ctx['manual']
        need(man['builtins'] == base['builtins'], 'built-in item ids changed after remote install')
        need(man['owned'] == base['owned'], 'owned items changed by a pure download: %r -> %r' % (base['owned'], man['owned']))
        need(man['equipped'] == base['equipped'], 'equipped items changed by a pure download')
        need(man['save_keys'] == base['save_keys'], 'save keys changed: %r -> %r' % (base['save_keys'], man['save_keys']))
        need(man['save_version'] == base['save_version'], 'save version changed: %r -> %r' % (base['save_version'], man['save_version']))
        return 'with the same save, a production download added 4 remote items while built-in items (%d), ownership (%d), equipment and save schema stayed identical' % (
            len(base['builtins']), len(base['owned']))

    def g20():
        need('manual' in ctx, 'G18 failed')
        cfg = shipped_config()
        cfg['base_url'] = 'https://YOUR_OFFICIAL_DOMAIN/content/'
        cfg['auto_update'] = False
        cfg['check_on_startup'] = False
        write_config(ctx['manual']['workdir'], cfg)
        game = Driver(ctx['manual']['workdir'])
        try:
            game.frames(30)
            snap = game.shop.online.snapshot()
            need(snap['reason'] == 'not_configured' and snap['state'] == 'OFFLINE',
                 'offline placeholder state=%s reason=%s' % (snap['state'], snap['reason']))
            need(remote_items(game) == sorted([PROBE] + list(REAL_IDS)), 'cached production items missing offline: %r' % remote_items(game))
            need(not game.M.inventory.owns(PROBE), 'probe unexpectedly owned')
            need(game.M.items.get(PROBE).remote and game.M.items.get('pipe_gold').remote, 'remote flags missing offline')
            game.start_run()
            game.fly(1.5)
            game.finish_run()
            game.frames(50)
            game.g.on_action(flap=False)
            game.frames(60)
            need(game.g.state == 'ready', 'offline run after fresh production install did not finish (state=%s)' % game.g.state)
            game.shop.flush()
            return 'manual-mode install cached 4 production items; with placeholder endpoint the game stays offline and a run still plays'
        finally:
            game.shop.flush()
            game.close()
            write_default_config(ctx['manual']['workdir'])

    # -- game <-> production (direct) ---------------------------------------------------------------------------------
    suite.run('G01', 'Production health endpoint over HTTPS', g01)
    suite.run('G02', 'Live manifest + Ed25519 signature endpoints, headers, release record', g02)
    suite.run('G03', 'Ed25519 signature verifies over exact live manifest with game public key', g03)
    suite.run('G04', 'Shipped game content_config points at production, requires signature, key matches server', g04)
    for sid, title, fn in [
        ('G05', 'Fresh real game: startup auto-check downloads & installs live content', g05),
        ('G06', 'Frame loop is not blocked while the startup check runs in background', g06),
        ('G07', 'Installed files are byte-identical to production and match signed hashes', g07),
        ('G08', 'Real game registers live item metadata (name/category/rarity/price)', g08),
        ('G09', 'Disposable probe appears in shop as NEW, purchasable, not owned', g09),
        ('G10', 'Purchase probe: coins deducted, ownership granted, duplicate refused', g10),
        ('G11', 'Equip probe: runtime loadout + composed bird skin', g11),
        ('G12', 'Purchase/equip pipe_gold: coins, loadout, recolored day/night pipe surfaces', g12),
        ('G13', 'Shop preview renderer composes probe bird and gold pipe', g13),
        ('G14', 'Second online check while up-to-date: verified, no re-download/duplicates', g14),
        ('G15', 'Offline restart (online disabled): cached content, ownership, probe skin survive', g15),
        ('G16', 'Offline gameplay: shop/inventory views + full play run with probe skin', g16),
        ('G17', 'Placeholder endpoint: no network check, cached content still available', g17),
        ('G18', 'Fresh game manual mode: check-only shows update, explicit download installs', g18),
        ('G19', 'Built-in content and existing save preserved after remote content install', g19),
        ('G20', 'Second fresh game: installed production content works offline', g20),
    ]:
        suite.run(sid, title, fn)

    # -- negative security scenarios on a local HTTPS mirror of the EXACT production bytes ---------------------------
    def mirror_setup():
        srv = ContentServer(tempfile.mkdtemp(prefix='hbcs-prod-mirror-', dir=state_dir))
        ctx['mirror'] = srv
        raw = ctx.get('manifest_bytes') or live_manifest_bytes()
        manifest = json.loads(raw.decode('utf-8'))
        items = {}
        for entry in manifest['content']:
            if entry.get('enabled'):
                res = http(PROD + '/content/' + entry['file'])
                need(res['status'] == 200, 'mirror fetch %s failed' % entry['id'])
                items[entry['file']] = res['body']
        return srv, raw, manifest, items

    def mirror_serve(srv, raw, items, sig=None, tamper=None):
        srv.routes.clear()
        del srv.hits[:]
        for rel, body in items.items():
            if tamper and rel == tamper[0]:
                body = tamper[1]
            srv.set(rel, body)
        srv.set('manifest.json', raw, content_type='application/json; charset=utf-8')
        if sig is not None:
            srv.set('signatures/manifest.sig', sig, content_type='application/octet-stream')

    def mirror_game(srv, workroot):
        cfg = shipped_config()
        cfg.update({'base_url': srv.base_url, 'connect_timeout': 3, 'read_timeout': 5, 'max_retries': 1,
                    'retry_backoff': 0.0, 'startup_delay': 0.0, 'auto_update': True, 'check_on_startup': False})
        d = new_game(workroot, cfg)
        d.shop.online.connection.client.ssl_context = srv.ssl_context   # trust the throw-away test certificate only
        return d

    def mirror_check(d):
        d.frames(10)
        need(d.shop.online.request_check(download=True) is True, 'mirror check refused')
        wait_idle(d.shop.online, 30)
        d.frames(8)
        return d.shop.online.snapshot()

    def s01():
        srv, raw, manifest, items = mirror_setup()
        tampered = raw.replace(b'"content_version": "2.5.2"', b'"content_version": "9.9.9"')
        need(tampered != raw, 'could not tamper manifest')
        mirror_serve(srv, tampered, items, ctx['signature'])
        d = mirror_game(srv, Path(state_dir) / 'mirror_tampered')
        try:
            snap = mirror_check(d)
            need(snap['state'] == 'FAILED', 'state=%s' % snap['state'])
            need('integrity verification failed' in snap['message'].lower(), 'message=%r' % snap['message'])
            need(remote_items(d) == [], 'items installed from tampered manifest: %r' % remote_items(d))
            need(not [h for h in srv.hits if '/items/' in h], 'item files requested despite rejected manifest: %r' % srv.hits)
            return 'tampered manifest (production signature no longer matches) -> FAILED "%s", no item requested/installed' % snap['message']
        finally:
            d.shop.flush()
            d.close()

    def s02():
        srv, raw, manifest, items = mirror_setup()
        mirror_serve(srv, raw, items, sig=None)
        d = mirror_game(srv, Path(state_dir) / 'mirror_nosig')
        try:
            snap = mirror_check(d)
            need(snap['state'] == 'FAILED', 'state=%s' % snap['state'])
            need('integrity verification failed' in snap['message'].lower(), 'message=%r' % snap['message'])
            need(remote_items(d) == [], 'items installed without signature')
            return 'missing signatures/manifest.sig with a key configured -> FAILED "%s", nothing installed' % snap['message']
        finally:
            d.shop.flush()
            d.close()

    def s03():
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        srv, raw, manifest, items = mirror_setup()
        wrong = Ed25519PrivateKey.generate()
        wrong_pub = wrong.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
        need(wrong_pub != shipped_config()['public_key'], 'generated the same key by accident')
        mirror_serve(srv, raw, items, sig=wrong.sign(raw))
        d = mirror_game(srv, Path(state_dir) / 'mirror_wrongkey')
        try:
            snap = mirror_check(d)
            need(snap['state'] == 'FAILED', 'state=%s' % snap['state'])
            need('integrity verification failed' in snap['message'].lower(), 'message=%r' % snap['message'])
            need(remote_items(d) == [], 'items installed with wrong-key signature')
            return 'manifest signed by a different Ed25519 key -> FAILED "%s", nothing installed' % snap['message']
        finally:
            d.shop.flush()
            d.close()

    def s04():
        srv, raw, manifest, items = mirror_setup()
        galaxy = next(e for e in manifest['content'] if e['id'] == 'bird_galaxy')
        original = items[galaxy['file']]
        tampered = original.replace(b'Galaxy', b'Tamper')
        need(tampered != original, 'could not tamper galaxy item')
        mirror_serve(srv, raw, items, sig=ctx['signature'], tamper=(galaxy['file'], tampered))
        d = mirror_game(srv, Path(state_dir) / 'mirror_baditem')
        try:
            snap = mirror_check(d)
            item = d.M.items.get('bird_galaxy')
            need(item is None or not item.remote, 'tampered bird_galaxy was accepted as a remote item')
            need(snap['state'] == 'FAILED' and snap['failed_count'] >= 1, 'state=%s failed=%s' % (snap['state'], snap['failed_count']))
            for installed in remote_items(d):
                need(installed != 'bird_galaxy', 'bird_galaxy present in installed set')
            history = [h for h in snap['history'] if h.get('id') == 'bird_galaxy'] if snap.get('history') else []
            return 'valid signed manifest + tampered bird_galaxy bytes -> game rejected it (state=%s, failed=%d, good items kept=%d), tampered item not active' % (
                snap['state'], snap['failed_count'], len(remote_items(d)))
        finally:
            d.shop.flush()
            d.close()

    for sid, title, fn in [
        ('S01', 'Tampered manifest bytes are rejected (signature mismatch)', s01),
        ('S02', 'Missing signature file is rejected when a key is configured', s02),
        ('S03', 'Manifest signed with a wrong Ed25519 key is rejected', s03),
        ('S04', 'Tampered item bytes are rejected by hash check (valid manifest/signature)', s04),
    ]:
        suite.run(sid, title, fn, direct=False)
    if 'mirror' in ctx:
        ctx['mirror'].stop()

    # -- production admin auth / API checks ---------------------------------------------------------------------------
    login_state = {}

    def a01():
        cases = [('GET', '/api/admin/data', None), ('GET', '/api/admin/runs', None),
                 ('GET', '/api/admin/preview?id=bird_emerald', None), ('GET', '/api/admin/verify', None),
                 ('POST', '/api/admin/dispatch', {'action': 'validate'})]
        for method, path, body in cases:
            data = json.dumps(body).encode() if body is not None else None
            headers = {'Content-Type': 'application/json'} if data is not None else {}
            res = http(PROD + path, method=method, headers=headers, data=data)
            need(res['status'] == 401, '%s %s answered %s (expected 401)' % (method, path, res['status']))
        return 'all 5 privileged endpoints answer 401 without a session (data, runs, preview, verify, dispatch)'

    def a02():
        page = http(PROD + '/admin/')
        need(page['status'] == 200, '/admin/ HTTP %s' % page['status'])
        html = page['body'].decode('utf-8', 'replace')
        need('admin.js' in html, 'admin page does not load admin.js')
        csp = header(page, 'content-security-policy')
        need('default-src' in csp, 'admin CSP missing: %r' % csp)
        js = http(PROD + '/admin/admin.js')
        need(js['status'] == 200, 'admin.js HTTP %s' % js['status'])
        text = js['body'].decode('utf-8', 'replace')
        need('manifest-preview' in text and 'Verify live site now' in text and '/api/admin/verify' in text,
             'admin.js lacks manifest preview / live verification UI')
        need('admin-verify' not in html, 'unexpected html content')
        return '/admin/ 200 (CSP present); admin.js 200 with manifest preview + "Verify live site now" + /api/admin/verify'

    def a03():
        if not admin_password:
            raise Skip('no admin password file supplied')
        body = json.dumps({'password': admin_password + '-wrong'}).encode()
        res = http(PROD + '/api/auth/login', method='POST',
                   headers={'Origin': PROD, 'Content-Type': 'application/json'}, data=body)
        need(res['status'] == 401, 'wrong password answered %s' % res['status'])
        need(b'wrong password' in res['body'], 'wrong password body=%r' % res['body'][:100])
        return 'wrong password: 401 "wrong password" (same-origin POST, 1 attempt only)'

    def a04():
        if not admin_password:
            raise Skip('no admin password file supplied')
        body = json.dumps({'password': admin_password}).encode()
        res = http(PROD + '/api/auth/login', method='POST',
                   headers={'Origin': PROD, 'Content-Type': 'application/json'}, data=body)
        need(res['status'] == 200, 'login answered %s: %s' % (res['status'], res['body'][:120]))
        payload = json.loads(res['body'])
        need(payload.get('ok') is True and payload.get('csrf') and payload.get('expires_in', 0) > 0, 'login payload incomplete')
        cookie_hdr = header(res, 'set-cookie')
        need(cookie_hdr.startswith('__Host-hbcs='), 'unexpected cookie name')
        flags = cookie_hdr.lower()
        need('httponly' in flags and 'secure' in flags and 'samesite=strict' in flags and 'path=/' in flags,
             'cookie flags incomplete: %s' % cookie_hdr.split('=')[0])
        token = cookie_hdr.split(';', 1)[0].split('=', 1)[1]
        login_state.update({'cookie': '__Host-hbcs=' + token, 'csrf': payload['csrf']})
        sess = http(PROD + '/api/auth/session', headers={'Cookie': login_state['cookie']})
        need(sess['status'] == 200, 'session HTTP %s' % sess['status'])
        sbody = json.loads(sess['body'])
        need(sbody.get('authenticated') is True and sbody.get('configured') is True, sbody)
        need(sbody.get('csrf') == login_state['csrf'], 'session csrf differs from login csrf')
        anon = http(PROD + '/api/auth/session')
        need(json.loads(anon['body']).get('authenticated') is False, 'anonymous session reported authenticated')
        return 'correct password: 200, HttpOnly+Secure+SameSite=Strict __Host cookie, CSRF bound to session; auth/session reports authenticated'

    def a05():
        if 'cookie' not in login_state:
            raise Skip('login (A04) did not succeed')
        h = ctx.get('health') or json.loads(http(PROD + '/api/health')['body'])
        gh_ready = bool(h.get('github_configured'))
        no_csrf = http(PROD + '/api/admin/dispatch', method='POST',
                       headers={'Cookie': login_state['cookie'], 'Origin': PROD, 'Content-Type': 'application/json'},
                       data=json.dumps({'action': 'validate'}).encode())
        need(no_csrf['status'] == 403, 'dispatch without CSRF answered %s (expected 403)' % no_csrf['status'])
        need(b'CSRF' in no_csrf['body'] or b'csrf' in no_csrf['body'], 'CSRF error body unexpected')
        results = {}
        for path in ('/api/admin/data', '/api/admin/runs', '/api/admin/verify'):
            r = http(PROD + path, headers={'Cookie': login_state['cookie']})
            results[path] = r['status']
            if not gh_ready:
                need(r['status'] == 503, '%s answered %s (expected 503 while GITHUB_TOKEN is not set)' % (path, r['status']))
                need(b'GitHub is not configured' in r['body'], '%s body unexpected' % path)
            else:
                need(r['status'] == 200, '%s answered %s with GitHub configured' % (path, r['status']))
        preview = http(PROD + '/api/admin/preview?id=not_a_real_id', headers={'Cookie': login_state['cookie']})
        if not gh_ready:
            need(preview['status'] == 503, 'preview answered %s' % preview['status'])
        ctx['gh_ready'] = gh_ready
        if not gh_ready:
            return 'CSRF missing -> 403 on dispatch; authenticated data/runs/verify/preview -> 503 "GitHub is not configured" (GITHUB_TOKEN not set yet)'
        data = json.loads(http(PROD + '/api/admin/data', headers={'Cookie': login_state['cookie']})['body'])
        need(data.get('ok') and data.get('live_manifest') and data.get('catalog'), 'admin data incomplete')
        verify = json.loads(http(PROD + '/api/admin/verify', headers={'Cookie': login_state['cookie']})['body'])
        need(verify.get('ok') is True and verify.get('checks'), 'verify endpoint did not pass: %r' % verify)
        return 'CSRF missing -> 403; authenticated data/runs/preview/verify all succeed and verify.ok=true'

    def a06():
        if 'cookie' not in login_state:
            raise Skip('login (A04) did not succeed')
        out = http(PROD + '/api/auth/logout', method='POST',
                   headers={'Cookie': login_state['cookie'], 'Origin': PROD})
        need(out['status'] == 200, 'logout HTTP %s' % out['status'])
        cleared = header(out, 'set-cookie').lower()
        need('max-age=0' in cleared, 'logout did not clear cookie: %r' % cleared[:80])
        forged = http(PROD + '/api/admin/data', headers={'Cookie': '__Host-hbcs=forged.signature'})
        need(forged['status'] == 401, 'forged cookie answered %s' % forged['status'])
        anon = http(PROD + '/api/admin/data')
        need(anon['status'] == 401, 'anonymous after logout answered %s' % anon['status'])
        return 'logout sets Max-Age=0 clear cookie; forged cookie and anonymous calls answer 401'

    for sid, title, fn in [
        ('A01', 'Anonymous calls to every privileged admin endpoint return 401', a01),
        ('A02', 'Admin page + admin.js served with CSP and new verification/manifest UI', a02),
        ('A03', 'Admin login with wrong password returns 401', a03),
        ('A04', 'Admin login sets secure cookie + session-bound CSRF; session endpoint works', a04),
        ('A05', 'CSRF enforced; authenticated GitHub-backed endpoints (503 until GITHUB_TOKEN set)', a05),
        ('A06', 'Logout clears cookie; forged/anonymous requests rejected', a06),
    ]:
        suite.run(sid, title, fn, direct=False)

    # Save state for the post-rollback phase
    state.update({
        'live_version': ctx.get('live_version'),
        'probe': PROBE,
        'real_ids': list(REAL_IDS),
        'pre_game_workdir': ctx.get('prod_workdir'),
        'manual_workdir': ctx.get('manual', {}).get('workdir'),
        'github_configured': ctx.get('gh_ready'),
        'health': ctx.get('health'),
    })
    return state


# ======================================================================================================================
# Phase POST: after the probe was withdrawn/rolled back (new signed release, 3 real items enabled)
# ======================================================================================================================
def run_post(suite, state_dir, args, pre_state):
    state = {'phase': 'post', 'started_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'production': PROD}
    ctx = {}

    def fetch_final():
        raw, manifest, sig = live_snapshot()
        enabled = [e['id'] for e in manifest['content'] if e.get('enabled')]
        by_id = {e['id']: e for e in manifest['content']}
        return raw, manifest, sig, enabled, by_id

    def r01():
        raw, manifest, sig, enabled, by_id = fetch_final()
        need(sig['status'] == 200 and len(sig['body']) == 64, 'signature endpoint bad: %s len=%d' % (sig['status'], len(sig['body'])))
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(shipped_config()['public_key'])).verify(sig['body'], raw)
        need(sorted(enabled) == sorted(REAL_IDS), 'enabled=%r (expected only the 3 real items)' % enabled)
        need(PROBE in by_id and by_id[PROBE].get('enabled') is False,
             'probe entry missing or not disabled: %r' % (by_id.get(PROBE),))
        pre_version = pre_state.get('live_version') or '2.5.2'
        need(manifest['content_version'] > pre_version, 'content_version %s did not advance beyond %s' % (
            manifest['content_version'], pre_version))
        hist = http(REPORTS_HISTORY)
        need(hist['status'] == 200, 'reports history HTTP %s' % hist['status'])
        h = json.loads(hist['body'])
        cur = next(r for r in h['releases'] if r['release_id'] == h['current'])
        need(cur['release_id'] != (pre_state.get('pre_release') or {}).get('id'), 'current release did not change')
        need(cur['type'] == 'rollback', 'current release type=%r (expected rollback)' % cur.get('type'))
        need(cur['manifest_sha256'] == hashlib.sha256(raw).hexdigest(), 'release manifest hash != live manifest')
        need(cur['signature']['status'] == 'signed' and cur['deployment']['status'] == 'verified',
             'release signature/deployment=%s/%s' % (cur['signature']['status'], cur['deployment']['status']))
        need(cur['items_enabled'] == 3 and cur['items_total'] == 4, 'release counts enabled=%s total=%s' % (
            cur['items_enabled'], cur['items_total']))
        ctx.update({'raw': raw, 'manifest': manifest, 'sig': sig['body'], 'enabled': enabled, 'by_id': by_id,
                    'release': cur, 'final_version': manifest['content_version']})
        return 'live release %s (%s of %s): content_version=%s, signed+verified, 3 enabled real items, probe listed enabled=false' % (
            cur['release_id'], cur['type'], cur.get('rollback_of'), manifest['content_version'])

    def r02():
        need('final_version' in ctx, 'R01 failed')
        workdir = pre_state.get('pre_game_workdir')
        need(workdir and os.path.isdir(workdir), 'pre-phase owned game folder is missing: %r' % workdir)
        write_default_config(workdir)                 # shipped production config again
        d = Driver(workdir)
        ctx['owner'] = d
        try:
            d.frames(150)
            wait_idle(d.shop.online, 90)
            d.frames(10)
            snap = d.shop.online.snapshot()
            need(snap['state'] == 'UP_TO_DATE', 'owner update state=%s message=%s' % (snap['state'], snap['message']))
            need(snap['signature'] == 'verified', 'signature=%r' % snap['signature'])
            need(snap['installed_version'] == ctx['final_version'], 'installed=%s final=%s' % (
                snap['installed_version'], ctx['final_version']))
            need(d.M.inventory.owns(PROBE), 'owner lost ownership of withdrawn probe')
            need(d.M.equipment.is_equipped(PROBE), 'owner lost equipped probe')
            need(d.shop.runtime.loadout.skin.id == PROBE, 'runtime skin after rollback=%r' % (
                getattr(getattr(d.shop.runtime.loadout, 'skin', None), 'id', None),))
            need(d.shop.runtime.bird_skin() is not None, 'probe skin no longer composes for its owner')
            need(d.M.items.get(PROBE) is not None, 'probe definition disappeared for its owner')
            for real_id in REAL_IDS:
                item = d.M.items.get(real_id)
                need(item is not None and item.remote, '%s missing after rollback update' % real_id)
            d.shop.flush()
            return 'pre-rollback owner upgraded 2.5.2 -> %s: signature verified; withdrawn probe kept, owned and equipped; 3 real items active' % ctx['final_version']
        except Exception:
            ctx['owner_failed'] = True
            raise

    def r03():
        need('owner' in ctx and not ctx.get('owner_failed'), 'R02 failed')
        d = ctx['owner']
        cfg = shipped_config()
        cfg['enabled'] = False
        off = reopen_game(d, cfg)
        ctx['owner'] = off
        try:
            off.frames(30)
            snap = off.shop.online.snapshot()
            need(snap['reason'] == 'disabled', 'offline reason=%r' % snap['reason'])
            need(off.M.inventory.owns(PROBE) and off.M.equipment.is_equipped(PROBE), 'owner probe lost offline')
            need(off.shop.runtime.loadout.skin.id == PROBE and off.shop.runtime.bird_skin() is not None,
                 'probe skin not usable offline after rollback')
            off.start_run()
            off.fly(1.5)
            off.finish_run()
            off.frames(50)
            off.g.on_action(flap=False)
            off.frames(60)
            need(off.g.state == 'ready', 'offline post-rollback run did not finish (state=%s)' % off.g.state)
            off.shop.flush()
            return 'owner offline after rollback: probe still owned/equipped and playable; full run completed without network'
        except Exception:
            ctx['owner_failed'] = True
            raise
        finally:
            workdir = off.workdir
            off.shop.flush()
            off.close()
            write_default_config(workdir)

    def r04():
        need('final_version' in ctx, 'R01 failed')
        workroot = Path(state_dir) / 'post_fresh'
        t0 = time.time()
        d = new_game(workroot)
        ctx['fresh'] = d
        try:
            d.frames(150)
            wait_idle(d.shop.online, 90)
            d.frames(10)
            snap = d.shop.online.snapshot()
            need(snap['state'] == 'UP_TO_DATE', 'fresh state=%s message=%s' % (snap['state'], snap['message']))
            need(snap['signature'] == 'verified' and snap['installed_version'] == ctx['final_version'],
                 'signature=%s installed=%s' % (snap['signature'], snap['installed_version']))
            got = remote_items(d)
            need(got == sorted(REAL_IDS), 'fresh game installed %r (expected only 3 real items)' % got)
            need(d.M.items.get(PROBE) is None, 'probe definition present for a fresh game')
            need(d.M.catalog.entry_for('item', PROBE) is None, 'probe listed in fresh shop catalog')
            need(d.shop.online.snapshot()['failed_count'] == 0, 'download failures present')
            ctx['fresh_workdir'] = d.workdir
            return 'fresh game installed only %d enabled real items (%s), signature verified, version %s; probe absent from items and shop (%.1fs)' % (
                len(got), ', '.join(got), snap['installed_version'], time.time() - t0)
        except Exception:
            ctx['fresh_failed'] = True
            raise
        finally:
            if ctx.get('fresh_failed'):
                d.shop.flush()
                d.close()

    def r05():
        if ctx.get('fresh_failed') or 'fresh_workdir' not in ctx:
            raise Blocked('R04 failed')
        d = ctx['fresh']
        d.shop.flush()
        d.close()
        cfg = shipped_config()
        cfg['base_url'] = 'https://YOUR_OFFICIAL_DOMAIN/content/'
        write_config(ctx['fresh_workdir'], cfg)
        off = Driver(ctx['fresh_workdir'])
        try:
            off.frames(30)
            snap = off.shop.online.snapshot()
            need(snap['reason'] == 'not_configured', 'offline reason=%r' % snap['reason'])
            need(remote_items(off) == sorted(REAL_IDS), 'cached items offline=%r' % remote_items(off))
            need(off.M.items.get(PROBE) is None, 'probe appeared offline')
            off.start_run()
            off.fly(1.5)
            off.finish_run()
            off.frames(50)
            off.g.on_action(flap=False)
            off.frames(60)
            need(off.g.state == 'ready', 'offline fresh run did not finish (state=%s)' % off.g.state)
            off.shop.flush()
            return 'fresh final install: offline placeholder mode keeps 3 real items cached and a run plays to completion'
        finally:
            off.shop.flush()
            off.close()
            write_default_config(ctx['fresh_workdir'])

    def r06():
        need('final_version' in ctx, 'R01 failed')
        pre = pre_state.get('pre_manifest_entries') or {}
        for real_id in REAL_IDS:
            final_entry = ctx['by_id'][real_id]
            need(final_entry.get('enabled') is True, '%s disabled in final manifest' % real_id)
            if real_id in pre:
                need(final_entry['version'] >= pre[real_id]['version'],
                     '%s version downgraded %s -> %s' % (real_id, pre[real_id]['version'], final_entry['version']))
                need(final_entry['sha256'] == pre[real_id]['sha256'], '%s bytes changed unexpectedly' % real_id)
        probe_entry = ctx['by_id'][PROBE]
        if PROBE in pre:
            need(probe_entry['version'] >= pre[PROBE]['version'], 'probe version downgraded')
            need(probe_entry['sha256'] == pre[PROBE]['sha256'], 'probe bytes changed unexpectedly')
        need(probe_entry['enabled'] is False, 'probe not disabled')
        return 'no downgrade: content_version %s -> %s; real item versions/hashes unchanged; probe kept at version %s with enabled=false' % (
            pre_state.get('live_version'), ctx['final_version'], probe_entry['version'])

    for sid, title, fn in [
        ('R01', 'Final live release after rollback: signed, verified, 3 enabled items, probe disabled', r01),
        ('R02', 'Existing owner game updates to final release; withdrawn probe kept, owned and equipped', r02),
        ('R03', 'Existing owner game works offline after rollback (probe owned/equipped, full run)', r03),
        ('R04', 'Fresh game on final production installs only the 3 enabled real items; no probe', r04),
        ('R05', 'Fresh final install works offline (3 cached items, full run)', r05),
        ('R06', 'No downgrade: content version advanced, real item versions/hashes preserved, probe disabled', r06),
    ]:
        suite.run(sid, title, fn, direct=True)

    state.update({
        'final_version': ctx.get('final_version'),
        'final_release': ctx.get('release', {}).get('release_id') if ctx.get('release') else None,
        'enabled': ctx.get('enabled'),
    })
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--phase', choices=['pre', 'post'], required=True)
    parser.add_argument('--state-dir', default='/tmp/hbcs_prod_e2e_state')
    parser.add_argument('--json-out', default='')
    parser.add_argument('--admin-password-file', default=os.environ.get('HAPPYBIRD_ADMIN_PASSWORD_FILE', ''))
    args = parser.parse_args(argv)
    state_dir = Path(args.state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    state_file = state_dir / 'pre_state.json'
    suite = Suite()
    if args.phase == 'pre':
        state = run_pre(suite, state_dir, args)
        # remember manifest entry info for post-phase comparisons
        raw, manifest, _sig = live_snapshot()
        state['pre_manifest_entries'] = {e['id']: {'version': e['version'], 'sha256': e['sha256'], 'enabled': e['enabled']}
                                         for e in manifest['content']}
        state['summary'] = suite.summary()
        state_file.write_text(json.dumps(state, indent=2), encoding='utf-8')
    else:
        if not state_file.is_file():
            print('no pre-phase state at %s' % state_file, file=sys.stderr)
            return 2
        pre_state = json.loads(state_file.read_text(encoding='utf-8'))
        state = run_post(suite, state_dir, args, pre_state)
        state['summary'] = suite.summary()
        state['pre_summary'] = pre_state.get('summary')
    out = {'phase': args.phase, 'production': PROD, 'started_at': state.get('started_at'),
           'finished_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
           'summary': suite.summary(), 'scenarios': suite.rows, 'state': {k: v for k, v in state.items() if k != 'pre_manifest_entries'}}
    text = json.dumps(out, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text, encoding='utf-8')
        print('written %s' % args.json_out)
    counts = suite.summary()
    print('\nSUMMARY %s: %s' % (args.phase, ' '.join('%s=%d' % (k, counts[k]) for k in sorted(counts))))
    return 0 if not any(row['status'] == 'FAIL' for row in suite.rows) else 1


if __name__ == '__main__':
    sys.exit(main())
