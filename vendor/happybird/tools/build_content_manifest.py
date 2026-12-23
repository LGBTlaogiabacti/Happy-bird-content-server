#!/usr/bin/env python3
"""Publisher tool: build (and optionally sign) the content server's manifest.json.   Python 3.8+

    python tools/build_content_manifest.py <content_dir> --content-version 2.5.1
    python tools/build_content_manifest.py <content_dir> --content-version 2.5.1 --sign keys/private.key
    python tools/build_content_manifest.py --generate-key keys/        # writes private.key + prints the public key

<content_dir> is the folder you publish (it contains items/birds/*.json and items/pipes/*.json). The tool

  * validates every item with the SAME validator the game uses (a file the game would reject is not published),
  * computes SHA-256 and size of the exact bytes on disk,
  * keeps `version` / `enabled` / `minimum_game_version` of entries already in manifest.json, bumps `version` of
    changed files (hash changed) automatically, and adds new files at version 1,
  * lists files that disappeared as disabled instead of dropping them (so players who own them keep them),
  * writes manifest.json and, with --sign, signatures/manifest.sig (Ed25519, needs the `cryptography` package).

Disable an item without deleting its file:  --disable bird_emerald   (re-enable with --enable bird_emerald)
"""
import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from systems.online.content_validator import ContentRules, validate_item_bytes   # noqa: E402
from systems.online.states import OnlineError                                   # noqa: E402

KINDS = (('bird_skin', 'items/birds'), ('pipe_skin', 'items/pipes'))


def load_rules():
    try:
        from systems.shop.config import ShopConfig
        return ContentRules.from_shop_config(ShopConfig(os.path.join(ROOT, 'data')))
    except Exception:
        return ContentRules()


def build(content_dir, content_version, minimum_game_version, disable, enable, bump=True):
    rules = load_rules()
    manifest_path = os.path.join(content_dir, 'manifest.json')
    old = {}
    if os.path.exists(manifest_path):
        with open(manifest_path, 'r', encoding='utf-8') as handle:
            for e in json.load(handle).get('content', []):
                old[e['id']] = e
    entries, problems, seen = [], [], set()
    for kind, rel_dir in KINDS:
        folder = os.path.join(content_dir, *rel_dir.split('/'))
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if not name.endswith('.json'):
                problems.append('%s/%s: only .json files may be published' % (rel_dir, name))
                continue
            item_id = name[:-5]
            path = os.path.join(folder, name)
            with open(path, 'rb') as handle:
                raw = handle.read()
            previous = old.get(item_id, {})
            sha = hashlib.sha256(raw).hexdigest()
            version = int(previous.get('version', 1))
            if previous and previous.get('sha256') != sha and bump:
                version += 1
            try:
                validate_item_bytes(raw, item_id, kind, version, rules)
            except OnlineError as error:
                problems.append('%s: %s' % (name, error.detail or error.code))
                continue
            enabled = bool(previous.get('enabled', True))
            if item_id in disable:
                enabled = False
            if item_id in enable:
                enabled = True
            seen.add(item_id)
            entries.append({'id': item_id, 'type': kind, 'version': version, 'file': '%s/%s' % (rel_dir, name),
                            'sha256': sha, 'size': len(raw),
                            'minimum_game_version': previous.get('minimum_game_version', minimum_game_version),
                            'enabled': enabled})
    for item_id, e in old.items():                      # file removed from the folder: keep it listed as disabled
        if item_id not in seen and e.get('type') in dict(KINDS):
            e = dict(e, enabled=False)
            entries.append(e)
    manifest = {'manifest_version': 1, 'content_version': content_version,
                'last_updated': __import__('time').strftime('%Y-%m-%d'),
                'minimum_game_version': minimum_game_version, 'content': entries}
    return manifest, problems


def sign(content_dir, manifest_bytes, key_path):
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    with open(key_path, 'rb') as handle:
        key = load_pem_private_key(handle.read(), password=None)
    signature = key.sign(manifest_bytes)
    out = os.path.join(content_dir, 'signatures')
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'manifest.sig'), 'wb') as handle:
        handle.write(signature)
    return os.path.join(out, 'manifest.sig')


def generate_key(folder):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    os.makedirs(folder, exist_ok=True)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    path = os.path.join(folder, 'private.key')
    with open(path, 'wb') as handle:
        handle.write(pem)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    print('private key written to %s  (KEEP IT SECRET, never publish or commit it)' % path)
    print('public key (put in data/online/content_config.json as "public_key"):\n%s' % public.hex())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('content_dir', nargs='?')
    ap.add_argument('--content-version', default='2.5.0')
    ap.add_argument('--minimum-game-version', default='2.5.0')
    ap.add_argument('--sign', metavar='PRIVATE_KEY_PEM')
    ap.add_argument('--generate-key', metavar='FOLDER')
    ap.add_argument('--disable', action='append', default=[])
    ap.add_argument('--enable', action='append', default=[])
    ap.add_argument('--no-bump', action='store_true', help='do not raise the version of changed files')
    args = ap.parse_args(argv)
    if args.generate_key:
        generate_key(args.generate_key)
        return 0
    if not args.content_dir:
        ap.error('content_dir is required')
    manifest, problems = build(args.content_dir, args.content_version, args.minimum_game_version,
                               set(args.disable), set(args.enable), bump=not args.no_bump)
    for line in problems:
        print('REJECTED: ' + line)
    if problems:
        print('Nothing was written: fix the files above first.')
        return 1
    data = (json.dumps(manifest, indent=4) + '\n').encode('utf-8')
    with open(os.path.join(args.content_dir, 'manifest.json'), 'wb') as handle:
        handle.write(data)
    print('manifest.json: %d entries, content_version %s' % (len(manifest['content']), args.content_version))
    if args.sign:
        print('signature written to ' + sign(args.content_dir, data, args.sign))
    return 0


if __name__ == '__main__':
    sys.exit(main())
