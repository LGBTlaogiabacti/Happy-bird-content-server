#!/usr/bin/env python3
"""Release operations.  Every command exits non-zero on failure and never reports success it did not verify.

    release_tools.py publish [--content-version X.Y.Z] [--publisher NAME] [--source-commit SHA] [--no-previews]
    release_tools.py rollback --to r0003 [--check-only]
    release_tools.py mark-deployment --release r0004 --status verified|failed|unverified [--detail TEXT]
    release_tools.py refresh [--no-previews]          regenerate public/data, reports/ and previews from the current state
    release_tools.py list
    release_tools.py generate-key --out DIR           Ed25519 key pair; DIR must be OUTSIDE the repository
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hbcs import signing                    # noqa: E402
from hbcs.catalog import refresh_outputs    # noqa: E402
from hbcs.project import Project, ProjectError   # noqa: E402
from hbcs.releases import PublishError, build_release, check_rollback, mark_deployment, rollback   # noqa: E402


def gh_output(**values):
    path = os.environ.get('GITHUB_OUTPUT')
    if path:
        with open(path, 'a', encoding='utf-8') as handle:
            for k, v in values.items():
                handle.write('%s=%s\n' % (k, v))


def fail(error):
    print('ERROR: %s' % error)
    for line in getattr(error, 'details', []):
        print('  - ' + line)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('publish')
    p.add_argument('--content-version')
    p.add_argument('--publisher', default=os.environ.get('GITHUB_ACTOR', ''))
    p.add_argument('--source-commit', default=os.environ.get('GITHUB_SHA', ''))
    p.add_argument('--no-previews', action='store_true')
    p.add_argument('--key-file')
    p.add_argument('--force', action='store_true')
    r = sub.add_parser('rollback')
    r.add_argument('--to', required=True)
    r.add_argument('--check-only', action='store_true')
    r.add_argument('--publisher', default=os.environ.get('GITHUB_ACTOR', ''))
    r.add_argument('--source-commit', default=os.environ.get('GITHUB_SHA', ''))
    r.add_argument('--no-previews', action='store_true')
    r.add_argument('--key-file')
    m = sub.add_parser('mark-deployment')
    m.add_argument('--release', required=True)
    m.add_argument('--status', required=True)
    m.add_argument('--detail', default='')
    f = sub.add_parser('refresh')
    f.add_argument('--no-previews', action='store_true')
    sub.add_parser('list')
    g = sub.add_parser('generate-key')
    g.add_argument('--out', required=True)
    args = ap.parse_args(argv)
    project = Project(args.root)
    try:
        if args.cmd == 'publish':
            result = build_release(project, content_version=args.content_version, publisher=args.publisher,
                                   source_commit=args.source_commit, key_file=args.key_file, force=args.force)
            return _after_release(project, result, args)
        if args.cmd == 'rollback':
            if args.check_only:
                target, _snap, problems = check_rollback(project, args.to)
                for line in problems:
                    print('PROBLEM: ' + line)
                print('rollback to %s: %s' % (args.to, 'NOT possible' if problems else 'possible'))
                return 1 if problems else 0
            result = rollback(project, args.to, publisher=args.publisher, source_commit=args.source_commit, key_file=args.key_file)
            return _after_release(project, result, args)
        if args.cmd == 'mark-deployment':
            rec = mark_deployment(project, args.release, args.status, args.detail)
            refresh_outputs(project, with_previews=False)
            print('%s deployment: %s' % (rec['release_id'], rec['deployment']['status']))
            return 0
        if args.cmd == 'refresh':
            print(json.dumps(refresh_outputs(project, with_previews=not args.no_previews), indent=2))
            return 0
        if args.cmd == 'list':
            for rel in project.history()['releases']:
                print('%s  %-8s v%-8s %s  %d/%d items  sig:%-8s deploy:%s' % (
                    rel['release_id'], rel['type'], rel['content_version'], rel['created_at'], rel['items_enabled'],
                    rel['items_total'], rel['signature']['status'], rel['deployment']['status']))
            return 0
        if args.cmd == 'generate-key':
            repo = project.root
            out = os.path.abspath(args.out)
            if out == repo or out.startswith(repo + os.sep):
                print('ERROR: refusing to write a private key inside the repository; choose a folder outside it')
                return 1
            path, public = signing.generate(out)
            print('private key written to %s (keep it secret; store it as the CONTENT_SIGNING_KEY secret)' % path)
            print('public key (config/server.json "signing.public_key" and the game\'s data/online/content_config.json):\n%s' % public)
            return 0
    except (PublishError, ProjectError, signing.SigningError) as error:
        return fail(error)
    return 2


def _after_release(project, result, args):
    if result['status'] == 'unchanged':
        print('UNCHANGED: ' + result['message'])
        gh_output(status='unchanged', release_id='', manifest_sha256='')
        return 0
    rec = result['release']
    summary = refresh_outputs(project, with_previews=not args.no_previews)
    print('PUBLISHED %s  content_version %s  %d items (%d enabled)  signature: %s' % (
        rec['release_id'], rec['content_version'], rec['items_total'], rec['items_enabled'], rec['signature']['status']))
    for key, ids in rec['changes'].items():
        if ids:
            print('  %-11s %s' % (key, ', '.join(ids)))
    if summary['preview_failures']:
        print('  warning: previews failed for %s' % ', '.join(sorted(summary['preview_failures'])))
    gh_output(status='published', release_id=rec['release_id'], manifest_sha256=rec['manifest_sha256'],
              content_version=rec['content_version'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
