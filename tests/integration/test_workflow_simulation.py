"""Executes the SAME commands the publish workflow runs (scripts + git), against a local bare git remote and a local HTTP
server standing in for Netlify. This is a simulation: it is NOT a GitHub Actions run and no Netlify deploy is involved."""
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'tests'))
from conftest import bird   # noqa: E402

ENV = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t',
           GIT_COMMITTER_EMAIL='t@t')


def run(cmd, cwd, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=dict(ENV, **kw.pop('env', {})), **kw)


@pytest.fixture
def repo(tmp_path):
    work = tmp_path / 'work'
    shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns('node_modules', '.git', '__pycache__', 'reports', '.pytest_cache', '*.new', '*.old'))
    bare = tmp_path / 'remote.git'
    assert run(['git', 'init', '-q', '--bare', '-b', 'main', str(bare)], tmp_path).returncode == 0
    for cmd in (['git', 'init', '-q', '-b', 'main'], ['git', 'add', '-A'], ['git', 'commit', '-q', '-m', 'init'],
                ['git', 'remote', 'add', 'origin', str(bare)], ['git', 'push', '-q', '-u', 'origin', 'main']):
        r = run(cmd, work)
        assert r.returncode == 0, r.stderr
    return work, bare


def serve(directory):
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(directory), **k)   # noqa: E731
    handler.log_message = lambda *a: None
    httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def test_publish_commit_reports_branch_and_live_verification(repo, tmp_path):
    work, bare = repo
    (work / 'content' / 'items' / 'birds' / 'bird_wf.json').write_bytes(bird('bird_wf', 'Workflow Bird'))
    out = tmp_path / 'gh_output'
    steps = [
        ['python3', 'scripts/sync_vendor.py', '--check'],
        ['python3', 'scripts/validate_content.py'],
        ['python3', 'scripts/release_tools.py', 'publish'],
    ]
    for cmd in steps:
        r = run(cmd, work, env={'GITHUB_OUTPUT': str(out)})
        assert r.returncode == 0, (cmd, r.stdout, r.stderr)
    outputs = dict(line.split('=', 1) for line in out.read_text().splitlines())
    assert outputs['status'] == 'published' and outputs['release_id'] == 'r0002'
    for cmd in (['git', 'add', 'public', 'releases', 'content'], ['git', 'commit', '-q', '-m', 'Release r0002'], ['git', 'push', '-q']):
        assert run(cmd, work).returncode == 0
    # reports branch (the dashboard's data source)
    r = run(['bash', 'scripts/push_reports.sh'], work, env={'GITHUB_TOKEN': 'dummy', 'GITHUB_REPOSITORY': 'o/r', 'REPORTS_REMOTE': str(bare)})
    assert r.returncode == 0, r.stderr
    clone = tmp_path / 'reports_clone'
    assert run(['git', 'clone', '-q', '-b', 'reports', str(bare), str(clone)], tmp_path).returncode == 0
    files = sorted(p.name for p in clone.iterdir() if p.name != '.git')
    assert files == ['catalog_full.json', 'history.json', 'meta.json', 'previews', 'validation.json']
    catalog = json.load(open(clone / 'catalog_full.json'))
    ids = {i['id']: i['status'] for i in catalog['items']}
    assert ids['bird_wf'] == 'published' and ids['bird_dusk_ember'] == 'draft'
    meta = json.load(open(clone / 'meta.json'))
    head = run(['git', 'log', '-1', '--format=%H', '--', 'content'], work).stdout.strip()
    assert meta['content_commit'] == head
    assert (clone / 'previews' / 'bird_wf.png').exists() and (clone / 'previews' / 'bird_dusk_ember.png').exists()
    # draft previews must NOT be on the public site
    assert not (work / 'public' / 'previews' / 'bird_dusk_ember.png').exists()
    # "Netlify": serve public/ and verify the live content like the deploy-check job does
    httpd = serve(work / 'public')
    try:
        url = 'http://127.0.0.1:%d/content/' % httpd.server_address[1]
        r = run(['python3', 'scripts/verify_content.py', '--url', url, '--expected-sha', outputs['manifest_sha256'], '--allow-http'], work)
        assert r.returncode == 0, r.stdout + r.stderr
        r = run(['python3', 'scripts/verify_content.py', '--url', url, '--expected-sha', 'f' * 64, '--allow-http'], work)
        assert r.returncode == 1 and 'not the expected release' in r.stdout          # a stale deploy is reported as failure
    finally:
        httpd.shutdown()
    assert run(['python3', 'scripts/release_tools.py', 'mark-deployment', '--release', 'r0002', '--status', 'verified', '--detail', 'sim'], work).returncode == 0
    history = json.load(open(work / 'releases' / 'history.json'))
    assert history['releases'][1]['deployment']['status'] == 'verified' and history['releases'][0]['deployment']['status'] == 'pending'
    status = json.load(open(work / 'public' / 'data' / 'status.json'))
    assert status['current_release']['deployment']['status'] == 'verified' and status['counts']['enabled'] == 4


def test_failed_validation_stops_publishing_and_changes_nothing(repo):
    work, _bare = repo
    before = (work / 'public' / 'content' / 'manifest.json').read_bytes()
    (work / 'content' / 'items' / 'birds' / 'bird_broken.json').write_text('{ nope')
    assert run(['python3', 'scripts/validate_content.py'], work).returncode == 1
    r = run(['python3', 'scripts/release_tools.py', 'publish'], work)
    assert r.returncode == 1 and 'validation failed' in r.stdout
    assert (work / 'public' / 'content' / 'manifest.json').read_bytes() == before
    assert len(json.load(open(work / 'releases' / 'history.json'))['releases']) == 1


def test_rollback_via_cli_check_then_apply(repo):
    work, _bare = repo
    (work / 'content' / 'items' / 'birds' / 'bird_wf.json').write_bytes(bird('bird_wf'))
    assert run(['python3', 'scripts/release_tools.py', 'publish', '--no-previews'], work).returncode == 0
    assert run(['python3', 'scripts/release_tools.py', 'rollback', '--to', 'r0002', '--check-only'], work).returncode == 1     # current
    assert run(['python3', 'scripts/release_tools.py', 'rollback', '--to', 'r0001', '--check-only'], work).returncode == 0
    r = run(['python3', 'scripts/release_tools.py', 'rollback', '--to', 'r0001', '--no-previews'], work)
    assert r.returncode == 0, r.stdout + r.stderr
    m = json.load(open(work / 'public' / 'content' / 'manifest.json'))
    assert {e['id']: e['enabled'] for e in m['content']}['bird_wf'] is False
    assert run(['python3', 'scripts/verify_content.py', '--dir', 'public/content'], work).returncode == 0


def test_generate_key_refuses_to_write_inside_the_repository(repo, tmp_path):
    work, _ = repo
    assert run(['python3', 'scripts/release_tools.py', 'generate-key', '--out', str(work / 'keys')], work).returncode == 1
    r = run(['python3', 'scripts/release_tools.py', 'generate-key', '--out', str(tmp_path / 'outside')], work)
    assert r.returncode == 0 and len(r.stdout.strip().splitlines()[-1]) == 64
