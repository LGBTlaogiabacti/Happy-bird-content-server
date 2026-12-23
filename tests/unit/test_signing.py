"""Ed25519 signing in the exact format the game verifies (signature over the exact manifest bytes, raw 64 bytes)."""
import json
import os

import pytest

from hbcs import game, signing
from hbcs.releases import PublishError, build_release
from hbcs.verify import verify_local


def keypair(tmp_path, name='k'):
    path, public = signing.generate(str(tmp_path / name))
    return path, public


def test_signed_release_verifies_with_the_games_own_function(env, tmp_path):
    key_file, public = keypair(tmp_path)
    env.set_config(signing={'enabled': True, 'public_key': public})
    env.bird('bird_a')
    result = build_release(env.project, key_file=key_file)
    assert result['release']['signature']['status'] == 'signed'
    out = env.project.channel_dir()
    manifest = open(os.path.join(out, 'manifest.json'), 'rb').read()
    sig = open(os.path.join(out, 'signatures', 'manifest.sig'), 'rb').read()
    assert len(sig) == 64                                           # raw 64-byte signature
    assert game.verify_signature(manifest, sig, public) == (True, '')
    assert verify_local(out, public, True).ok


def test_tampered_manifest_fails_signature(env, tmp_path):
    key_file, public = keypair(tmp_path)
    env.set_config(signing={'enabled': True, 'public_key': public})
    env.bird('bird_a')
    build_release(env.project, key_file=key_file)
    out = env.project.channel_dir()
    mpath = os.path.join(out, 'manifest.json')
    data = open(mpath, 'rb').read().replace(b'"2.5.0"', b'"2.5.9"', 1)
    open(mpath, 'wb').write(data)
    report = verify_local(out, public, True)
    assert not report.ok and any('signature' in e for e in report.errors)


def test_wrong_public_key_is_rejected(env, tmp_path):
    key_file, public = keypair(tmp_path)
    _other, other_public = keypair(tmp_path, 'k2')
    env.set_config(signing={'enabled': True, 'public_key': public})
    env.bird('bird_a')
    build_release(env.project, key_file=key_file)
    assert not verify_local(env.project.channel_dir(), other_public, True).ok


def test_signing_enabled_without_a_key_blocks_publishing(env):
    env.set_config(signing={'enabled': True, 'public_key': ''})
    env.bird('bird_a')
    os.environ.pop('CONTENT_SIGNING_KEY', None)
    with pytest.raises(PublishError):
        build_release(env.project)
    assert not os.path.exists(env.project.channel_dir())


def test_key_not_matching_configured_public_key_blocks_publishing(env, tmp_path):
    key_file, _public = keypair(tmp_path)
    _o, other_public = keypair(tmp_path, 'k2')
    env.set_config(signing={'enabled': True, 'public_key': other_public})
    env.bird('bird_a')
    with pytest.raises(PublishError):
        build_release(env.project, key_file=key_file)


def test_key_from_environment_variable(env, tmp_path, monkeypatch):
    key_file, public = keypair(tmp_path)
    monkeypatch.setenv('CONTENT_SIGNING_KEY', open(key_file).read().replace('\n', '\\n'))
    env.set_config(signing={'enabled': True, 'public_key': public})
    env.bird('bird_a')
    assert build_release(env.project)['release']['signature']['status'] == 'signed'


def test_stale_signature_is_removed_when_unsigned(env, tmp_path):
    key_file, public = keypair(tmp_path)
    env.set_config(signing={'enabled': True, 'public_key': public})
    env.bird('bird_a')
    build_release(env.project, key_file=key_file)
    env.set_config(signing={'enabled': False, 'public_key': ''})
    env.bird('bird_a', coins=999)
    build_release(env.project)
    assert not os.path.exists(os.path.join(env.project.channel_dir(), 'signatures', 'manifest.sig'))


def test_private_key_never_lands_in_published_output(env, tmp_path):
    key_file, public = keypair(tmp_path)
    env.set_config(signing={'enabled': True, 'public_key': public})
    env.bird('bird_a')
    build_release(env.project, key_file=key_file)
    pem = open(key_file, 'rb').read().split(b'\n')[1]
    for base, _d, files in os.walk(env.root):
        for f in files:
            assert pem not in open(os.path.join(base, f), 'rb').read()


def test_invalid_key_material_is_a_clear_error():
    with pytest.raises(signing.SigningError):
        signing.load_private_key('not a pem')


def test_generate_refuses_to_overwrite(tmp_path):
    signing.generate(str(tmp_path / 'k'))
    with pytest.raises(FileExistsError):
        signing.generate(str(tmp_path / 'k'))
