"""Item icons (pygame side). Drawn from the item's own data, so a new item needs no extra art.

An item may override the drawn icon with a PNG: "assets": {"icon": "assets/items/<id>/icon.png"}.
Icons are built lazily on first use and cached.
"""
import os

import pygame

from systems.render import shapes
from systems.render.skin_factory import paint_accessory

ICON = 40                       # icon canvas, in pixels
DARK = (84, 56, 71)


def _cloud_icon(color, alpha):
    s = pygame.Surface((24, 14), pygame.SRCALPHA)
    c = tuple(color)
    shade = tuple(int(v * 0.86) for v in c)
    pygame.draw.circle(s, c, (7, 8), 5)
    pygame.draw.circle(s, c, (13, 6), 6)
    pygame.draw.circle(s, c, (18, 9), 4)
    pygame.draw.rect(s, c, (5, 8, 15, 5))
    pygame.draw.rect(s, shade, (5, 12, 15, 1))
    s.set_alpha(alpha)
    return pygame.transform.scale(s, (48, 28))


class IconFactory(object):
    def __init__(self, asset_root, skin_factory, game_assets=None, pipe_cache=None, trail_cls=None):
        self.asset_root = asset_root
        self.skins = skin_factory
        self.assets = game_assets
        self.pipe_cache = pipe_cache
        self.trail_cls = trail_cls
        self._cache = {}

    def icon(self, item, scale=1):
        """A surface of ICON*scale px square (transparent background)."""
        key = (item.id, getattr(item, 'revision', 0), scale)
        surf = self._cache.get(key)
        if surf is None:
            surf = self._load_override(item, scale) or self._draw(item, scale)
            self._cache[key] = surf
            if len(self._cache) > 400:
                self._cache.pop(next(iter(self._cache)))
        return surf

    def _load_override(self, item, scale):
        rel = item.assets.get('icon') if item.assets else None
        if not rel or not self.asset_root or rel in item.missing_assets:
            return None
        try:
            img = pygame.image.load(os.path.join(self.asset_root, rel.replace('/', os.sep))).convert_alpha()
            return pygame.transform.scale(img, (ICON * scale, ICON * scale))
        except (pygame.error, IOError, OSError):
            return None

    def _draw(self, item, scale):
        canvas = pygame.Surface((ICON, ICON), pygame.SRCALPHA)
        try:
            getattr(self, '_draw_' + (item.render_kind or 'glyph'), self._draw_fallback)(canvas, item)
        except Exception:                                    # a bad recipe must never break a screen
            self._draw_fallback(canvas, item)
        return canvas if scale == 1 else pygame.transform.scale(canvas, (ICON * scale, ICON * scale))

    # -- per kind ------------------------------------------------------------------------------------------------
    def _draw_skin(self, canvas, item):
        skin = self.skins.recolored(item)
        frame = skin.frames[1]
        canvas.blit(frame, ((ICON - frame.get_width()) // 2, (ICON - frame.get_height()) // 2))

    def _draw_accessory(self, canvas, item):
        rows = item.render['pixels']
        w, h = len(rows[0]) * 3, len(rows) * 3
        probe = pygame.Surface((w, h), pygame.SRCALPHA)
        for ry, row in enumerate(rows):
            for rx, ch in enumerate(row):
                color = item.render['palette'].get(ch)
                if color:
                    pygame.draw.rect(probe, tuple(color), (rx * 3, ry * 3, 3, 3))
        if w > ICON - 4:
            probe = pygame.transform.scale(probe, (ICON - 4, max(3, int(h * (ICON - 4) / float(w)))))
        canvas.blit(probe, ((ICON - probe.get_width()) // 2, (ICON - probe.get_height()) // 2))

    def _draw_pipe(self, canvas, item):
        pipes = self.pipe_cache.pipes_for(item) if self.pipe_cache else None
        src = pipes['green'] if pipes else None
        if src is None:
            return self._draw_fallback(canvas, item)
        w = src.get_width()
        piece = src.subsurface((0, 0, w, min(src.get_height(), 52))).copy()
        piece = pygame.transform.scale(piece, (30, 40))
        canvas.blit(piece, (5, 0))

    def _draw_cloud(self, canvas, item):
        img = _cloud_icon(item.render['color'], int(item.render.get('alpha', 235)))
        canvas.blit(img, ((ICON - img.get_width()) // 2, (ICON - img.get_height()) // 2))

    def _draw_trail(self, canvas, item):
        if self.trail_cls is None:
            return self._draw_fallback(canvas, item)
        em = self.trail_cls.from_item(item, seed=5)
        em.rate = max(em.rate, 40)
        t = 0.0
        while t < 1.2:                                       # pre-roll so the icon shows a finished trail
            em.update(1 / 30.0, 30 - t * 22, 20 + 4 * (1 if int(t * 6) % 2 else -1), True, 0.0)
            t += 1 / 30.0
        scratch = pygame.Surface((ICON, ICON), pygame.SRCALPHA)
        em.draw(scratch)
        canvas.blit(scratch, (0, 0))
        pygame.draw.rect(canvas, (255, 255, 255), (31, 18, 4, 4))     # the "bird" the trail comes from

    def _draw_title(self, canvas, item):
        c = tuple(item.render.get('color', (255, 255, 255)))
        pygame.draw.polygon(canvas, DARK, [(1, 12), (39, 12), (35, 20), (39, 28), (1, 28), (5, 20)])
        pygame.draw.polygon(canvas, c, [(3, 14), (37, 14), (33, 20), (37, 26), (3, 26), (7, 20)])
        pygame.draw.rect(canvas, DARK, (11, 19, 18, 2))
        pygame.draw.rect(canvas, (255, 255, 255), (11, 17, 10, 1))

    def _draw_badge(self, canvas, item):
        s = shapes.make_shape(item.render['shape'], item.render['colors'], 2)
        canvas.blit(s, ((ICON - s.get_width()) // 2, (ICON - s.get_height()) // 2))

    def _draw_glyph(self, canvas, item):
        g = item.render.get('glyph', 'star')
        s = shapes.make_shape(g, shapes.GLYPH_COLORS.get(g, ([255, 255, 255], [160, 160, 160])), 2)
        canvas.blit(s, ((ICON - s.get_width()) // 2, (ICON - s.get_height()) // 2))

    def _draw_fallback(self, canvas, item):
        """Question-mark style placeholder: used for unknown kinds and as the safety net."""
        pygame.draw.rect(canvas, DARK, (8, 8, 24, 24), border_radius=4)
        pygame.draw.rect(canvas, (200, 200, 210), (10, 10, 20, 20), border_radius=3)
        pygame.draw.rect(canvas, DARK, (18, 14, 4, 4))
        pygame.draw.rect(canvas, DARK, (18, 20, 4, 8))

    def mystery(self, scale=1):
        """Icon for a secret item the player has not discovered yet."""
        key = ('?', scale)
        surf = self._cache.get(key)
        if surf is None:
            canvas = pygame.Surface((ICON, ICON), pygame.SRCALPHA)
            self._draw_fallback(canvas, None)
            pygame.draw.rect(canvas, (60, 44, 80), (10, 10, 20, 20), border_radius=3)
            for r in ((18, 13, 5, 3), (21, 16, 3, 3), (19, 19, 3, 3), (19, 24, 3, 3)):
                pygame.draw.rect(canvas, (180, 150, 255), r)
            surf = canvas if scale == 1 else pygame.transform.scale(canvas, (ICON * scale, ICON * scale))
            self._cache[key] = surf
        return surf
