"""Manifest generation uses the game's own builder; the game's own parser must accept every result."""
import hashlib
import json
import os

import pytest

from hbcs import game
from hbcs.releases import PublishError, build_release, bump_patch, serialize_manifest
from conftest import bird

NOW = None


def publish(env, **kw):
    return build_release(env.project, require_signing=False, **kw)


def test_first_release_is_compatible_with_the_game_parser(env):
    env.bird('bird_a')
    env.pipe('pipe_a')
    result = publish(env)
    assert result['status'] == 'published' and result['release']['release_id'] == 'r0001'
    raw = open(os.path.join(env.project.channel_dir(), 'manifest.json'), 'rb').read()
    manifest = game.parse_manifest(raw, '2.5.0')                 # the game's real parser
    assert [e.id for e in manifest.installable()] == ['bird_a', 'pipe_a']
    assert manifest.content_version == '2.5.0' and manifest.minimum_game_version == '2.5.0'


def test_hashes_sizes_and_paths_match_the_files(env):
    env.bird('bird_a')
    publish(env)
    e = env.entry('bird_a')
    data = open(os.path.join(env.project.channel_dir(), e['file']), 'rb').read()
    assert e['file'] == 'items/birds/bird_a.json'
    assert e['sha256'] == hashlib.sha256(data).hexdigest() and e['size'] == len(data) and e['version'] == 1


def test_published_bytes_equal_source_bytes(env):
    path = env.bird('bird_a')
    publish(env)
    assert open(path, 'rb').read() == open(os.path.join(env.project.channel_dir(), 'items/birds/bird_a.json'), 'rb').read()


def test_unchanged_content_creates_no_release(env):
    env.bird('bird_a')
    publish(env)
    again = publish(env)
    assert again['status'] == 'unchanged'
    assert len(env.project.history()['releases']) == 1


def test_changed_file_bumps_item_version_and_content_version(env):
    env.bird('bird_a', coins=500)
    publish(env)
    env.bird('bird_a', coins=650)
    r = publish(env)['release']
    assert r['content_version'] == '2.5.1' and env.entry('bird_a')['version'] == 2
    assert r['changes']['updated'] == ['bird_a']


def test_new_item_starts_at_version_1_and_existing_versions_stay(env):
    env.bird('bird_a')
    publish(env)
    env.bird('bird_b')
    publish(env)
    assert env.entry('bird_a')['version'] == 1 and env.entry('bird_b')['version'] == 1


def test_disabling_withdraws_and_enabling_restores(env):
    env.bird('bird_a')
    env.bird('bird_b')
    publish(env)
    json.dump({'disabled': ['bird_a']}, open(env.project.disabled_file, 'w'))
    r = publish(env)['release']
    assert env.entry('bird_a')['enabled'] is False and r['changes']['withdrawn'] == ['bird_a']
    assert env.entry('bird_b')['enabled'] is True
    json.dump({'disabled': []}, open(env.project.disabled_file, 'w'))
    r = publish(env)['release']
    assert env.entry('bird_a')['enabled'] is True and r['changes']['reactivated'] == ['bird_a']


def test_removed_source_file_is_listed_as_disabled_not_dropped(env):
    path = env.bird('bird_a')
    env.bird('bird_b')
    publish(env)
    os.remove(path)
    publish(env)
    assert env.entry('bird_a')['enabled'] is False
    assert os.path.isfile(os.path.join(env.project.channel_dir(), 'items/birds/bird_a.json'))   # old URL stays available


def test_drafts_are_never_published(env):
    env.bird('bird_a')
    env.bird('bird_draft', area='drafts')
    publish(env)
    assert [e['id'] for e in env.manifest()['content']] == ['bird_a']
    assert not os.path.exists(os.path.join(env.project.channel_dir(), 'items/birds/bird_draft.json'))


def test_invalid_content_blocks_publishing_and_writes_nothing(env):
    env.bird('bird_a')
    env.put('items', 'birds', 'bird_bad', b'{')
    with pytest.raises(PublishError) as info:
        publish(env)
    assert info.value.details
    assert not os.path.exists(env.project.channel_dir())
    assert not os.path.exists(env.project.history_file)


def test_failed_publish_leaves_previous_release_intact(env):
    env.bird('bird_a')
    publish(env)
    before = open(os.path.join(env.project.channel_dir(), 'manifest.json'), 'rb').read()
    env.put('items', 'birds', 'bird_bad', b'{')
    with pytest.raises(PublishError):
        publish(env)
    assert open(os.path.join(env.project.channel_dir(), 'manifest.json'), 'rb').read() == before
    assert len(env.project.history()['releases']) == 1


def test_manifest_output_is_deterministic(env, tmp_path):
    from conftest import Env
    from hbcs.releases import utc_now
    import datetime
    fixed = datetime.datetime(2026, 12, 20, 9, 0, tzinfo=datetime.timezone.utc)
    other = Env(tmp_path / 'other')
    for e in (env, other):
        e.bird('bird_a')
        e.pipe('pipe_a')
        build_release(e.project, now=fixed, require_signing=False)
    a = open(os.path.join(env.project.channel_dir(), 'manifest.json'), 'rb').read()
    b = open(os.path.join(other.project.channel_dir(), 'manifest.json'), 'rb').read()
    assert a == b


def test_content_version_rules(env):
    env.bird('bird_a')
    publish(env, content_version='2.5.7')
    env.bird('bird_a', coins=900)
    with pytest.raises(PublishError):
        publish(env, content_version='2.5.7')            # not higher
    with pytest.raises(PublishError):
        publish(env, content_version='banana')
    assert publish(env, content_version='2.6.0')['release']['content_version'] == '2.6.0'


def test_bump_patch():
    assert bump_patch('2.5.9') == '2.5.10' and bump_patch('2.5') == '2.6'


def test_dry_run_writes_nothing(env):
    env.bird('bird_a')
    result = build_release(env.project, dry_run=True, require_signing=False)
    assert result['status'] == 'dry-run' and result['changes']['added'] == ['bird_a']
    assert not os.path.exists(env.project.channel_dir())


def test_manifest_limit_of_500_entries_is_enforced_by_the_game_parser(env):
    for i in range(501):
        env.put('items', 'birds', 'bird_n%03d' % i, bird('bird_n%03d' % i))
    with pytest.raises(PublishError):
        publish(env)


def test_serialization_matches_the_game_tool_format():
    assert serialize_manifest({'a': 1}) == b'{\n    "a": 1\n}\n'
