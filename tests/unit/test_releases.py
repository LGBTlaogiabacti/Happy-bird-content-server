"""Release history, deployment status transitions and rollback."""
import hashlib
import json
import os

import pytest

from hbcs import game
from hbcs.project import ProjectError
from hbcs.releases import PublishError, build_release, check_rollback, mark_deployment, rollback


def pub(env, **kw):
    return build_release(env.project, require_signing=False, **kw)


def sha(env, rel):
    return hashlib.sha256(open(os.path.join(env.project.channel_dir(), rel), 'rb').read()).hexdigest()


def scenario(env):
    """r0001: A(500) B | r0002: A(650) B C"""
    env.bird('bird_a', coins=500)
    env.bird('bird_b')
    pub(env)
    env.bird('bird_a', coins=650)
    env.pipe('pipe_c')
    pub(env)


def test_history_records_every_release(env):
    scenario(env)
    h = env.project.history()
    assert [r['release_id'] for r in h['releases']] == ['r0001', 'r0002'] and h['current'] == 'r0002'
    r = h['releases'][1]
    assert r['items_total'] == 3 and r['compatible_game_versions'] == '2.5.x' and r['signature']['status'] == 'unsigned'
    assert r['deployment']['status'] == 'pending'          # never claims a deployment that was not verified


def test_snapshots_are_complete_and_immutable(env):
    scenario(env)
    snap = os.path.join(env.project.releases, 'r0001')
    assert sorted(os.listdir(os.path.join(snap, 'items'))) == ['birds']
    old = open(os.path.join(snap, 'items/birds/bird_a.json'), 'rb').read()
    env.bird('bird_a', coins=999)
    pub(env)
    assert open(os.path.join(snap, 'items/birds/bird_a.json'), 'rb').read() == old


def test_deployment_status_transitions(env):
    scenario(env)
    mark_deployment(env.project, 'r0002', 'verified', 'ok')
    assert env.project.history()['releases'][1]['deployment']['status'] == 'verified'
    mark_deployment(env.project, 'r0002', 'failed', 'timeout')
    assert env.project.history()['releases'][1]['deployment']['status'] == 'failed'
    with pytest.raises(ProjectError):
        mark_deployment(env.project, 'r0002', 'success')
    with pytest.raises(ProjectError):
        mark_deployment(env.project, 'r9999', 'verified')


def test_rollback_creates_a_new_release_and_keeps_history(env):
    scenario(env)
    old_sha = sha(env, 'items/birds/bird_a.json')
    result = rollback(env.project, 'r0001', require_signing=False)
    rec = result['release']
    h = env.project.history()
    assert rec['release_id'] == 'r0003' and rec['type'] == 'rollback' and rec['rollback_of'] == 'r0001'
    assert [r['release_id'] for r in h['releases']] == ['r0001', 'r0002', 'r0003'] and h['current'] == 'r0003'
    # item A is back to the r0001 bytes but with a HIGHER version, because the game never downgrades
    r1 = json.load(open(os.path.join(env.project.releases, 'r0001', 'manifest.json')))
    r1a = next(e for e in r1['content'] if e['id'] == 'bird_a')
    assert env.entry('bird_a')['sha256'] == r1a['sha256'] != old_sha
    assert env.entry('bird_a')['version'] == 3 > r1a['version']
    # item C did not exist in r0001: withdrawn, never deleted, source parked as a draft
    assert env.entry('pipe_c')['enabled'] is False
    assert os.path.isfile(os.path.join(env.project.drafts, 'pipes', 'pipe_c.json'))
    assert not os.path.exists(os.path.join(env.project.items, 'pipes', 'pipe_c.json'))
    assert os.path.isfile(os.path.join(env.project.channel_dir(), 'items/pipes/pipe_c.json'))


def test_rollback_result_is_accepted_by_the_game_and_updates_clients(env):
    from hbcs.verify import verify_local
    scenario(env)
    rollback(env.project, 'r0001', require_signing=False)
    assert verify_local(env.project.channel_dir()).ok
    manifest = game.parse_manifest(open(os.path.join(env.project.channel_dir(), 'manifest.json'), 'rb').read(), '2.5.0')
    # simulate a client that installed r0002: bird_a v2 -> rollback offers v3
    plan = game.mod('systems.online.manifest_manager').plan_updates(
        manifest, {'bird_a': {'version': 2, 'sha256': env.entry('bird_a')['sha256'][::-1], 'status': 'active'},
                   'bird_b': {'version': 1, 'sha256': env.entry('bird_b')['sha256'], 'status': 'active'},
                   'pipe_c': {'version': 1, 'sha256': 'x' * 64, 'status': 'active'}})
    assert [e.id for e in plan.updated] == ['bird_a'] and plan.withdrawn == ['pipe_c']


def test_rollback_preserves_disabled_state_of_the_target(env):
    env.bird('bird_a')
    env.bird('bird_b')
    pub(env)
    json.dump({'disabled': ['bird_a']}, open(env.project.disabled_file, 'w'))
    pub(env)
    env.bird('bird_b', coins=777)
    pub(env)
    rollback(env.project, 'r0002', require_signing=False)
    assert env.entry('bird_a')['enabled'] is False and env.entry('bird_b')['enabled'] is True
    assert json.load(open(env.project.disabled_file)) == {'disabled': ['bird_a']}


def test_rollback_refuses_current_unknown_and_damaged_snapshots(env):
    scenario(env)
    with pytest.raises(PublishError):
        rollback(env.project, 'r0002', require_signing=False)
    with pytest.raises(PublishError):
        rollback(env.project, 'r0042', require_signing=False)
    os.remove(os.path.join(env.project.releases, 'r0001', 'items/birds/bird_b.json'))
    _t, _s, problems = check_rollback(env.project, 'r0001')
    assert any('no longer exists' in p for p in problems)
    with pytest.raises(PublishError):
        rollback(env.project, 'r0001', require_signing=False)
    assert len(env.project.history()['releases']) == 2          # nothing changed


def test_rollback_detects_a_tampered_snapshot(env):
    scenario(env)
    p = os.path.join(env.project.releases, 'r0001', 'items/birds/bird_a.json')
    open(p, 'ab').write(b' ')
    _t, _s, problems = check_rollback(env.project, 'r0001')
    assert any('does not match' in x for x in problems)


def test_failed_rollback_restores_the_source_tree(env, monkeypatch):
    scenario(env)
    before = {}
    for base, _d, files in os.walk(env.project.content):
        for f in files:
            before[os.path.join(base, f)] = open(os.path.join(base, f), 'rb').read()
    import hbcs.releases as rel

    def boom(*a, **k):
        raise PublishError('simulated failure')
    monkeypatch.setattr(rel, 'build_release', boom)
    with pytest.raises(PublishError):
        rollback(env.project, 'r0001', require_signing=False)
    after = {}
    for base, _d, files in os.walk(env.project.content):
        for f in files:
            after[os.path.join(base, f)] = open(os.path.join(base, f), 'rb').read()
    assert after == before and env.project.history()['current'] == 'r0002'


def test_rollback_then_publish_forward_again(env):
    scenario(env)
    rollback(env.project, 'r0001', require_signing=False)
    rollback(env.project, 'r0002', require_signing=False)         # roll "forward" to the state of r0002
    assert env.entry('bird_a')['version'] == 4 and env.entry('pipe_c')['enabled'] is True
    assert len(env.project.history()['releases']) == 4
