"""ShopRotation: the Daily and Weekly shops.

Selection (per section, see data/shop/rotation.json):
  * candidates   on sale today, unlock conditions met, not already owned (a consumable may appear once),
                 not in the other rotation at the same time
  * weights      rarity weight  x  progression fit (player level / achievements vs the item's tier)
                 x  a penalty when the item was shown in one of the last rotations
  * balance      min_affordable slots the player can pay right now, min_stretch slots they cannot yet, at most
                 max_per_category items of one category, at most one consumable
  * discounts    each slot may carry a discount for the duration of the rotation

Reliability:
  * the result is stored in the save under its day / ISO-week key and only regenerated when the key changes,
    so restarting the game never re-rolls the shop
  * the random generator is seeded from (player seed, section, key): same input -> same shop
  * dates come from the DateGuard: setting the clock back a day or two does not roll the shop back, and a
    wildly wrong date is ignored instead of locking the shop for years
"""
from systems.common.clock import day_key, format_countdown, seconds_until_next_day, seconds_until_next_week, week_key
from systems.common.util import seeded_rng


class ShopRotation(object):
    SECTIONS = ('daily', 'weekly')

    def __init__(self, config, items, inventory, currency, evaluator, calendar, store, guard, clock):
        self.config = config
        self.items = items
        self.inventory = inventory
        self.currency = currency
        self.evaluator = evaluator
        self.calendar = calendar
        self.store = store
        self.guard = guard
        self.clock = clock

    # -- keys ----------------------------------------------------------------------------------------------
    def current_keys(self):
        today = self.guard.today()
        return {'daily': day_key(today), 'weekly': week_key(today)}

    def seconds_left(self, section):
        return seconds_until_next_day(self.clock) if section == 'daily' else seconds_until_next_week(self.clock)

    def countdown_text(self, section):
        return format_countdown(self.seconds_left(section))

    # -- public API ----------------------------------------------------------------------------------------
    def refresh(self):
        """Make sure both rotations belong to today / this week. True if something was (re)generated."""
        changed = False
        rotation = self.store.state['rotation']
        keys = self.current_keys()
        for section in self.SECTIONS:
            block = rotation.get(section)
            if block is None or block.get('key') != keys[section]:
                self._regenerate(section, keys[section])
                changed = True
        if changed:
            self.store.commit(durable=False)
        return changed

    def slots(self, section):
        block = self.store.state['rotation'].get(section) or {}
        return [s for s in block.get('slots', []) if self.items.get(s['item']) is not None]

    def item_ids(self, section):
        return [s['item'] for s in self.slots(section)]

    def discount_for(self, item_id):
        best = 0
        for section in self.SECTIONS:
            for s in self.slots(section):
                if s['item'] == item_id:
                    best = max(best, s.get('discount', 0))
        return best

    def in_rotation(self, item_id):
        return [sec for sec in self.SECTIONS if item_id in self.item_ids(sec)]

    # -- generation ---------------------------------------------------------------------------------------
    def player_tier(self):
        view = self.evaluator.view
        by_level = 1 + (max(1, view.level()) - 1) // 8
        by_ach = 1 + int(view.stat('achievements')) // 14
        return max(1, min(5, max(by_level, by_ach)))

    def _regenerate(self, section, key):
        rotation = self.store.state['rotation']
        old = rotation.get(section)
        recent = rotation.setdefault('recent', {}).setdefault(section, [])
        if old and old.get('slots'):
            recent.insert(0, [s['item'] for s in old['slots']])
        cfg = self.config.rotation[section]
        del recent[int(cfg.get('recent_memory', 3)):]
        slots = self.generate(section, key)
        rotation[section] = {'key': key, 'slots': slots}

    def candidates(self, section):
        other = 'weekly' if section == 'daily' else 'daily'
        blocked = set(self.item_ids(other))
        today = self.guard.today()
        out = []
        for item in self.items.all():
            if section not in item.rotation or item.id in blocked or not item.purchasable:
                continue
            if not self.calendar.availability(item, today)[0]:
                continue
            if not self.evaluator.met(item.unlock_conditions):
                continue
            if self.inventory.room(item.id) <= 0:                 # owned (or a full stack): never advertise it
                continue
            out.append(item)
        return out

    def generate(self, section, key):
        cfg = self.config.rotation[section]
        rng = seeded_rng(self.store.state['seed'], section, key)
        pool = self.candidates(section)
        recent = [i for ids in self.store.state['rotation'].get('recent', {}).get(section, []) for i in ids]
        tier = self.player_tier()
        weights = {}
        for item in pool:
            w = float(cfg['rarity_weights'].get(item.rarity, 1))
            gap = item.tier - tier
            w *= 1.0 if gap <= 1 else 0.35 if gap == 2 else 0.12
            if item.id in recent:
                w *= float(cfg.get('recent_penalty', 0.2))
            weights[item.id] = max(0.001, w)

        chosen, per_cat, consumables = [], {}, 0
        max_cat = int(cfg.get('max_per_category', 2))

        def eligible(item):
            if item in chosen or per_cat.get(item.category, 0) >= max_cat:
                return False
            return not (item.type == 'consumable' and consumables >= 1)

        def pick(subset):
            nonlocal consumables
            subset = [i for i in subset if eligible(i)]
            if not subset:
                return False
            total = sum(weights[i.id] for i in subset)
            roll, acc = rng.uniform(0, total), 0.0
            choice = subset[-1]
            for i in subset:
                acc += weights[i.id]
                if roll <= acc:
                    choice = i
                    break
            chosen.append(choice)
            per_cat[choice.category] = per_cat.get(choice.category, 0) + 1
            if choice.type == 'consumable':
                consumables += 1
            return True

        slots_wanted = int(cfg['slots'])
        affordable = [i for i in pool if self.currency.can_afford(i.price)]
        stretch = [i for i in pool if i not in affordable]
        for _ in range(int(cfg.get('min_affordable', 0))):
            if len(chosen) < slots_wanted:
                pick(affordable)
        for _ in range(int(cfg.get('min_stretch', 0))):
            if len(chosen) < slots_wanted:
                pick(stretch)
        while len(chosen) < slots_wanted and pick(pool):
            pass

        lo, hi = cfg.get('discount', [10, 30])
        slots = []
        for item in sorted(chosen, key=lambda i: (i.tier, self.config.price_value(i.price), i.id)):
            discount = 0
            if rng.random() < float(cfg.get('discount_chance', 0.5)):
                discount = int(round(rng.randint(int(lo), int(hi)) / 5.0) * 5)
            slots.append({'item': item.id, 'discount': discount})
        return slots
