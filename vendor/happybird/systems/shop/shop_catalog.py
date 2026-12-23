"""ShopCatalog: what the shop window shows. Turns categories + filters into a list of ShopEntry view-models.

Shop categories are data (data/shop/categories.json "shop_categories"):
    {"id": "birds", "label": "BIRDS", "filter": {"categories": ["bird_skin"]}}
    {"id": "daily", "label": "DAILY", "source": "daily"}        sources: all featured daily weekly event special
                                                                          secret bundles
A new shop tab is one JSON row. The UI never decides what is purchasable: every entry carries its own status.
"""
import datetime

from systems.common.clock import parse_day_key
from systems.common.util import upper_text
from systems.shop.item_helpers import apply_discount


class ShopEntry(object):
    """Everything a card or the detail panel needs to know about one thing for sale."""

    def __init__(self, kind, target):
        self.kind = kind                    # 'item' | 'bundle'
        self.target = target
        self.id = target.id
        self.name = target.name
        self.rarity = target.rarity
        self.tier = target.tier
        self.base_price = {}
        self.price = {}
        self.discount = 0
        self.owned = False
        self.qty = 0
        self.equipped = False
        self.armed = False
        self.locked = False
        self.lock_lines = []
        self.available = True
        self.availability_text = ''
        self.affordable = False
        self.missing = {}
        self.purchasable = False
        self.mystery = False
        self.hint = ''
        self.is_new = False
        self.tags = []                      # short badge texts: ('-20%', 'NEW', 'EVENT', ...)
        self.status = 'buy'                 # owned | locked | unavailable | buy | poor | maxed | earn_only | mystery | complete
        self.rotation = ()
        self.progress = None                # (have, need) for fragment items

    @property
    def is_bundle(self):
        return self.kind == 'bundle'


class ShopCatalog(object):
    def __init__(self, config, items, bundles, inventory, equipment, currency, purchases, evaluator, calendar,
                 rotation, store, guard, gameplay=None, fragments=None):
        self.config = config
        self.items = items
        self.bundles = bundles
        self.inventory = inventory
        self.equipment = equipment
        self.currency = currency
        self.purchases = purchases
        self.evaluator = evaluator
        self.calendar = calendar
        self.rotation = rotation
        self.store = store
        self.guard = guard
        self.gameplay = gameplay
        self.fragments = fragments
        self.revision = 0
        self._by_id = {c['id']: c for c in config.shop_categories}

    def invalidate(self):
        self.revision += 1

    # -- categories --------------------------------------------------------------------------------------------
    def categories(self):
        return list(self.config.shop_categories)

    def category(self, category_id):
        return self._by_id.get(category_id)

    def has_new(self, category_id):
        seen = set(self.store.state['seen'])
        return any(e.is_new for e in self.entries(category_id) if e.id not in seen and not e.owned and not e.mystery)

    # -- entry building ---------------------------------------------------------------------------------------
    def build_item_entry(self, item):
        e = ShopEntry('item', item)
        q = self.purchases.quote_item(item.id, 1)
        e.base_price = dict(item.price)
        e.price = dict(q.price) if q.price else dict(item.price)
        e.discount = q.discount
        e.qty = self.inventory.qty(item.id)
        e.owned = e.qty > 0
        e.equipped = self.equipment.is_equipped(item.id)
        e.armed = bool(self.gameplay and self.gameplay.is_armed(item.id))
        e.availability_text = q.availability_text
        e.available = q.code != 'unavailable'
        e.missing = dict(q.missing)
        e.affordable = self.currency.can_afford(e.price) if e.price else False
        e.locked = q.code == 'locked'
        ok, results = self.evaluator.evaluate(item.unlock_conditions)
        e.lock_lines = [r for r in results]
        if not ok:
            e.locked = True
        e.hint = item.hint
        e.mystery = bool(item.secret and not ok and not e.owned)
        e.rotation = tuple(self.rotation.in_rotation(item.id)) if self.rotation else ()
        e.is_new = item.id not in self.store.state['seen']
        if self.fragments and item.acquisition == 'fragment':
            reqs = self.fragments.requirements(item)
            e.progress = (sum(min(h, n) for _c, h, n in reqs), sum(n for _c, _h, n in reqs))
        e.purchasable = q.ok
        if e.mystery:
            e.status = 'mystery'
        elif item.stackable and q.code == 'stack_full':
            e.status = 'maxed'
        elif e.owned and not item.stackable:
            e.status = 'owned'
        elif not item.purchasable:
            e.status = 'earn_only'
        elif not e.available:
            e.status = 'unavailable'
        elif e.locked:
            e.status = 'locked'
        elif q.code == 'insufficient':
            e.status = 'poor'
        else:
            e.status = 'buy'
        if e.discount:
            e.tags.append('-%d%%' % e.discount)
        if e.is_new and item.remote and not e.owned:       # v2.5.0: a downloaded skin you have not looked at yet
            e.tags.insert(0, 'NEW')                         # ('seen' is persisted, so it never comes back after a restart)
        if item.availability['type'] in ('seasonal', 'event'):
            e.tags.append('EVENT')
        elif item.availability['type'] == 'exclusive':
            e.tags.append('EXCLUSIVE')
        if item.secret and not e.mystery:
            e.tags.append('SECRET')
        return e

    def build_bundle_entry(self, bundle):
        e = ShopEntry('bundle', bundle)
        q = self.purchases.quote_bundle(bundle.id)
        bq = q.bundle_quote
        e.base_price = dict(bundle.price)
        e.price = dict(q.price) if q.price else dict(bundle.price)
        e.owned = bool(bq and bq.complete)
        e.availability_text = q.availability_text
        e.available = q.code != 'unavailable'
        ok, results = self.evaluator.evaluate(bundle.unlock_conditions)
        e.locked = not ok
        e.lock_lines = results
        e.missing = dict(q.missing)
        e.affordable = bool(q.price) and self.currency.can_afford(e.price)
        e.purchasable = q.ok
        e.mystery = bool(bundle.secret and not ok)
        e.hint = bundle.hint
        e.is_new = ('bundle:' + bundle.id) not in self.store.state['seen']
        if bq is not None and bq.savings_percent:
            e.tags.append('SAVE %d%%' % bq.savings_percent)
        if bundle.availability['type'] in ('seasonal', 'event'):
            e.tags.append('EVENT')
        if e.mystery:
            e.status = 'mystery'
        elif e.owned:
            e.status = 'complete'
        elif not e.available:
            e.status = 'unavailable'
        elif e.locked:
            e.status = 'locked'
        elif q.code == 'stack_full':
            e.status = 'maxed'
        elif q.code == 'insufficient':
            e.status = 'poor'
        else:
            e.status = 'buy'
        return e

    def entry_for(self, kind, target_id):
        if kind == 'bundle':
            b = self.bundles.get(target_id)
            return self.build_bundle_entry(b) if b else None
        i = self.items.get(target_id)
        return self.build_item_entry(i) if i else None

    # -- sources --------------------------------------------------------------------------------------------------
    def _base_items(self):
        """Items a player can reasonably see in the shop: on sale (or owned), secrets only once found."""
        out = []
        for item in self.items.all():
            if item.acquisition in ('default', 'legacy'):
                continue
            if not item.purchasable and not self.inventory.owns(item.id):
                continue
            out.append(item)
        return out

    def _featured_targets(self):
        today = self.guard.today()
        out = []
        for f in self.config.featured:
            start, end = parse_day_key(f.get('from', '')), parse_day_key(f.get('until', ''))
            if (start and today < start) or (end and today > end):
                continue
            if isinstance(f.get('item'), str) and self.items.get(f['item']):
                out.append(('item', f['item']))
            elif isinstance(f.get('bundle'), str) and self.bundles.get(f['bundle']):
                out.append(('bundle', f['bundle']))
        return out

    def _targets(self, cat):
        source = cat.get('source')
        flt = cat.get('filter') or {}
        if source == 'featured':
            return self._featured_targets()
        if source == 'daily':
            return [('item', i) for i in self.rotation.item_ids('daily')]
        if source == 'weekly':
            return [('item', i) for i in self.rotation.item_ids('weekly')]
        if source == 'bundles':
            return [('bundle', b.id) for b in self.bundles.all()]
        if source == 'event':
            return [('item', i.id) for i in self._base_items() if i.availability['type'] in ('seasonal', 'event')] + \
                   [('bundle', b.id) for b in self.bundles.all() if b.availability['type'] in ('seasonal', 'event')]
        if source == 'special':
            return [('item', i.id) for i in self._base_items()
                    if 'special' in i.tags or i.availability['type'] == 'exclusive'
                    or 'gems' in i.price or i.acquisition == 'fragment']
        if source == 'secret':
            return [('item', i.id) for i in self.items.all() if i.secret]
        pool = self._base_items()
        if source != 'all':
            cats = flt.get('categories')
            types = flt.get('types')
            if cats:
                pool = [i for i in pool if i.category in cats]
            if types:
                pool = [i for i in pool if i.type in types]
        result = []
        for i in pool:
            if i.secret and not self.inventory.owns(i.id) and not self.evaluator.met(i.unlock_conditions):
                continue                                        # secrets stay in the Secret Shop
            result.append(('item', i.id))
        return result

    def entries(self, category_id, query='', rarity='any', band='any', sort='default', hide_owned=False,
                affordable_only=False):
        cat = self._by_id.get(category_id) or (self.config.shop_categories[0] if self.config.shop_categories else None)
        if cat is None:
            return []
        entries = [e for e in (self.entry_for(k, i) for k, i in self._targets(cat)) if e is not None]
        if category_id != 'secret':
            entries = [e for e in entries if not e.mystery]
        query = (query or '').strip().lower()
        if query:
            entries = [e for e in entries if self._matches(e, query)]
        if rarity != 'any':
            entries = [e for e in entries if e.rarity == rarity]
        if band != 'any':
            entries = [e for e in entries if self._in_band(e, band)]
        if hide_owned:
            entries = [e for e in entries if not (e.owned and not (e.kind == 'item' and e.target.stackable))]
        if affordable_only:
            entries = [e for e in entries if e.affordable]
        return self._sort(entries, sort, cat.get('source'))

    def _matches(self, e, query):
        t = e.target
        if e.mystery:
            return False
        hay = [t.name.lower(), t.description.lower(), e.rarity]
        if e.kind == 'item':
            hay.extend(tag.lower() for tag in t.tags)
            cat = self.config.item_categories.get(t.category, {})
            hay.append(cat.get('label', '').lower())
        return any(query in h for h in hay)

    def _in_band(self, e, band_id):
        band = next((b for b in self.config.price_bands if b.get('id') == band_id), None)
        if band is None:
            return True
        value = self.config.price_value(e.price)
        return band.get('min', 0) <= value <= band.get('max', 10 ** 12)

    def _sort(self, entries, sort, source):
        cfg = self.config
        value = lambda e: cfg.price_value(e.price)
        if sort == 'price_asc':
            return sorted(entries, key=lambda e: (value(e), e.name))
        if sort == 'price_desc':
            return sorted(entries, key=lambda e: (-value(e), e.name))
        if sort == 'rarity_desc':
            return sorted(entries, key=lambda e: (-cfg.rarity_tier(e.rarity), e.name))
        if sort == 'rarity_asc':
            return sorted(entries, key=lambda e: (cfg.rarity_tier(e.rarity), e.name))
        if sort == 'name':
            return sorted(entries, key=lambda e: e.name)
        if sort == 'newest':
            return sorted(entries, key=lambda e: -getattr(e.target, 'order', 0))
        if sort == 'affordable':
            return sorted(entries, key=lambda e: (not e.affordable, value(e)))
        if source in ('featured', 'daily', 'weekly'):
            return entries                                       # curated order
        # default: not-owned first, then the designer's order
        return sorted(entries, key=lambda e: (e.owned and not (e.kind == 'item' and e.target.stackable),
                                              getattr(e.target, 'order', 0)))

    # -- bookkeeping --------------------------------------------------------------------------------------------------
    def mark_seen(self, entry):
        key = entry.id if entry.kind == 'item' else 'bundle:' + entry.id
        seen = self.store.state['seen']
        if key not in seen and not entry.mystery:
            seen.append(key)
            del seen[:-600]
            self.invalidate()
            return True
        return False

    def secrets_remaining(self):
        total = [i for i in self.items.all() if i.secret]
        left = [i for i in total if not self.inventory.owns(i.id) and not self.evaluator.met(i.unlock_conditions)]
        return len(left), len(total)
