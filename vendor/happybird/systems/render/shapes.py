"""Small pixel-art shapes for badges, gameplay-item glyphs and item icons.

Every shape is drawn on a 16 x 16 canvas with pygame primitives, given a dark outline, and then enlarged with
nearest-neighbour scaling so it matches the chunky pixel look of the game. Shapes are cached.
"""
import math

import pygame

DARK = (84, 56, 71)
WHITE = (255, 255, 255)
SIZE = 16


def _star(c, n=5, outer=7.0, inner=3.2, rot=-math.pi / 2):
    pts = []
    for i in range(n * 2):
        r = outer if i % 2 == 0 else inner
        a = rot + math.pi * i / n
        pts.append((8 + r * math.cos(a), 8 + r * math.sin(a)))
    return pts


def _draw(name, canvas, m, d, extra):
    p = pygame.draw
    if name == 'star':
        p.polygon(canvas, m, _star(8))
        p.polygon(canvas, d, [(8, 8), (8, 1), (6, 6)])
    elif name == 'feather':
        p.polygon(canvas, m, [(13, 2), (14, 6), (11, 10), (6, 13), (3, 13), (3, 10), (6, 6), (10, 3)])
        p.line(canvas, d, (3, 13), (12, 4), 1)
    elif name == 'crown':
        p.polygon(canvas, m, [(2, 12), (1, 4), (5, 8), (8, 3), (11, 8), (15, 4), (14, 12)])
        p.rect(canvas, d, (2, 11, 12, 2))
        for x in (3, 8, 12):
            p.rect(canvas, WHITE, (x, 9, 1, 1))
    elif name == 'flame':
        p.polygon(canvas, m, [(8, 1), (12, 6), (13, 10), (11, 14), (5, 14), (3, 10), (5, 6), (6, 8)])
        p.polygon(canvas, extra, [(8, 7), (10, 10), (9, 13), (7, 13), (6, 10)])
    elif name == 'gem':
        p.polygon(canvas, m, [(4, 3), (12, 3), (15, 7), (8, 14), (1, 7)])
        p.polygon(canvas, d, [(8, 14), (15, 7), (11, 7)])
        p.line(canvas, WHITE, (4, 5), (6, 4), 1)
    elif name == 'clover':
        for cx, cy in ((5, 5), (11, 5), (5, 10), (11, 10)):
            p.circle(canvas, m, (cx, cy), 3)
        p.circle(canvas, d, (8, 8), 1)
        p.line(canvas, d, (8, 9), (10, 15), 1)
    elif name == 'shield':
        p.polygon(canvas, m, [(2, 2), (14, 2), (14, 8), (8, 15), (2, 8)])
        p.polygon(canvas, d, [(8, 2), (14, 2), (14, 8), (8, 15)])
        p.rect(canvas, WHITE, (4, 4, 2, 3))
    elif name == 'heart':
        p.circle(canvas, m, (5, 5), 3)
        p.circle(canvas, m, (10, 5), 3)
        p.polygon(canvas, m, [(2, 6), (13, 6), (8, 14)])
        p.rect(canvas, WHITE, (4, 3, 1, 2))
    elif name == 'coin':
        p.circle(canvas, m, (8, 8), 7)
        p.circle(canvas, d, (8, 8), 5, 1)
        p.rect(canvas, d, (7, 5, 2, 6))
        p.rect(canvas, WHITE, (4, 4, 1, 2))
    elif name == 'bolt':
        p.polygon(canvas, m, [(9, 1), (3, 9), (7, 9), (6, 15), (13, 6), (9, 6)])
    elif name == 'cloud':
        p.circle(canvas, m, (5, 9), 4)
        p.circle(canvas, m, (9, 6), 5)
        p.circle(canvas, m, (12, 10), 3)
        p.rect(canvas, m, (4, 9, 9, 4))
        p.rect(canvas, d, (4, 12, 9, 1))
    elif name == 'magnet':
        p.arc(canvas, m, (2, 1, 12, 14), 0, math.pi, 3)
        p.rect(canvas, m, (2, 7, 3, 5))
        p.rect(canvas, m, (11, 7, 3, 5))
        p.rect(canvas, extra, (2, 11, 3, 3))
        p.rect(canvas, WHITE, (11, 11, 3, 3))
    elif name == 'radar':
        p.circle(canvas, m, (8, 8), 7, 1)
        p.circle(canvas, m, (8, 8), 4, 1)
        p.line(canvas, d, (8, 8), (13, 4), 1)
        p.rect(canvas, extra, (10, 9, 2, 2))
    elif name == 'eye':
        p.ellipse(canvas, WHITE, (1, 4, 14, 8))
        p.ellipse(canvas, m, (1, 4, 14, 8), 1)
        p.circle(canvas, m, (8, 8), 3)
        p.rect(canvas, DARK, (7, 7, 2, 2))
    elif name == 'booster':
        p.polygon(canvas, m, [(8, 1), (14, 8), (10, 8), (10, 14), (6, 14), (6, 8), (2, 8)])
        p.polygon(canvas, d, [(8, 1), (14, 8), (10, 8), (10, 14), (8, 14)])
    elif name == 'bell':
        p.polygon(canvas, m, [(8, 1), (11, 3), (12, 9), (14, 12), (2, 12), (4, 9), (5, 3)])
        p.circle(canvas, d, (8, 13), 2)
        p.rect(canvas, WHITE, (5, 4, 1, 3))
    elif name == 'cart':
        p.rect(canvas, m, (3, 4, 11, 6))
        p.circle(canvas, d, (5, 13), 2)
        p.circle(canvas, d, (12, 13), 2)
    else:
        p.circle(canvas, m, (8, 8), 6)


_CACHE = {}


def make_shape(name, colors, scale=2):
    """A shape surface of (SIZE+2)*scale pixels. colors = [main, dark]; a third colour is an accent."""
    key = (name, tuple(tuple(c) for c in colors), scale)
    surf = _CACHE.get(key)
    if surf is not None:
        return surf
    main = tuple(colors[0])
    dark = tuple(colors[1]) if len(colors) > 1 else main
    extra = tuple(colors[2]) if len(colors) > 2 else (255, 120, 90)
    canvas = pygame.Surface((SIZE + 2, SIZE + 2), pygame.SRCALPHA)
    inner = pygame.Surface((SIZE, SIZE), pygame.SRCALPHA)
    _draw(name, inner, main, dark, extra)
    sil = pygame.mask.from_surface(inner).to_surface(setcolor=DARK + (255,), unsetcolor=(0, 0, 0, 0))
    for dx, dy in ((0, 1), (2, 1), (1, 0), (1, 2), (0, 0), (2, 2), (0, 2), (2, 0)):
        canvas.blit(sil, (dx, dy))
    canvas.blit(inner, (1, 1))
    surf = pygame.transform.scale(canvas, ((SIZE + 2) * scale, (SIZE + 2) * scale))
    _CACHE[key] = surf
    return surf


GLYPH_COLORS = {
    'shield': ([92, 176, 255], [50, 110, 200]), 'magnet': ([230, 60, 70], [160, 30, 40], [190, 190, 200]),
    'clover': ([110, 210, 100], [50, 130, 60]), 'radar': ([110, 230, 160], [40, 140, 90], [255, 214, 80]),
    'bolt': ([255, 226, 92], [230, 150, 30]), 'coin': ([255, 214, 80], [214, 146, 24]),
    'star': ([255, 214, 60], [200, 140, 20]), 'eye': ([120, 200, 255], [50, 110, 200]),
    'booster': ([255, 150, 70], [210, 80, 30]), 'bell': ([255, 214, 80], [214, 146, 24]),
}
