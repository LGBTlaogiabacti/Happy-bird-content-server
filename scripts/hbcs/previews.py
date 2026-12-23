"""Skin previews rendered with the GAME'S OWN code (vendored systems/render + the game's base sprites) on SDL's dummy driver.

Bird skins use SkinFactory.recolored(); pipe skins use PipeSkinCache; the small icon uses the game's IconFactory, i.e. the
same pixels the Shop draws. The base birds 'black' and 'ghost' are built with the game's own make_black_skin / make_ghost_skin
(copied from v2.5.0.py, see VENDOR.json; tests/integration compares them pixel by pixel with the real game when available).
Needs pygame (pip install -r scripts/requirements-previews.txt) but only in CI / on the publisher's machine, never in production hosting.
"""
import os

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')

from . import game  # noqa: E402

DARK = (84, 56, 71)
SPRITES = os.path.join(game.VENDOR, 'assets', 'sprites')


class Renderer(object):
    def __init__(self):
        import pygame
        self.pg = pygame
        pygame.display.init()
        pygame.display.set_mode((1, 1))
        game._ensure_path()
        from systems.items.item_manager import ItemDatabase
        from systems.render.icon_factory import IconFactory
        from systems.render.skin_factory import SkinFactory
        from systems.render.world_skins import PipeSkinCache
        from systems.shop.config import ShopConfig
        self.config = ShopConfig(os.path.join(game.VENDOR, 'data'))
        self.skins = self._base_skins()
        self.factory = SkinFactory(self.skins)
        pipes = {'green': self._load('pipe-green.png'), 'red': self._load('pipe-red.png')}
        self.pipe_cache = PipeSkinCache(pipes)
        self.icons = IconFactory(None, self.factory, pipe_cache=self.pipe_cache)
        self.db = ItemDatabase(self.config)
        self.sky = {k: tuple(self._load('background-%s.png' % k, alpha=False).get_at((0, 0)))[:3] for k in ('day', 'night')}
        self.rarity = {r['id']: tuple(r['color']) for r in self.config.rarities} if hasattr(self.config, 'rarities') else {}

    def _load(self, name, alpha=True):
        img = self.pg.image.load(os.path.join(SPRITES, name))
        return img.convert_alpha() if alpha else img.convert()

    # -- base birds: identical construction to the game's Assets.__init__ -----------------------------
    def _base_skins(self):
        pg = self.pg
        from collections import Counter

        def dominant(image):
            counts = Counter()
            for y in range(image.get_height()):
                for x in range(image.get_width()):
                    r, g, b, a = image.get_at((x, y))
                    if a == 255 and max(r, g, b) - min(r, g, b) > 70 and 150 < r + g + b < 700:
                        counts[(r, g, b)] += 1
            return counts.most_common(1)[0][0] if counts else (255, 200, 60)

        class Skin(object):
            def __init__(self, name, frames):
                self.name, self.frames = name, frames
                self.masks = [pg.mask.from_surface(f) for f in frames]
                self.tops, self.bottoms = [], []
                for frame, mask in zip(frames, self.masks):
                    rects = mask.get_bounding_rects()
                    self.tops.append(min(r.top for r in rects) if rects else 0)
                    self.bottoms.append(max(r.bottom for r in rects) if rects else frame.get_height())
                self.feather = dominant(frames[1])
                self.width, self.height = frames[0].get_size()
        skins = []
        for name in ('blue', 'red', 'yellow'):
            skins.append(Skin(name, [self._load('%sbird-%sflap.png' % (name, part)) for part in ('up', 'mid', 'down')]))
        dark = []
        for frame in skins[0].frames:
            f = frame.copy()
            f.fill((70, 70, 92, 255), special_flags=pg.BLEND_RGBA_MULT)
            dark.append(f)
        black = Skin('black', dark)
        black.feather = (60, 60, 80)
        skins.append(black)
        frames = []
        for arm in (-3, 0, 3):
            img = pg.Surface((34, 24), pg.SRCALPHA)
            pg.draw.ellipse(img, DARK, (2, 0, 30, 24))
            for x in (8, 17, 26):
                pg.draw.circle(img, DARK, (x, 20), 5)
            pg.draw.ellipse(img, (232, 238, 255), (4, 2, 26, 20))
            for x in (8, 17, 26):
                pg.draw.circle(img, (232, 238, 255), (x, 20), 3)
            pg.draw.rect(img, (24, 20, 40), (18, 7, 4, 6))
            pg.draw.rect(img, (24, 20, 40), (25, 7, 4, 6))
            pg.draw.rect(img, DARK, (5, 10 + arm, 11, 6))
            pg.draw.rect(img, (196, 204, 234), (6, 11 + arm, 9, 4))
            frames.append(img.convert_alpha())
        ghost = Skin('ghost', frames)
        ghost.feather = (232, 238, 255)
        skins.append(ghost)
        return skins

    # -- items ---------------------------------------------------------------------------------------
    def make_item(self, item_id, kind, raw):
        data = game.validate_item_bytes(raw, item_id, kind, 1).data
        raw_item = dict(data)
        raw_item['order'] = 100000 + int(data.get('order', 0))
        item, problems = self.db.upsert_raw(raw_item, 'preview:%s' % item_id, revision=1)
        if item is None:
            raise ValueError('; '.join(problems))
        return item

    def card(self, item):
        pg = self.pg
        border = self.rarity.get(item.rarity, (176, 184, 196))
        if item.category == 'bird_skin':
            frames = self.factory.recolored(item).frames
            w, h = 360, 150
            card = pg.Surface((w, h))
            card.fill(self.sky['day'])
            x = 24
            for frame in frames:
                big = pg.transform.scale(frame, (frame.get_width() * 3, frame.get_height() * 3))
                card.blit(big, (x, (h - big.get_height()) // 2))
                x += big.get_width() + 12
        else:
            pipes = self.pipe_cache.pipes_for(item)
            w, h = 360, 220
            card = pg.Surface((w, h))
            card.fill(self.sky['day'])
            half = w // 2
            pg.draw.rect(card, self.sky['night'], (half, 0, half, h))
            for i, key in enumerate(('green', 'red')):                   # day sprite, night sprite
                src = pipes[key]
                crop = src.subsurface((0, 0, src.get_width(), 100)).copy()
                crop = pg.transform.scale(crop, (crop.get_width() * 2, crop.get_height() * 2))
                card.blit(crop, (i * half + (half - crop.get_width()) // 2, 8))
        pg.draw.rect(card, border, card.get_rect(), 4)
        return card

    def render(self, item_id, kind, raw, card_path, icon_path):
        item = self.make_item(item_id, kind, raw)
        self.pg.image.save(self.card(item), card_path)
        self.pg.image.save(self.icons.icon(item, 3), icon_path)


def render_all(jobs):
    """jobs: iterable of (item_id, kind, raw_bytes, card_path, icon_path). Returns {id: error} for failures."""
    renderer = Renderer()
    failures = {}
    for item_id, kind, raw, card_path, icon_path in jobs:
        os.makedirs(os.path.dirname(card_path), exist_ok=True)
        try:
            renderer.render(item_id, kind, raw, card_path, icon_path)
        except Exception as error:
            failures[item_id] = str(error)
    return failures
