"""ShopConfig: loads every data/shop/*.json file once and hands out validated, defaulted sections.

A missing or broken file never stops the game: its section falls back to a built-in default and the problem
is added to `config.errors` (shown in the log, never to the player).
"""
import copy
import os

from systems.common.jsonio import load_json
from systems.common.util import is_num

DEFAULT_RARITIES = [
    {'id': 'common', 'label': 'COMMON', 'color': [176, 184, 196], 'tier': 1, 'weight': 50},
    {'id': 'uncommon', 'label': 'UNCOMMON', 'color': [122, 206, 112], 'tier': 2, 'weight': 28},
    {'id': 'rare', 'label': 'RARE', 'color': [92, 176, 255], 'tier': 3, 'weight': 14},
    {'id': 'epic', 'label': 'EPIC', 'color': [192, 124, 255], 'tier': 4, 'weight': 6},
    {'id': 'legendary', 'label': 'LEGENDARY', 'color': [255, 192, 60], 'tier': 5, 'weight': 2},
]
DEFAULT_CURRENCIES = [
    {'id': 'coins', 'name': 'COINS', 'short': 'COINS', 'kind': 'currency', 'color': [255, 214, 80], 'value': 1},
    {'id': 'gems', 'name': 'SKY GEMS', 'short': 'GEMS', 'kind': 'currency', 'color': [120, 226, 255], 'value': 40},
]
DEFAULT_SLOTS = {
    'bird_skin': {'label': 'BIRD', 'capacity': 1, 'required': True, 'default': 'bird_blue', 'layer': 0},
}
DEFAULT_ITEM_CATEGORIES = {
    'bird_skin': {'label': 'BIRD SKIN', 'type': 'cosmetic', 'render': 'skin', 'slots': ['bird_skin'], 'group': 'bird'},
}
DEFAULT_GROUPS = [{'id': 'all', 'label': 'ALL'}, {'id': 'equipped', 'label': 'EQUIPPED'}]
DEFAULT_SHOP_CATEGORIES = [{'id': 'all', 'label': 'ALL ITEMS', 'source': 'all'}]
DEFAULT_ECONOMY = {
    'welcome_grant': {'coins': 150}, 'max_armed': 3, 'history_max': 200,
    'run_rewards': {'enabled': True, 'min_pipes': 3, 'min_secs': 10, 'base': 2, 'per_pipe': 1.0, 'pipe_cap': 80,
                    'over_cap_rate': 0.5, 'total_cap': 200,
                    'medal_bonus': {'bronze': 5, 'silver': 15, 'gold': 30, 'platinum': 60}, 'new_best_bonus': 10,
                    'modes': {'classic': {'enabled': True, 'multiplier': 1.0},
                              'powerup': {'enabled': True, 'multiplier': 1.0}}},
}
DEFAULT_ROTATION = {
    'daily': {'slots': 6, 'discount_chance': 0.5, 'discount': [10, 30], 'min_affordable': 2, 'min_stretch': 1,
              'max_per_category': 2, 'recent_penalty': 0.15, 'recent_memory': 3,
              'rarity_weights': {'common': 40, 'uncommon': 32, 'rare': 20, 'epic': 7, 'legendary': 1}},
    'weekly': {'slots': 4, 'discount_chance': 0.6, 'discount': [15, 35], 'min_affordable': 1, 'min_stretch': 1,
               'max_per_category': 2, 'recent_penalty': 0.2, 'recent_memory': 2,
               'rarity_weights': {'common': 5, 'uncommon': 20, 'rare': 40, 'epic': 28, 'legendary': 7}},
}


def _section(raw, key, default):
    value = raw.get(key) if isinstance(raw, dict) else None
    return value if isinstance(value, type(default)) and value else copy.deepcopy(default)


def _merge(default, override):
    """Deep-merge dicts: values of `override` replace those of `default`."""
    out = copy.deepcopy(default)
    if isinstance(override, dict):
        for k, v in override.items():
            if isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = _merge(out[k], v)
            else:
                out[k] = copy.deepcopy(v)
    return out


class ShopConfig(object):
    def __init__(self, data_dir):
        self.data_dir = str(data_dir)
        self.errors = []
        shop_dir = os.path.join(self.data_dir, 'shop')

        cats = self._load(os.path.join(shop_dir, 'categories.json'))
        rarities = _section(cats, 'rarities', DEFAULT_RARITIES)
        self.rarities = [r for r in rarities if isinstance(r, dict) and isinstance(r.get('id'), str)] or copy.deepcopy(DEFAULT_RARITIES)
        self.rarity_by_id = {r['id']: r for r in self.rarities}
        self.rarity_order = [r['id'] for r in sorted(self.rarities, key=lambda r: r.get('tier', 1))]
        self.item_categories = _section(cats, 'item_categories', DEFAULT_ITEM_CATEGORIES)
        self.inventory_groups = _section(cats, 'inventory_groups', DEFAULT_GROUPS)
        self.shop_categories = [c for c in _section(cats, 'shop_categories', DEFAULT_SHOP_CATEGORIES)
                                if isinstance(c, dict) and isinstance(c.get('id'), str)]
        self.price_bands = _section(cats, 'price_bands', [{'id': 'any', 'label': 'ANY PRICE'}])

        cur = self._load(os.path.join(shop_dir, 'currencies.json'))
        currencies = _section(cur, 'currencies', DEFAULT_CURRENCIES)
        self.currencies = [c for c in currencies if isinstance(c, dict) and isinstance(c.get('id'), str)
                           and is_num(c.get('value', 1))] or copy.deepcopy(DEFAULT_CURRENCIES)
        if 'coins' not in [c['id'] for c in self.currencies]:
            self.currencies.insert(0, copy.deepcopy(DEFAULT_CURRENCIES[0]))

        equip = self._load(os.path.join(shop_dir, 'equipment.json'))
        self.slots = _section(equip, 'slots', DEFAULT_SLOTS)

        self.economy = _merge(DEFAULT_ECONOMY, self._load(os.path.join(shop_dir, 'economy.json')))
        self.rotation = _merge(DEFAULT_ROTATION, self._load(os.path.join(shop_dir, 'rotation.json')))

        feat = self._load(os.path.join(shop_dir, 'featured.json'))
        self.featured = [f for f in (feat.get('featured') if isinstance(feat, dict) else []) or [] if isinstance(f, dict)]
        events = self._load(os.path.join(shop_dir, 'events.json'))
        self.events = [e for e in (events.get('events') if isinstance(events, dict) else []) or [] if isinstance(e, dict)]
        rules = self._load(os.path.join(shop_dir, 'reward_rules.json'))
        self.reward_rules = [r for r in (rules.get('rules') if isinstance(rules, dict) else []) or [] if isinstance(r, dict)]
        self.loot = rules.get('loot', {}) if isinstance(rules, dict) and isinstance(rules.get('loot'), dict) else {}

        daily = self._load(os.path.join(self.data_dir, 'rewards', 'daily_rewards.json'))
        self.daily_rewards = daily if isinstance(daily, dict) else {}

        bundles = self._load(os.path.join(self.data_dir, 'bundles', 'bundles.json'))
        self.bundles = [b for b in (bundles.get('bundles') if isinstance(bundles, dict) else []) or [] if isinstance(b, dict)]

    def _load(self, path):
        data, error = load_json(path)
        if error:
            self.errors.append(error)
            return {}
        return data if isinstance(data, dict) else {}

    # -- lookups ------------------------------------------------------------------------------------
    def currency(self, cid):
        for c in self.currencies:
            if c['id'] == cid:
                return c
        return None

    def rarity_tier(self, rarity):
        return self.rarity_by_id.get(rarity, {}).get('tier', 1)

    def rarity_color(self, rarity):
        return tuple(self.rarity_by_id.get(rarity, {}).get('color', (176, 184, 196)))

    def price_value(self, price):
        """A single comparable number for a price (used by sorting, price bands and rotations)."""
        total = 0.0
        for cid, amount in price.items():
            cur = self.currency(cid)
            total += amount * (cur.get('value', 1) if cur else 1)
        return total
