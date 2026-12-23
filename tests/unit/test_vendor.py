import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_vendored_game_code_is_unmodified():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'scripts', 'sync_vendor.py'), '--check'], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def test_vendor_contains_the_modules_the_server_reuses():
    for rel in ('systems/online/content_validator.py', 'systems/online/manifest_manager.py', 'systems/online/signature.py',
                'tools/build_content_manifest.py', 'systems/render/skin_factory.py', 'data/items'):
        assert os.path.exists(os.path.join(ROOT, 'vendor', 'happybird', rel)), rel
