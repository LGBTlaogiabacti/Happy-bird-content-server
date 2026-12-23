"""Cosmetics, the data side (no pygame).

* validate_render(): checks the "render" block of a cosmetic item so a malformed recipe is rejected
  when the data is loaded, never in the middle of a frame.
* resolve_loadout(): turns the equipped item ids into a Loadout the renderers draw from. The renderers
  (systems/render) and the live preview both consume the same Loadout, so what the preview shows is
  exactly what the game will draw.

Render kinds (declared per item category in data/shop/categories.json):
    skin       {"skin": "blue"}                      an existing game bird, by name
               {"recipe": {"base": "yellow", "ops": [ ... ]}}   a recolour of an existing bird
    accessory  {"pixels": ["..##..", ...], "palette": {"#": [r,g,b]}, "at": [col, row]}   cells are 2x2 px
    pipe       {"ops": [ ... ], "night_ops": [ ... ]}
    cloud      {"color": [r,g,b], "alpha": 215}
    trail      {"kind": "dots|sparkle|ribbon|embers|stars|hearts|petals", "colors": [[r,g,b], ...], ...}
    title      {"color": [r,g,b]}
    badge      {"shape": "star|feather|crown|flame|gem|clover|shield|heart|cart|coin", "colors": [[..],[..]]}
    glyph      {"glyph": "shield|magnet|clover|radar|bolt|coin|star|eye|booster|bell"}   gameplay items
"""
from systems.common.util import is_num

SKIN_BASES = ('blue', 'red', 'yellow', 'black', 'ghost')
OP_TARGETS = ('body', 'wing', 'beak', 'eye', 'color', 'all')
SKIN_OPS = ('colorize', 'hue', 'tint', 'multiply', 'speckle', 'outline', 'brighten')
TRAIL_KINDS = ('dots', 'sparkle', 'ribbon', 'embers', 'stars', 'hearts', 'petals', 'snow', 'leaves')
BADGE_SHAPES = ('star', 'feather', 'crown', 'flame', 'gem', 'clover', 'shield', 'heart', 'cart', 'coin', 'bolt', 'cloud')
GLYPHS = ('shield', 'magnet', 'clover', 'radar', 'bolt', 'coin', 'star', 'eye', 'booster', 'bell')


def _is_color(v):
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(is_num(c) and 0 <= c <= 255 for c in v)


def _validate_ops(ops, where):
    problems = []
    if not isinstance(ops, list) or not ops:
        return ['%s needs a non-empty list of ops' % where]
    for i, op in enumerate(ops):
        tag = '%s[%d]' % (where, i)
        if not isinstance(op, dict) or op.get('op') not in SKIN_OPS:
            problems.append('%s: "op" must be one of %s' % (tag, ', '.join(SKIN_OPS)))
            continue
        if op.get('target', 'color') not in OP_TARGETS:
            problems.append('%s: bad target' % tag)
        kind = op['op']
        if kind in ('tint', 'multiply', 'outline') and not _is_color(op.get('color')):
            problems.append('%s needs a "color" [r,g,b]' % tag)
        if kind == 'colorize' and not (_is_color(op.get('color')) or (_is_color(op.get('top')) and _is_color(op.get('bottom')))):
            problems.append('%s needs "color" or "top"+"bottom"' % tag)
        if kind == 'hue' and not is_num(op.get('shift')):
            problems.append('%s needs "shift" (degrees)' % tag)
        if kind == 'speckle' and not _is_color(op.get('color')):
            problems.append('%s needs a "color"' % tag)
        if kind == 'brighten' and not is_num(op.get('amount')):
            problems.append('%s needs "amount"' % tag)
    return problems


def validate_render(kind, render):
    """List of problems with an item's render block (empty = fine)."""
    if not isinstance(render, dict):
        return ['"render" must be an object']
    problems = []
    if kind == 'skin':
        if 'skin' in render:
            if render['skin'] not in SKIN_BASES:
                problems.append('render.skin must be one of %s' % ', '.join(SKIN_BASES))
        else:
            recipe = render.get('recipe')
            if not isinstance(recipe, dict):
                problems.append('render needs "skin" or "recipe"')
            else:
                if recipe.get('base') not in SKIN_BASES:
                    problems.append('recipe.base must be one of %s' % ', '.join(SKIN_BASES))
                problems.extend(_validate_ops(recipe.get('ops'), 'recipe.ops'))
    elif kind == 'accessory':
        rows, palette = render.get('pixels'), render.get('palette')
        if not isinstance(rows, list) or not rows or not all(isinstance(r, str) for r in rows):
            problems.append('accessory needs "pixels": a list of strings')
        elif len(set(len(r) for r in rows)) != 1:
            problems.append('accessory "pixels" rows must have the same length')
        if not isinstance(palette, dict) or not palette:
            problems.append('accessory needs a "palette"')
        else:
            for key, color in palette.items():
                if len(key) != 1 or not _is_color(color):
                    problems.append('palette entries are one character -> [r,g,b]')
                    break
            if isinstance(rows, list):
                used = set(''.join(r for r in rows if isinstance(r, str))) - {'.', ' '}
                missing = used - set(palette)
                if missing:
                    problems.append('pixels use characters missing in the palette: %s' % ''.join(sorted(missing)))
        at = render.get('at', [0, 0])
        if not (isinstance(at, (list, tuple)) and len(at) == 2 and all(is_num(v) for v in at)):
            problems.append('"at" must be [col, row]')
    elif kind == 'pipe':
        problems.extend(_validate_ops(render.get('ops'), 'render.ops'))
        if 'night_ops' in render:
            problems.extend(_validate_ops(render.get('night_ops'), 'render.night_ops'))
    elif kind == 'cloud':
        if not _is_color(render.get('color')):
            problems.append('cloud needs "color" [r,g,b]')
        if 'alpha' in render and not (is_num(render['alpha']) and 40 <= render['alpha'] <= 255):
            problems.append('cloud "alpha" must be 40..255')
    elif kind == 'trail':
        if render.get('kind') not in TRAIL_KINDS:
            problems.append('trail "kind" must be one of %s' % ', '.join(TRAIL_KINDS))
        colors = render.get('colors')
        if not isinstance(colors, list) or not colors or not all(_is_color(c) for c in colors):
            problems.append('trail needs "colors": a list of [r,g,b]')
        for key, lo, hi in (('rate', 4, 90), ('life', 0.15, 2.0)):
            if key in render and not (is_num(render[key]) and lo <= render[key] <= hi):
                problems.append('trail "%s" must be %s..%s' % (key, lo, hi))
    elif kind == 'title':
        if 'color' in render and not _is_color(render['color']):
            problems.append('title "color" must be [r,g,b]')
    elif kind == 'badge':
        if render.get('shape') not in BADGE_SHAPES:
            problems.append('badge "shape" must be one of %s' % ', '.join(BADGE_SHAPES))
        colors = render.get('colors')
        if not isinstance(colors, list) or len(colors) < 2 or not all(_is_color(c) for c in colors):
            problems.append('badge needs "colors": [main, dark]')
    elif kind == 'glyph':
        if render.get('glyph') not in GLYPHS:
            problems.append('"glyph" must be one of %s' % ', '.join(GLYPHS))
    return problems


class Loadout(object):
    """The cosmetics that will be drawn, resolved from item ids. Slots hold Item objects (or None)."""
    __slots__ = ('skin', 'accessories', 'pipe', 'cloud', 'trail', 'title', 'badge')

    def __init__(self):
        self.skin = None
        self.accessories = []           # sorted back to front
        self.pipe = None
        self.cloud = None
        self.trail = None
        self.title = None
        self.badge = None

    def signature(self):
        """A hashable key that changes whenever anything visible changes (cache key for renderers)."""
        return (self.skin.id if self.skin else '', self.skin.revision if self.skin else 0,
                tuple(a.id for a in self.accessories),
                self.pipe.id if self.pipe else '', self.pipe.revision if self.pipe else 0,
                self.cloud.id if self.cloud else '', self.trail.id if self.trail else '')

    def bird_signature(self):
        return (self.skin.id if self.skin else '', self.skin.revision if self.skin else 0,
                tuple(a.id for a in self.accessories))


def resolve_loadout(equipped, items, slot_layers=None):
    """equipped: {slot id: [item id]} -> Loadout. Unknown ids are skipped (never an error)."""
    out = Loadout()
    layers = slot_layers or {}

    def first(slot):
        for iid in equipped.get(slot, ()):
            item = items.get(iid)
            if item is not None:
                return item
        return None

    out.skin = first('bird_skin')
    out.pipe = first('pipe_skin')
    out.cloud = first('cloud_skin')
    out.trail = first('trail')
    out.title = first('title')
    out.badge = first('badge')
    acc = []
    for slot, ids in equipped.items():
        if slot.startswith('accessory'):
            for iid in ids:
                item = items.get(iid)
                if item is not None:
                    acc.append((layers.get(slot, 50), item.id, item))
    acc.sort(key=lambda t: (t[0], t[1]))
    out.accessories = [t[2] for t in acc]
    return out
