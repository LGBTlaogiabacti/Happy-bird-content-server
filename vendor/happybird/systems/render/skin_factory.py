"""Builds the bird the game draws: a recoloured base bird plus accessories (pygame side).

The result duck-types the game's `Skin` (name, frames, masks, tops, bottoms, feather, width, height) so the
game's own Bird class, collisions and particles work unchanged:

* masks / width / height / tops / bottoms always come from the BASE bird: accessories are decoration and can
  never change the hitbox, so a cosmetic can never make a run easier or harder.
* frames are drawn on a larger transparent canvas (margin pixels on every side) with the base bird in the
  centre. The game rotates and blits frames around their centre, so the bird stays exactly where it was.
"""
import pygame

from systems.render import palette_ops as po

MARGIN = 14                       # transparent border around the bird that accessories may use
CELL = 2                          # one accessory "pixel" is 2 x 2 screen pixels, like the bird itself


def _label(rgb, x, y):
    if po.lum(rgb) > 0 and abs(rgb[0] - 83) + abs(rgb[1] - 56) + abs(rgb[2] - 70) < 40:
        return 'outline'
    if min(rgb) >= 240:
        return 'eye' if x >= 17 else 'wing'
    if rgb == (215, 230, 204):
        return 'eye'
    if x >= 20 and y >= 13:
        return 'beak'
    if x < 14 and rgb[0] > 240 and rgb[1] > 200 and rgb[2] > 110:
        return 'wing'
    return 'body'


def label_map(frame):
    """{(x, y): label} for every opaque pixel of a sprite frame (the blue bird is the template)."""
    out = {}
    for y in range(frame.get_height()):
        for x in range(frame.get_width()):
            r, g, b, a = frame.get_at((x, y))
            if a:
                out[(x, y)] = _label((r, g, b), x, y)
    return out


def recolor_frame(frame, labels, ops):
    """A new surface with `ops` applied. `labels` is the label map of the same-shaped template frame."""
    out = frame.copy()
    body = [y for (x, y), lab in labels.items() if lab == 'body']
    top, bottom = (min(body), max(body)) if body else (0, frame.get_height() - 1)
    span = float(max(1, bottom - top))
    lums = [po.lum(tuple(frame.get_at(p))[:3]) for p, lab in labels.items() if lab == 'body']
    ref = sum(lums) / len(lums) if lums else 160.0
    for (x, y), lab in labels.items():
        r, g, b, a = frame.get_at((x, y))
        if not a:
            continue
        frac = min(1.0, max(0.0, (y - top) / span))
        nr, ng, nb = po.apply_ops((r, g, b), lab, frac, x, y, ops, ref)
        out.set_at((x, y), (nr, ng, nb, a))
    return out


def paint_accessory(surface, render, offset):
    """Draw an accessory's pixel map. `offset` is where the bird's top-left corner is on `surface`."""
    rows, palette = render['pixels'], render['palette']
    col0, row0 = render.get('at', [0, 0])
    for ry, row in enumerate(rows):
        for rx, ch in enumerate(row):
            color = palette.get(ch)
            if color is None:
                continue
            x = offset[0] + (int(col0) + rx) * CELL
            y = offset[1] + (int(row0) + ry) * CELL
            pygame.draw.rect(surface, tuple(color), (x, y, CELL, CELL))


class ShopSkin(object):
    """Skin-compatible object (see the module docstring)."""

    def __init__(self, name, frames, base, margin):
        self.name = name
        self.frames = frames
        self.margin = margin
        self.masks = base.masks
        self.tops = base.tops
        self.bottoms = base.bottoms
        self.feather = base.feather
        self.width, self.height = base.width, base.height
        self.base_name = base.name


class SkinFactory(object):
    """Turns a bird item (+ accessories) into a ShopSkin. Results are cached by recipe."""

    def __init__(self, game_skins):
        self.base = {s.name: s for s in game_skins}
        template = self.base.get('blue') or next(iter(self.base.values()))
        self._labels = [label_map(f) for f in template.frames]
        self._recolored = {}
        self._composed = {}

    def _base_skin(self, name):
        return self.base.get(name) or self.base.get('blue') or next(iter(self.base.values()))

    def recolored(self, item):
        """The item's bird as a ShopSkin without accessories (margin 0)."""
        key = (item.id, getattr(item, 'revision', 0))
        skin = self._recolored.get(key)
        if skin is not None:
            return skin
        render = item.render
        if 'skin' in render:
            base = self._base_skin(render['skin'])
            skin = ShopSkin(base.name, list(base.frames), base, 0)
        else:
            base = self._base_skin(render['recipe']['base'])
            ops = render['recipe']['ops']
            labels = self._labels if base.name != 'ghost' else [self._ghost_labels(f) for f in base.frames]
            frames = [recolor_frame(f, lab, ops) for f, lab in zip(base.frames, labels)]
            skin = ShopSkin(item.id, frames, base, 0)
        self._recolored[key] = skin
        return skin

    def invalidate(self, item_ids=None):
        """Forget cached art (all, or only for the given item ids) so an updated remote skin is rebuilt."""
        ids = None if item_ids is None else set(item_ids)
        for key in [k for k in self._recolored if ids is None or k[0] in ids]:
            del self._recolored[key]
        self._composed.clear()

    @staticmethod
    def _ghost_labels(frame):
        return {(x, y): ('outline' if tuple(frame.get_at((x, y)))[:3] == (83, 56, 70) else 'body')
                for y in range(frame.get_height()) for x in range(frame.get_width()) if frame.get_at((x, y))[3]}

    def compose(self, loadout):
        """ShopSkin for a Loadout: skin item + accessories. Same Loadout -> the same object."""
        sig = loadout.bird_signature()
        skin = self._composed.get(sig)
        if skin is not None:
            return skin
        base = self.recolored(loadout.skin) if loadout.skin is not None else self._base_skin('blue')
        if not loadout.accessories:
            skin = base if loadout.skin is not None else ShopSkin(base.name, list(base.frames), base, 0)
        else:
            frames = []
            for frame in base.frames:
                w, h = frame.get_size()
                canvas = pygame.Surface((w + 2 * MARGIN, h + 2 * MARGIN), pygame.SRCALPHA)
                canvas.blit(frame, (MARGIN, MARGIN))
                frames.append(canvas)
            for acc in loadout.accessories:
                for canvas in frames:
                    paint_accessory(canvas, acc.render, (MARGIN, MARGIN))
            name = '%s+%s' % (base.name, '+'.join(a.id for a in loadout.accessories))
            skin = ShopSkin(name, [f.convert_alpha() for f in frames], base, MARGIN)
        self._composed[sig] = skin
        if len(self._composed) > 64:                      # previews can create many combinations
            self._composed.pop(next(iter(self._composed)))
        return skin
