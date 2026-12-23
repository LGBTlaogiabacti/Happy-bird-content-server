#!/usr/bin/env python3
"""Preview the manifest the next release would contain (no files are written).  Use release_tools.py publish to release.

    python scripts/build_manifest.py [--content-version 2.5.3]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hbcs.project import Project          # noqa: E402
from hbcs.releases import PublishError, build_release   # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root')
    ap.add_argument('--content-version')
    ap.add_argument('--print-manifest', action='store_true')
    args = ap.parse_args(argv)
    try:
        result = build_release(Project(args.root), content_version=args.content_version, dry_run=True, force=True,
                               require_signing=False)
    except PublishError as error:
        print('ERROR: %s' % error)
        for line in error.details:
            print('  - ' + line)
        return 1
    print('content_version %s, %d entries' % (result['content_version'], result['items']))
    for key, ids in result['changes'].items():
        print('  %-11s %s' % (key, ', '.join(ids) or '-'))
    if args.print_manifest:
        print(json.dumps(result['manifest'], indent=4))
    return 0


if __name__ == '__main__':
    sys.exit(main())
