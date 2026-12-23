"""BundleManager: bundles are data (data/bundles/*.json) and the pricing rules are pluggable.

Bundle JSON:
    id, name, description, rarity (optional: the highest item rarity is used)
    type            "items"  a set of cosmetics, bought once, priced pro rata for what you already own (default)
                    "pack"   consumables / extras, repeatable, fixed price (needs room in the stacks)
    items           ["bird_cosmic", ...]  or  [{"id": "starter_shield", "qty": 3}, ...]
    price           {"coins": 4200}
    rewards         {"gems": 10}   extra currency granted with the bundle
    owned_policy    "prorate" (default): pay only for the items you do not own yet
                    "full": always pay the bundle price - only allowed when "rewards" give something extra
    availability    like items ({"type": "seasonal", "event": "winter"})
    unlock_conditions, secret, hint, order

New bundle types: BundleManager.register_type(name, handler). A handler is called as handler(bundle, ctx) and
returns a BundleQuote; ctx exposes owns(item_id), room(item_id) and config. The purchase code never changes.
"""
import math

from systems.common.util import as_int, as_str, clean_price
from systems.shop.item_helpers import apply_discount  # noqa: F401  (re-exported for callers)


class Bundle(object):
    __slots__ = ('id', 'name', 'description', 'type', 'entries', 'price', 'rewards', 'owned_policy',
                 'availability', 'unlock_conditions', 'secret', 'hint', 'order', 'rarity', 'tier')

    @property
    def item_ids(self):
        return [i for i, _q in self.entries]


class BundleQuote(object):
    def __init__(self, bundle):
        self.bundle = bundle
        self.lines = []            # [(item, qty, owned?, individual price dict)]
        self.individual_total = {}  # price of everything (owned or not)
        self.base_price = dict(bundle.price)
        self.price = dict(bundle.price)          # what the player pays now
        self.savings = {}          # per currency, versus buying the missing items one by one
        self.savings_percent = 0
        self.grants = []           # [(item id, qty)] really going into the inventory
        self.owned_count = 0
        self.complete = False      # nothing left to buy
        self.blocked = ''          # '' or a short reason code: complete | stack_full
        self.blocked_message = ''


class _Ctx(object):
    def __init__(self, manager):
        self.config = manager.config
        self.owns = manager.inventory.owns
        self.room = manager.inventory.room
        self.items = manager.items


def _sum_prices(prices):
    out = {}
    for p in prices:
        for k, v in p.items():
            out[k] = out.get(k, 0) + v
    return out


def _quote_items(bundle, ctx):
    q = BundleQuote(bundle)
    unowned_prices, all_prices = [], []
    for item_id, qty in bundle.entries:
        item = ctx.items.get(item_id)
        owned = ctx.owns(item_id)
        q.lines.append((item, qty, owned, dict(item.price)))
        all_prices.append(item.price)
        if owned:
            q.owned_count += 1
        else:
            unowned_prices.append(item.price)
            q.grants.append((item_id, 1))
    q.individual_total = _sum_prices(all_prices)
    if not q.grants:
        q.complete = True
        q.blocked, q.blocked_message = 'complete', 'YOU OWN EVERYTHING IN THIS BUNDLE'
        q.price = {}
        return q
    if q.owned_count and bundle.owned_policy == 'prorate':
        total_value = ctx.config.price_value(q.individual_total) or 1.0
        unowned_value = ctx.config.price_value(_sum_prices(unowned_prices))
        share = min(1.0, unowned_value / total_value)
        q.price = {c: max(1, int(math.ceil(a * share))) for c, a in bundle.price.items()}
    missing_cost = _sum_prices(unowned_prices)
    for cid, amount in q.price.items():
        saved = missing_cost.get(cid, 0) - amount
        if saved > 0:
            q.savings[cid] = saved
    value_items = ctx.config.price_value(missing_cost)
    if value_items > 0:
        q.savings_percent = max(0, int(round(100 * (1 - ctx.config.price_value(q.price) / value_items))))
    return q


def _quote_pack(bundle, ctx):
    q = BundleQuote(bundle)
    for item_id, qty in bundle.entries:
        item = ctx.items.get(item_id)
        q.lines.append((item, qty, False, dict(item.price)))
        q.grants.append((item_id, qty))
        if ctx.room(item_id) < qty:
            q.blocked, q.blocked_message = 'stack_full', 'NO ROOM FOR %s' % item.name.upper()
    q.individual_total = _sum_prices([dict((c, a * qty) for c, a in ctx.items.get(i).price.items())
                                      for i, qty in bundle.entries])
    for cid, amount in q.price.items():
        saved = q.individual_total.get(cid, 0) - amount
        if saved > 0:
            q.savings[cid] = saved
    value_items = ctx.config.price_value(q.individual_total)
    if value_items > 0:
        q.savings_percent = max(0, int(round(100 * (1 - ctx.config.price_value(q.price) / value_items))))
    return q


class BundleManager(object):
    def __init__(self, config, items, inventory):
        self.config = config
        self.items = items
        self.inventory = inventory
        self.bundles = {}
        self.errors = []
        self._types = {'items': _quote_items, 'pack': _quote_pack}

    def register_type(self, name, handler):
        """Add a bundle type without touching the purchase code."""
        self._types[name] = handler

    def load(self, raw_bundles):
        for index, raw in enumerate(raw_bundles or ()):
            bundle, problem = self._validate(raw)
            if bundle is None:
                self.errors.append('bundle #%d: %s' % (index + 1, problem))
            elif bundle.id in self.bundles:
                self.errors.append('bundle #%d: duplicate id "%s"' % (index + 1, bundle.id))
            else:
                self.bundles[bundle.id] = bundle
        return len(self.bundles)

    def _validate(self, raw):
        from systems.shop.unlocks import validate_conditions
        if not isinstance(raw, dict):
            return None, 'must be an object'
        b = Bundle()
        b.id = raw.get('id')
        if not isinstance(b.id, str) or not b.id:
            return None, 'missing id'
        b.name = as_str(raw.get('name'), b.id, 40)
        b.description = as_str(raw.get('description'), '', 200)
        b.type = raw.get('type', 'items')
        if b.type not in self._types:
            return None, '%s: unknown bundle type "%s"' % (b.id, b.type)
        b.price = clean_price(raw.get('price'))
        known = set(c['id'] for c in self.config.currencies)
        if not b.price or any(c not in known for c in b.price):
            return None, '%s: needs a price in known currencies' % b.id
        b.rewards = clean_price(raw.get('rewards'))
        b.owned_policy = raw.get('owned_policy', 'prorate')
        if b.owned_policy not in ('prorate', 'full'):
            return None, '%s: owned_policy must be prorate or full' % b.id
        if b.owned_policy == 'full' and not b.rewards:
            return None, '%s: owned_policy "full" needs "rewards" (you cannot charge for items already owned for nothing)' % b.id
        entries, seen = [], set()
        rows = raw.get('items')
        if not isinstance(rows, list) or not rows:
            return None, '%s: needs a list of items' % b.id
        for row in rows:
            iid, qty = (row, 1) if isinstance(row, str) else (row.get('id'), as_int(row.get('qty'), 1, 1, 99)) if isinstance(row, dict) else (None, 1)
            item = self.items.get(iid)
            if item is None:
                return None, '%s: unknown item "%s"' % (b.id, iid)
            if not item.bundle_eligible:
                return None, '%s: item "%s" is not bundle eligible' % (b.id, iid)
            if b.type == 'items':
                if iid in seen:
                    return None, '%s: item "%s" listed twice' % (b.id, iid)
                if item.stackable or not item.price:
                    return None, '%s: "items" bundles hold priced cosmetics only (%s)' % (b.id, iid)
                qty = 1
            seen.add(iid)
            entries.append((iid, qty))
        b.entries = entries
        avail = raw.get('availability', {'type': 'permanent'})
        if isinstance(avail, str):
            avail = {'type': avail}
        if not isinstance(avail, dict) or avail.get('type', 'permanent') not in ('permanent', 'seasonal', 'event', 'exclusive'):
            return None, '%s: bad availability' % b.id
        b.availability = {'type': avail.get('type', 'permanent'), 'event': as_str(avail.get('event'), '', 40)}
        conds = raw.get('unlock_conditions', [])
        problems = validate_conditions(conds)
        if problems:
            return None, '%s: %s' % (b.id, problems[0])
        b.unlock_conditions = conds or []
        b.secret = bool(raw.get('secret', False))
        b.hint = as_str(raw.get('hint'), '', 80)
        b.order = as_int(raw.get('order'), 1000 + len(self.bundles), 0, 10 ** 6)
        tiers = [self.items.get(i).tier for i, _q in entries]
        b.tier = max(tiers)
        rarity = raw.get('rarity')
        if rarity not in self.config.rarity_by_id:
            rarity = max((self.items.get(i).rarity for i, _q in entries), key=self.config.rarity_tier)
        b.rarity = rarity
        return b, ''

    def get(self, bundle_id):
        return self.bundles.get(bundle_id)

    def all(self):
        return sorted(self.bundles.values(), key=lambda b: (b.order, b.id))

    def quote(self, bundle):
        return self._types[bundle.type](bundle, _Ctx(self))
