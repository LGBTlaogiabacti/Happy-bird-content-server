#!/usr/bin/env python3
"""Regenerate previews, public/data/*.json and reports/*.json (needs pygame).  Options: --root PATH, --no-previews."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from release_tools import main    # noqa: E402


def run(argv):
    head, tail = [], []
    it = iter(argv)
    for a in it:
        if a == '--root':
            head += [a, next(it)]
        else:
            tail.append(a)
    return main(head + ['refresh'] + tail)


if __name__ == '__main__':
    sys.exit(run(sys.argv[1:]))
