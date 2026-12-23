"""Pipe and cloud recolouring (pygame side)."""
import pygame

from systems.render import palette_ops as po


def recolor_surface(src, ops):
    """A recoloured copy of a pipe sprite. The dark outline stays; everything else follows the ops."""
    out = src.copy()
    w, h = src.get_size()
    pixels = []
    lums = []
    for y in range(h):
        for x in range(w):
            r, g, b, a = src.get_at((x, y))
            if not a:
                continue
            lab = 'outline' if abs(r - 83) + abs(g - 56) + abs(b - 70) < 40 else 'body'
            pixels.append((x, y, (r, g, b), a, lab))
            if lab == 'body':
                lums.append(po.lum((r, g, b)))
    ref = sum(lums) / len(lums) if lums else 160.0
    for x, y, rgb, a, lab in pixels:
        nr, ng, nb = po.apply_ops(rgb, lab, y / float(max(1, h - 1)), x, y, ops, ref)
        out.set_at((x, y), (nr, ng, nb, a))
    return out


class PipeSkinCache(object):
    """Recoloured day / night pipe sprites per pipe-skin item (built once, on first use)."""

    def __init__(self, original_pipes):
        self.original = dict(original_pipes)
        self._cache = {}

    def pipes_for(self, item):
        """{'green': Surface, 'red': Surface} for an item. The default / missing item gives the originals."""
        if item is None or item.render.get('default'):
            return dict(self.original)
        key = (item.id, getattr(item, 'revision', 0))
        got = self._cache.get(key)
        if got is None:
            day_ops = item.render['ops']
            night_ops = item.render.get('night_ops') or day_ops
            got = {'green': recolor_surface(self.original['green'], day_ops),
                   'red': recolor_surface(self.original['red'], night_ops)}
            self._cache[key] = got
        return dict(got)

    def invalidate(self, item_ids=None):
        ids = None if item_ids is None else set(item_ids)
        for key in [k for k in self._cache if ids is None or k[0] in ids]:
            del self._cache[key]
