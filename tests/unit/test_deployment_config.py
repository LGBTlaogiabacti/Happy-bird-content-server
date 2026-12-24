"""Regression tests for the Netlify deployment failure (pip tried to build pygame from a root requirements.txt) and for the
rest of the deployment configuration. They check files and run the core tools with pygame made unimportable."""
import glob
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# files that make Netlify's build image install a Python runtime / pip packages when they are found at the repository root
NETLIFY_PYTHON_TRIGGERS = ['requirements.txt', 'requirements-dev.txt', 'Pipfile', 'Pipfile.lock', 'pyproject.toml', 'runtime.txt',
                           '.python-version', '.tool-versions', 'mise.toml', 'poetry.lock', 'uv.lock', 'setup.py', 'setup.cfg',
                           'environment.yml']


def read(rel):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as handle:
        return handle.read()


def test_no_python_dependency_manifest_at_the_repository_root():
    present = [n for n in os.listdir(ROOT) if n in NETLIFY_PYTHON_TRIGGERS or re.match(r'requirements.*\.txt$', n)]
    assert present == [], 'Netlify would install these during the build: %s' % present


def test_pygame_is_only_in_the_previews_requirements():
    def packages(rel):                                           # requirement lines only, comments ignored
        return '\n'.join(l for l in read(rel).lower().splitlines() if l.strip() and not l.lstrip().startswith('#'))
    core, dev, prev = (packages('scripts/requirements%s.txt' % n) for n in ('', '-dev', '-previews'))
    assert 'pygame' not in core and 'pygame' not in dev and 'cryptography' in core
    assert re.search(r'^pygame==\d', prev, re.M)
    assert 'pygame' not in read('package.json').lower() and 'pygame' not in read('package-lock.json').lower()
    assert 'pygame' not in packages('netlify.toml')              # comments may explain the history


def test_workflows_install_from_files_that_exist():
    wanted = set()
    for wf in glob.glob(os.path.join(ROOT, '.github', 'workflows', '*.yml')):
        for m in re.finditer(r'-r\s+(\S+)', open(wf).read()):
            wanted.add(m.group(1))
    assert wanted, 'workflows should install requirements'
    for rel in wanted:
        assert os.path.isfile(os.path.join(ROOT, rel)), rel
    assert not any(w in ('requirements.txt', 'requirements-dev.txt') for w in wanted)


@pytest.fixture(scope='module')
def toml():
    tomllib = pytest.importorskip('tomllib')                     # Python 3.11+
    with open(os.path.join(ROOT, 'netlify.toml'), 'rb') as handle:
        return tomllib.load(handle)


def test_netlify_build_is_static_with_functions(toml):
    build = toml['build']
    assert build['publish'] == 'public' and os.path.isdir(os.path.join(ROOT, 'public'))
    assert build['functions'] == 'netlify/functions' and os.path.isdir(os.path.join(ROOT, 'netlify', 'functions'))
    assert 'command' not in build                                # no build step: CI generates public/
    assert 'base' not in build
    assert build['environment']['NODE_VERSION'] == '22'
    assert not any('PYTHON' in k for k in build['environment'])  # Python is not needed at all
    assert 'redirects' not in toml                               # a catch-all would turn missing content into HTML 200


def test_netlify_headers_for_the_game(toml):
    rules = {h['for']: h['values'] for h in toml['headers']}
    manifest = rules['/content/manifest.json']
    assert manifest['Content-Type'].startswith('application/json')
    assert 'must-revalidate' in manifest['Cache-Control'] and 'immutable' not in manifest['Cache-Control']
    for path in ('/content/items/*', '/content/metadata/*'):
        assert rules[path]['Content-Type'].startswith('application/json') and 'immutable' not in rules[path]['Cache-Control']
    assert rules['/content/signatures/*']['Content-Type'] == 'application/octet-stream'
    assert rules['/admin/*']['Cache-Control'] == 'no-store' and rules['/api/*']['Cache-Control'] == 'no-store'
    csp = rules['/*']['Content-Security-Policy']
    assert "default-src 'self'" in csp and 'unsafe-inline' not in csp and 'unsafe-eval' not in csp
    assert rules['/*']['X-Content-Type-Options'] == 'nosniff'
    assert 'SECRETS_SCAN_ENABLED' not in str(toml) and 'SECRETS_SCAN_OMIT' not in str(toml)


def test_every_function_has_a_statically_analysable_route():
    files = sorted(glob.glob(os.path.join(ROOT, 'netlify', 'functions', '*.mjs')))
    assert len(files) == 9
    paths = []
    for f in files:
        src = open(f, encoding='utf-8').read()
        m = re.search(r"^export const config = \{ path: '(/api/[a-z/-]+)' \};$", src, re.M)
        assert m, '%s needs a literal "export const config = { path: ... }" (Netlify reads it statically)' % os.path.basename(f)
        assert re.search(r'^export default async', src, re.M), f
        paths.append(m.group(1))
    assert len(paths) == len(set(paths))
    assert set(paths) == {'/api/admin/data', '/api/admin/dispatch', '/api/admin/preview', '/api/admin/runs', '/api/admin/verify',
                          '/api/auth/login', '/api/auth/logout', '/api/auth/session', '/api/health'}


def test_public_pages_reference_existing_files_and_use_no_inline_code():
    for page in ('public/index.html', 'public/admin/index.html', 'public/404.html'):
        html = read(page)
        assert not re.search(r'<script(?![^>]*\bsrc=)[^>]*>', html) and not re.search(r'\son\w+=|\sstyle=', html), page
        for ref in re.findall(r'(?:src|href)="(/[^"#?]*)"', html):
            assert os.path.exists(os.path.join(ROOT, 'public', ref.lstrip('/'))), (page, ref)


# ---------------------------------------------------------------------------------------------------------------------
# The core tools must work with pygame unimportable (this is what Netlify-like / minimal environments look like).
@pytest.fixture
def blocked(tmp_path):
    shim = tmp_path / 'shim' / 'pygame'
    shim.mkdir(parents=True)
    (shim / '__init__.py').write_text("raise ImportError('pygame is blocked: the core tools must not need it')\n")
    return dict(os.environ, PYTHONPATH=str(tmp_path / 'shim'))


def run(args, cwd, env):
    return subprocess.run([sys.executable] + args, cwd=cwd, env=env, capture_output=True, text=True)


def test_core_tools_run_without_pygame(tmp_path, blocked):
    work = tmp_path / 'work'
    shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns('node_modules', '.git', '__pycache__', 'reports', '.pytest_cache'))
    # Run the unsigned steps without the deployed project's signing secret injected, then enable signing explicitly.
    import json
    cfg_path = work / 'config' / 'server.json'
    cfg = json.load(open(cfg_path))
    cfg['signing'] = {'enabled': False, 'public_key': ''}
    json.dump(cfg, open(cfg_path, 'w'))
    probe = run(['-c', 'import pygame'], str(work), blocked)
    assert probe.returncode != 0, 'the shim must really block pygame'
    steps = [['scripts/sync_vendor.py', '--check'], ['scripts/validate_content.py'], ['scripts/build_manifest.py'],
             ['scripts/verify_content.py', '--dir', 'public/content']]
    for step in steps:
        r = run(step, str(work), blocked)
        assert r.returncode == 0, (step, r.stdout, r.stderr)
    (work / 'content' / 'items' / 'birds' / 'bird_nopg.json').write_text(open(work / 'content' / 'items' / 'birds' / 'bird_emerald.json').read().replace('bird_emerald', 'bird_nopg').replace('Emerald', 'NoPg'))
    r = run(['scripts/release_tools.py', 'publish', '--no-previews'], str(work), blocked)
    assert r.returncode == 0 and 'PUBLISHED' in r.stdout, r.stdout + r.stderr
    r = run(['scripts/release_tools.py', 'rollback', '--to', 'r0001', '--no-previews'], str(work), blocked)
    assert r.returncode == 0, r.stdout + r.stderr
    assert run(['scripts/verify_content.py', '--dir', 'public/content'], str(work), blocked).returncode == 0
    # signing also works without pygame: enable it with a generated key, then publish a new item
    key = tmp_path / 'keys'
    r = run(['scripts/release_tools.py', 'generate-key', '--out', str(key)], str(work), blocked)
    assert r.returncode == 0, r.stdout + r.stderr
    public = r.stdout.strip().splitlines()[-1].strip()
    cfg['signing'] = {'enabled': True, 'public_key': public}
    json.dump(cfg, open(cfg_path, 'w'))
    (work / 'content' / 'items' / 'birds' / 'bird_signed_nopg.json').write_text(
        open(work / 'content' / 'items' / 'birds' / 'bird_emerald.json').read().replace('bird_emerald', 'bird_signed_nopg').replace('Emerald', 'SignedNoPg'))
    r = run(['scripts/release_tools.py', 'publish', '--no-previews', '--key-file', str(key / 'private.key')], str(work), blocked)
    assert r.returncode == 0 and 'signature: signed' in r.stdout, r.stdout + r.stderr
    r = run(['scripts/verify_content.py', '--dir', 'public/content'], str(work), blocked)
    assert r.returncode == 0 and 'signature: verified' in r.stdout, r.stdout + r.stderr


def test_publish_with_previews_degrades_gracefully_without_pygame(tmp_path, blocked):
    work = tmp_path / 'work'
    shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns('node_modules', '.git', '__pycache__', 'reports', '.pytest_cache'))
    r = run(['scripts/release_tools.py', 'refresh'], str(work), blocked)
    assert r.returncode == 0 and 'previews skipped' in r.stdout, r.stdout + r.stderr
