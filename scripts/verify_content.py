#!/usr/bin/env python3
"""Verify published content like the game would: a local folder or a live site.

    python scripts/verify_content.py --dir public/content [--public-key HEX]
    python scripts/verify_content.py --url https://example.netlify.app/content/ --expected-sha <manifest sha256> --wait 600
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hbcs.project import Project          # noqa: E402
from hbcs.verify import verify_local, verify_remote   # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root')
    ap.add_argument('--dir')
    ap.add_argument('--url')
    ap.add_argument('--expected-sha')
    ap.add_argument('--public-key')
    ap.add_argument('--require-signature', action='store_true')
    ap.add_argument('--wait', type=int, default=0, help='keep retrying a remote check for this many seconds (deployment lag)')
    ap.add_argument('--interval', type=int, default=15)
    ap.add_argument('--allow-http', action='store_true', help='tests only')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args(argv)
    project = Project(args.root)
    cfg = project.server_config()['signing']
    key = args.public_key if args.public_key is not None else (cfg.get('public_key') if cfg.get('enabled') else '')
    require = args.require_signature or bool(cfg.get('enabled'))
    deadline = time.time() + args.wait
    while True:
        if args.url:
            report = verify_remote(args.url, args.expected_sha, key or '', require, allow_http=args.allow_http)
        else:
            report = verify_local(args.dir or project.channel_dir(), key or '', require)
        if report.ok or not args.url or time.time() >= deadline:
            break
        print('not ready (%s); retrying in %ds' % (report.errors[0], args.interval), file=sys.stderr)
        time.sleep(args.interval)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print('RESULT: ' + ('OK' if report.ok else 'FAILED'))
        for k, v in sorted(report.info.items()):
            print('  %s: %s' % (k, v))
        for line in report.errors:
            print('  ERROR ' + line)
        for line in report.warnings:
            print('  warn  ' + line)
    return 0 if report.ok else 1


if __name__ == '__main__':
    sys.exit(main())
