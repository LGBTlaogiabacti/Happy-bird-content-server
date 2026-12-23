"""Runs the real-game suite (tests/integration/real_game_suite) against the Happy Bird source in HAPPYBIRD_GAME_DIR.
Skipped when that variable is not set: the game source is not part of this repository."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = os.environ.get('HAPPYBIRD_GAME_DIR')


@pytest.mark.skipif(not GAME or not os.path.isdir(GAME), reason='set HAPPYBIRD_GAME_DIR to the Happy Bird v2.5.0 source folder')
def test_real_game_suite():
    suite = os.path.join(HERE, 'real_game_suite')
    proc = subprocess.run([sys.executable, '-m', 'pytest', suite, '-q', '-x', '-p', 'no:cacheprovider', '--rootdir', suite,
                           '--confcutdir', suite, '-c', os.path.join(suite, 'pytest.ini')], capture_output=True, text=True, env=dict(os.environ))
    print(proc.stdout[-6000:])
    assert proc.returncode == 0, proc.stdout[-6000:] + proc.stderr[-2000:]
