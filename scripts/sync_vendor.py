#!/usr/bin/env python3
"""Maintain vendor/happybird (the game modules this server reuses).

    sync_vendor.py --game PATH_TO_HappyBird_vX   copy the needed modules from the game source and rewrite VENDOR.json
    sync_vendor.py --check                       verify vendor/happybird still matches VENDOR.json (no edits, no tampering)
    sync_vendor.py --check --game PATH           also compare against the game source
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, 'vendor', 'happybird')
COPY = [('systems/__init__.py', 'file'), ('systems/version.py', 'file'), ('systems/common', 'dir'), ('systems/items', 'dir'),
        ('systems/online', 'dir'), ('systems/render', 'dir'), ('systems/shop', 'dir'), ('data/shop', 'dir'), ('data/items', 'dir'),
        ('data/online', 'dir'), ('tools/build_content_manifest.py', 'file')]
SPRITES = ['%sbird-%sflap.png' % (c, p) for c in ('blue', 'red', 'yellow') for p in ('up', 'mid', 'down')] + [
    'pipe-green.png', 'pipe-red.png', 'background-day.png', 'background-night.png']


def _png_rgba(path):
    """Decode an 8-bit, non-interlaced PNG to (width, height, RGBA bytes) with the standard library only."""
    data = open(path, 'rb').read()
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('not a PNG')
    pos, idat, plte, trns, ihdr = 8, [], b'', b'', None
    while pos < len(data):
        length, kind = struct.unpack('>I4s', data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b'IHDR':
            ihdr = struct.unpack('>IIBBBBB', body)
        elif kind == b'PLTE':
            plte = body
        elif kind == b'tRNS':
            trns = body
        elif kind == b'IDAT':
            idat.append(body)
        elif kind == b'IEND':
            break
    width, height, depth, ctype, _c, _f, interlace = ihdr
    if depth != 8 or interlace or ctype not in (0, 2, 3, 4, 6):
        raise ValueError('unsupported PNG variant')
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    stride = width * bpp
    raw = zlib.decompress(b''.join(idat))
    rows, prev = [], bytearray(stride)
    for y in range(height):
        ft = raw[y * (stride + 1)]
        cur = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = cur[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ft == 1:
                cur[i] = (cur[i] + a) & 255
            elif ft == 2:
                cur[i] = (cur[i] + b) & 255
            elif ft == 3:
                cur[i] = (cur[i] + (a + b) // 2) & 255
            elif ft == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                cur[i] = (cur[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(cur)
        prev = cur
    out = bytearray()
    for row in rows:
        for x in range(width):
            px = row[x * bpp:(x + 1) * bpp]
            if ctype == 6:
                out += px
            elif ctype == 2:
                out += px + b'\xff'
            elif ctype == 0:
                out += px * 3 + b'\xff'
            elif ctype == 4:
                out += px[:1] * 3 + px[1:]
            else:
                i = px[0]
                out += plte[i * 3:i * 3 + 3] + (bytes([trns[i]]) if i < len(trns) else b'\xff')
    return width, height, bytes(out)


def file_hash(path):
    """Bytes for code/data. PNGs are compared by decoded pixels (a tool may re-encode a PNG without changing any pixel).
    Standard library only: the vendor check must not need pygame."""
    if path.endswith('.png'):
        w, h, rgba = _png_rgba(path)
        return 'png:%dx%d:%s' % (w, h, hashlib.sha256(rgba).hexdigest())
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


def walk(base):
    out = {}
    for folder, _dirs, files in os.walk(base):
        if '__pycache__' in folder:
            continue
        for name in files:
            if name == 'VENDOR.json' or name.endswith('.pyc'):
                continue
            path = os.path.join(folder, name)
            out[os.path.relpath(path, base).replace(os.sep, '/')] = file_hash(path)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--game')
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args(argv)
    meta_path = os.path.join(VENDOR, 'VENDOR.json')
    if args.game and not args.check:
        game = os.path.abspath(args.game)
        shutil.rmtree(VENDOR, ignore_errors=True)
        for rel, kind in COPY:
            src, dst = os.path.join(game, rel), os.path.join(VENDOR, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            (shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__')) if kind == 'dir' else shutil.copy(src, dst))
        for name in SPRITES:
            dst = os.path.join(VENDOR, 'assets', 'sprites', name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy(os.path.join(game, 'assets', 'sprites', name), dst)
        version = open(os.path.join(game, 'systems', 'version.py'), encoding='utf-8').read().strip().splitlines()[-1]
        meta = {'source': 'Happy Bird game source', 'game_version_line': version, 'files': walk(VENDOR)}
        with open(meta_path, 'w', encoding='utf-8') as handle:
            json.dump(meta, handle, indent=2, sort_keys=True)
        print('vendored %d files' % len(meta['files']))
        return 0
    meta = json.load(open(meta_path, encoding='utf-8'))
    now = walk(VENDOR)
    problems = ['%s: %s' % (k, 'changed' if k in meta['files'] else 'unexpected') for k, v in now.items() if meta['files'].get(k) != v]
    problems += ['%s: missing' % k for k in meta['files'] if k not in now]
    if args.game:
        game = os.path.abspath(args.game)
        for rel, v in now.items():
            src = os.path.join(game, rel)
            if os.path.isfile(src) and file_hash(src) != v:
                problems.append('%s differs from the game source' % rel)
    for line in problems:
        print('PROBLEM ' + line)
    print('vendor/happybird: ' + ('OK (%d files)' % len(now) if not problems else 'MISMATCH'))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
