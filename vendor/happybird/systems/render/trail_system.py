"""Trail and effect emitters for the bird (pygame side). One emitter per equipped trail.

Particles are tiny squares/crosses, capped in number, and drift left with the world so the trail looks like
it hangs in the air. Everything is driven by dt, the same as the rest of the game.
"""
import math
import random

import pygame

KIND_DEFAULTS = {            # rate (particles / s), life (s)
    'dots': (26, 0.55), 'sparkle': (22, 0.7), 'ribbon': (70, 0.45), 'embers': (30, 0.8), 'stars': (14, 0.9),
    'hearts': (9, 1.0), 'petals': (14, 1.1), 'snow': (20, 1.1), 'leaves': (12, 1.2),
}
MAX_PARTICLES = 90
HEART = ('.#.#.', '#####', '#####', '.###.', '..#..')


class TrailEmitter(object):
    def __init__(self, kind, colors, rate=None, life=None, seed=None):
        dr, dl = KIND_DEFAULTS.get(kind, (20, 0.6))
        self.kind = kind
        self.colors = [tuple(c) for c in colors] or [(255, 255, 255)]
        self.rate = float(rate or dr)
        self.life = float(life or dl)
        self.rng = random.Random(seed if seed is not None else 11)
        self.parts = []
        self._acc = 0.0
        self.clock = 0.0

    @classmethod
    def from_item(cls, item, seed=None):
        r = item.render
        return cls(r.get('kind', 'dots'), r.get('colors', [[255, 255, 255]]), r.get('rate'), r.get('life'), seed)

    def clear(self):
        del self.parts[:]
        self._acc = 0.0

    def update(self, dt, x, y, emitting=True, drift=0.0):
        """Advance particles; spawn new ones at (x, y) while `emitting`. drift: world speed in px/s."""
        dt = min(dt, 0.1)
        self.clock += dt
        live = []
        for p in self.parts:
            p[4] += dt
            if p[4] >= p[5]:
                continue
            p[0] += (p[2] - drift) * dt
            p[1] += p[3] * dt
            live.append(p)
        self.parts = live
        if not emitting:
            return
        self._acc += self.rate * dt
        while self._acc >= 1.0 and len(self.parts) < MAX_PARTICLES:
            self._acc -= 1.0
            self.parts.append(self._spawn(x, y))
        self._acc = min(self._acc, 2.0)

    def _spawn(self, x, y):
        r, k = self.rng, self.kind
        life = self.life * r.uniform(0.7, 1.15)
        color = r.randrange(len(self.colors))
        jx, jy = r.uniform(-2, 2), r.uniform(-3, 3)
        vx, vy, size = r.uniform(-8, 8), r.uniform(-8, 8), 3
        if k == 'ribbon':
            vx, vy, jy, size = 0.0, 0.0, 0.0, 4
        elif k == 'embers':
            vx, vy, size = r.uniform(-14, 4), r.uniform(-60, -20), 2
        elif k in ('petals', 'leaves', 'snow'):
            vx, vy, size = r.uniform(-18, 0), r.uniform(18, 40), 2 if k == 'snow' else 3
        elif k == 'hearts':
            vx, vy = r.uniform(-10, 0), r.uniform(-30, -12)
        elif k == 'stars':
            size = 5
        return [x + jx, y + jy, vx, vy, 0.0, life, size, color, r.uniform(0, 6.28)]

    def draw(self, surface):
        k = self.kind
        for x, y, _vx, _vy, age, life, size, ci, ph in self.parts:
            t = age / life
            c = self.colors[ci]
            if k == 'ribbon':
                c = self.colors[0] if len(self.colors) < 2 else tuple(
                    int(self.colors[0][i] + (self.colors[1][i] - self.colors[0][i]) * t) for i in range(3))
                s = max(1, int(size * (1 - t)))
                pygame.draw.rect(surface, c, (int(x) - s // 2, int(y) - s // 2, s, s))
            elif k == 'sparkle' or k == 'stars':
                if int(age * 14 + ph * 3) % 2 == 0 and t < 0.92:
                    n = 1 if k == 'sparkle' else 2
                    pygame.draw.rect(surface, c, (int(x) - n, int(y), 2 * n + 1, 1))
                    pygame.draw.rect(surface, c, (int(x), int(y) - n, 1, 2 * n + 1))
                    pygame.draw.rect(surface, (255, 255, 255), (int(x), int(y), 1, 1))
            elif k == 'embers':
                f = (min(255, int(c[0] * (1 - t * 0.5))), int(c[1] * (1 - t)), int(c[2] * (1 - t)))
                s = 2 if t < 0.6 else 1
                pygame.draw.rect(surface, f, (int(x), int(y), s, s))
            elif k == 'hearts':
                if t < 0.9:
                    for ry, row in enumerate(HEART):
                        for rx, ch in enumerate(row):
                            if ch == '#':
                                surface.fill(c, (int(x) + rx, int(y) + ry, 1, 1))
            elif k in ('petals', 'leaves', 'snow'):
                sway = math.sin(age * 5 + ph) * 3
                s = size if t < 0.8 else max(1, size - 1)
                pygame.draw.rect(surface, c, (int(x + sway), int(y), s, max(1, s - 1)))
            else:                                               # dots
                s = max(1, int(size * (1 - t * 0.7)))
                pygame.draw.rect(surface, c, (int(x), int(y), s, s))
