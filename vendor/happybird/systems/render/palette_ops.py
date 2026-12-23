"""Pixel colour operations used by the skin and pipe recolouring. Pure Python (no pygame), so it is unit-testable.

An "op" is one entry of a recipe in an item's "render" block (see systems/items/cosmetic_manager.py):
    colorize   repaint the target in one colour (or a top -> bottom gradient) and keep the original shading
    hue        rotate the hue of the target by "shift" degrees
    tint       mix the target 35% toward a colour
    multiply   multiply the target by a colour
    speckle    sprinkle a few single pixels of a colour (deterministic: the same bird every time)
    outline    recolour the dark outline
    brighten   add (or subtract) a number to every channel

Pixel labels come from the sprite: 'outline', 'body', 'wing', 'beak', 'eye'.
"""
import colorsys

TARGETS = {
    'body': ('body',), 'wing': ('wing',), 'beak': ('beak',), 'eye': ('eye',),
    'color': ('body', 'beak'), 'all': ('body', 'wing', 'beak', 'eye'),
}
OUTLINE = (83, 56, 70)


def clamp8(v):
    return 0 if v < 0 else 255 if v > 255 else int(v)


def lum(c):
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def mix(a, b, t):
    return (clamp8(a[0] + (b[0] - a[0]) * t), clamp8(a[1] + (b[1] - a[1]) * t), clamp8(a[2] + (b[2] - a[2]) * t))


def shift_hue(c, degrees):
    h, l, s = colorsys.rgb_to_hls(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)
    r, g, b = colorsys.hls_to_rgb((h + degrees / 360.0) % 1.0, l, s)
    return (clamp8(r * 255), clamp8(g * 255), clamp8(b * 255))


def speckle_hit(x, y, salt=0):
    """True for roughly one pixel in nine, always the same ones."""
    return ((x * 73856093) ^ (y * 19349663) ^ (salt * 83492791)) % 9 == 0


def apply_ops(rgb, label, frac, x, y, ops, ref_lum):
    """Recolour one pixel. frac = 0 (top) .. 1 (bottom) inside the sprite's body area."""
    for op in ops:
        kind = op.get('op')
        if kind == 'outline':
            if label == 'outline':
                rgb = tuple(op['color'])
            continue
        if label == 'outline' or label not in TARGETS.get(op.get('target', 'color'), ()):
            continue
        if kind == 'colorize':
            if 'color' in op:
                base = tuple(op['color'])
            else:
                base = mix(tuple(op['top']), tuple(op['bottom']), frac)
            ratio = lum(rgb) / ref_lum if ref_lum else 1.0
            ratio = 0.55 if ratio < 0.55 else 1.3 if ratio > 1.3 else ratio
            rgb = (clamp8(base[0] * ratio), clamp8(base[1] * ratio), clamp8(base[2] * ratio))
        elif kind == 'hue':
            rgb = shift_hue(rgb, float(op['shift']))
        elif kind == 'tint':
            rgb = mix(rgb, tuple(op['color']), 0.35)
        elif kind == 'multiply':
            c = op['color']
            rgb = (clamp8(rgb[0] * c[0] / 255.0), clamp8(rgb[1] * c[1] / 255.0), clamp8(rgb[2] * c[2] / 255.0))
        elif kind == 'speckle':
            if speckle_hit(x, y) and lum(rgb) > ref_lum * 0.85:
                rgb = tuple(op['color'])
        elif kind == 'brighten':
            a = float(op['amount'])
            rgb = (clamp8(rgb[0] + a), clamp8(rgb[1] + a), clamp8(rgb[2] + a))
    return rgb
