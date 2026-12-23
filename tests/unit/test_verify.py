"""verify_local / verify_remote catch what would make the game refuse or corrupt content."""
import os

from hbcs.releases import build_release
from hbcs.verify import verify_local, verify_remote


def release(env):
    env.bird('bird_a')
    env.pipe('pipe_a')
    build_release(env.project, require_signing=False)
    return env.project.channel_dir()


def test_clean_release_verifies(env):
    r = verify_local(release(env))
    assert r.ok and r.info['enabled'] == 2 and r.info['signature'] == 'unsigned'


def test_modified_item_is_detected(env):
    out = release(env)
    open(os.path.join(out, 'items/birds/bird_a.json'), 'ab').write(b'\n')
    r = verify_local(out)
    assert not r.ok and any('SHA-256' in e or 'size' in e for e in r.errors)


def test_missing_enabled_file_is_detected(env):
    out = release(env)
    os.remove(os.path.join(out, 'items/pipes/pipe_a.json'))
    assert not verify_local(out).ok


def test_foreign_files_in_the_content_folder_are_errors(env):
    out = release(env)
    for rel, data in (('items/birds/evil.py', b'x'), ('payload.exe', b'MZ'), ('assets/x.png', b'p')):
        os.makedirs(os.path.dirname(os.path.join(out, rel)), exist_ok=True)
        open(os.path.join(out, rel), 'wb').write(data)
    r = verify_local(out)
    assert not r.ok and sum('not allowed' in e or 'unexpected folder' in e for e in r.errors) >= 3


def test_unreferenced_item_file_is_a_warning(env):
    out = release(env)
    open(os.path.join(out, 'items/birds/bird_zzz.json'), 'wb').write(b'{}')
    r = verify_local(out)
    assert r.ok and any('not referenced' in w for w in r.warnings)


def serve(out, headers=None, overrides=None):
    headers = headers or {'content-type': 'application/json', 'cache-control': 'public, max-age=60, must-revalidate'}
    overrides = overrides or {}

    def fetch(url):
        rel = url.split('/content/', 1)[1]
        if rel in overrides:
            return overrides[rel]
        path = os.path.join(out, *rel.split('/'))
        if not os.path.isfile(path):
            return 404, {}, b''
        return 200, headers, open(path, 'rb').read()
    return fetch


def test_remote_verification_passes_and_checks_expected_manifest(env):
    out = release(env)
    sha = verify_local(out).info['manifest_sha256']
    assert verify_remote('https://x.test/content/', sha, fetch=serve(out)).ok
    r = verify_remote('https://x.test/content/', 'f' * 64, fetch=serve(out))
    assert not r.ok and 'not the expected release' in r.errors[0]


def test_remote_rejects_html_and_http_and_immutable_manifest(env):
    out = release(env)
    html = {'content-type': 'text/html', 'cache-control': 'public'}
    assert not verify_remote('https://x.test/content/', fetch=serve(out, html)).ok
    assert not verify_remote('http://x.test/content/', fetch=serve(out)).ok
    immutable = {'content-type': 'application/json', 'cache-control': 'public, max-age=31536000, immutable'}
    assert not verify_remote('https://x.test/content/', fetch=serve(out, immutable)).ok


def test_remote_detects_a_modified_item_and_http_errors(env):
    out = release(env)
    r = verify_remote('https://x.test/content/', fetch=serve(out, overrides={'items/birds/bird_a.json': (200, {'content-type': 'application/json'}, b'{}')}))
    assert not r.ok
    r = verify_remote('https://x.test/content/', fetch=serve(out, overrides={'items/pipes/pipe_a.json': (503, {}, b'')}))
    assert not r.ok
    assert not verify_remote('https://x.test/content/', fetch=serve(out, overrides={'manifest.json': (500, {}, b'')})).ok


def test_missing_pygame_does_not_break_catalog_generation(env, monkeypatch):
    import sys
    from hbcs.catalog import refresh_outputs
    release(env)
    monkeypatch.setitem(sys.modules, 'hbcs.previews', None)          # import hbcs.previews now raises ImportError
    result = refresh_outputs(env.project, with_previews=True)
    assert '*' in result['preview_failures'] and result['public_items'] == 2
