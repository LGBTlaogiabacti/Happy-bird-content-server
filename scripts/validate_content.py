#!/usr/bin/env python3
"""Validate every item file in content/ with the game's own validator.  Exit code 1 when anything publishable is invalid.

    python scripts/validate_content.py [--report reports/validation.json] [--json]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hbcs.content import scan_source          # noqa: E402
from hbcs.project import Project, dumps, write_bytes_atomic   # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root')
    ap.add_argument('--report', help='write the JSON report to this path')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    project = Project(args.root)
    scan = scan_source(project)
    report = scan.to_report()
    if args.report:
        write_bytes_atomic(args.report, dumps(report))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        s = scan.summary()
        print('publishable: %(publishable_valid)d/%(publishable)d valid   drafts: %(drafts_valid)d/%(drafts)d valid' % s)
        for i in scan.items:
            print('  [%s] %-6s %-28s %s' % ('ok ' if i['valid'] else 'ERR', i['area'], i['id'], '; '.join(i['errors'])))
        for st in scan.stray:
            print('  [ERR] %s: %s' % (st['path'], st['problem']))
        for w in scan.warnings:
            print('  [warn] ' + w)
        print('RESULT: ' + ('valid' if scan.ok else 'INVALID (publishing is blocked)'))
    return 0 if scan.ok else 1


if __name__ == '__main__':
    sys.exit(main())
