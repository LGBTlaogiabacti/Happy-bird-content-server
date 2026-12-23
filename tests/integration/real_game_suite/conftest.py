"""Conftest of the REAL GAME suite. It runs in its own pytest process (see ../test_real_game.py) so the game's helper
modules (tests/game_harness.py, tests/online_helpers.py of the Happy Bird source) can import `conftest.ROOT` from here."""
import os
import sys

GAME = os.environ['HAPPYBIRD_GAME_DIR']
ROOT = GAME                                         # what the game's harness expects from `conftest`
SERVER = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
for p in (os.path.join(GAME, 'tests'), GAME):
    if p not in sys.path:
        sys.path.insert(0, p)
os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
