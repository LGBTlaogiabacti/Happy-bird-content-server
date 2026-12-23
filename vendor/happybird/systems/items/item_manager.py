"""The item database: loads, validates and indexes every item definition in data/items/*.json.

Definitions are SHARED, READ-ONLY data. A player's ownership lives in the save (systems/inventory); an item
file never contains who owns what.

One bad item never breaks the game: it is skipped, the reason goes to `db.errors`, and every other item
still loads. Soft problems (missing asset, unknown rarity...) become `db.warnings` and the item loads with
a safe fallback.

Item JSON (all keys except id / name / category are optional):

    id              unique, lower-case letters, digits and "_"
    name            display name                           description   one or two sentences
    category        one of data/shop/categories.json "item_categories"
    slot            equipment slot (when the category offers several: accessories)
    rarity          common | uncommon | rare | epic | legendary
    price           {"coins": 500} or {"gems": 40} or {"frag_golden": 10}    (all listed currencies are charged)
    acquisition     shop (default when there is a price) | fragment | reward | default | legacy | bundle_only
    availability    {"type": "permanent"}                                      always on sale
                    {"type": "seasonal", "event": "winter"}                    on sale while that yearly event runs
                    {"type": "event", "event": "launch_party"}                 on sale while that one-off event runs
                    {"type": "exclusive"}                                      permanent exclusive: never on sale
    unlock_conditions  [ ... ] see systems/shop/unlocks.py                      all must hold before it can be bought
    secret / hint   hidden in the Secret Shop until unlocked / a vague hint shown meanwhile
    stackable / max_stack     consumables stack; everything else is owned once
    modes           game modes the item works in (gameplay items: never "classic")
    effect          gameplay items: {"id": "pickup_reach", "value": 0.15}
    render          how the cosmetic looks (see systems/items/cosmetic_manager.py)
    assets          {"icon": "assets/items/x/icon.png", "preview": "..."}  optional files that override the drawn art
    conflicts       ["slot:accessory_eyes", "some_item_id"]   cannot be worn together
    rotation        ["daily", "weekly"]   which rotating shops may feature it
    bundle_eligible bool      order int      tags [..]      tier 1-5
"""
import os
import re

from systems.common.jsonio import json_files, load_json
from systems.common.util import as_int, as_str, clean_price, is_num
from systems.items.cosmetic_manager import validate_render
from systems.items.item_effects import GAMEPLAY_FORBIDDEN_MODES, validate_effect
from systems.shop.unlocks import validate_conditions

ID_RE = re.compile(r'^[a-z0-9_]{2,48}$')
ACQUISITIONS = ('shop', 'fragment', 'reward', 'default', 'legacy', 'bundle_only')
AVAILABILITY_TYPES = ('permanent', 'seasonal', 'event', 'exclusive')
ROTATIONS = ('daily', 'weekly')


class Item(object):
    """One validated definition. Treat as immutable."""
    __slots__ = ('id', 'name', 'description', 'category', 'type', 'render_kind', 'group', 'slot', 'rarity',
                 'price', 'acquisition', 'availability', 'unlock_conditions', 'secret', 'hint', 'stackable',
                 'max_stack', 'modes', 'effect', 'render', 'assets', 'conflicts', 'rotation',
                 'bundle_eligible', 'order', 'tags', 'tier', 'source', 'missing_assets', 'remote', 'revision')

    @property
    def purchasable(self):
        """True when a player can ever buy it (price + a buying acquisition). Availability is checked separately."""
        return bool(self.price) and self.acquisition in ('shop', 'fragment')

    @property
    def is_gameplay(self):
        return self.type in ('passive', 'consumable')

    @property
    def is_cosmetic(self):
        return self.type == 'cosmetic'

    @property
    def equippable(self):
        return bool(self.slot) and self.type in ('cosmetic', 'passive')

    def __repr__(self):
        return '<Item %s>' % self.id


class ItemDatabase(object):
    def __init__(self, config, asset_root=None):
        self.config = config
        self.asset_root = str(asset_root) if asset_root else None
        self.items = {}
        self.errors = []
        self.warnings = []
        self._ordered = None

    # -- loading -------------------------------------------------------------------------------------
    def load_directory(self, directory):
        """Load every *.json file of a directory. Returns the number of items accepted."""
        before = len(self.items)
        for path in json_files(directory):
            data, error = load_json(path)
            if error:
                self.errors.append(error)
                continue
            rows = data.get('items') if isinstance(data, dict) else data
            if not isinstance(rows, list):
                self.errors.append('%s: expected a list of items (or {"items": [...]})' % os.path.basename(path))
                continue
            for index, raw in enumerate(rows):
                self.add_raw(raw, '%s#%d' % (os.path.basename(path), index + 1))
        return len(self.items) - before

    def add_raw(self, raw, source='?'):
        """Validate one raw definition and register it. Returns the Item or None."""
        item, problems, warnings = self.validate(raw, source)
        for w in warnings:
            self.warnings.append('%s: %s' % (item.id if item else source, w))
        if item is None:
            self.errors.append('%s: %s' % (source, '; '.join(problems)))
            return None
        if item.id in self.items:
            self.errors.append('%s: duplicate item id "%s" (already defined in %s) - ignored' %
                               (source, item.id, self.items[item.id].source))
            return None
        self.items[item.id] = item
        self._ordered = None
        return item

    def upsert_raw(self, raw, source, revision=0, protected=()):
        """v2.5.0 (downloaded content): validate `raw` and add it, or REPLACE an earlier remote definition of the same id.

        A built-in id (anything not registered through this method) is never replaced: remote content can not
        silently overwrite built-in definitions. `protected` lists extra ids that must not be touched.
        Returns (item or None, [problems])."""
        item, problems, warnings = self.validate(raw, source)
        if item is None:
            return None, problems
        existing = self.items.get(item.id)
        if item.id in protected or (existing is not None and not existing.remote):
            return None, ['id "%s" belongs to built-in content and cannot be replaced' % item.id]
        item.remote = True
        item.revision = int(revision)
        for w in warnings:
            self.warnings.append('%s: %s' % (item.id, w))
        self.items[item.id] = item
        self._ordered = None
        return item, []

    def remove(self, item_id):
        """Remove a REMOTE definition (built-in items can not be removed). True when something was removed."""
        item = self.items.get(item_id)
        if item is None or not item.remote:
            return False
        del self.items[item_id]
        self._ordered = None
        return True

    # -- validation ----------------------------------------------------------------------------------
    def validate(self, raw, source='?'):
        """(Item or None, [fatal problems], [warnings])."""
        cfg = self.config
        problems, warnings = [], []
        if not isinstance(raw, dict):
            return None, ['item must be an object'], warnings
        item_id = raw.get('id')
        if not isinstance(item_id, str) or not ID_RE.match(item_id):
            return None, ['"id" must be 2-48 characters of a-z, 0-9 and _'], warnings
        name = raw.get('name')
        if not isinstance(name, str) or not name.strip():
            problems.append('"name" is required')
        category = raw.get('category')
        cat = cfg.item_categories.get(category) if isinstance(category, str) else None
        if cat is None:
            problems.append('unknown category "%s"' % (category,))
        if problems:
            return None, problems, warnings

        item = Item()
        item.id = item_id
        item.name = name.strip()[:40]
        item.description = as_str(raw.get('description'), '', 200)
        item.category = category
        item.type = cat.get('type', 'cosmetic')
        item.render_kind = cat.get('render', '')
        item.group = cat.get('group', 'all')
        item.source = source
        item.remote = False                  # v2.5.0: True for items that came from downloaded content
        item.revision = 0                    # v2.5.0: changes when a remote definition is updated (cache key)

        slots = cat.get('slots') or []
        slot = raw.get('slot', slots[0] if len(slots) == 1 else None)
        if slots:
            if slot not in slots:
                return None, ['"slot" must be one of %s' % ', '.join(slots)], warnings
        else:
            slot = None
        if slot is not None and slot not in cfg.slots:
            return None, ['slot "%s" is not defined in equipment.json' % slot], warnings
        item.slot = slot

        rarity = raw.get('rarity', 'common')
        if rarity not in cfg.rarity_by_id:
            warnings.append('unknown rarity "%s" - using common' % (rarity,))
            rarity = 'common'
        item.rarity = rarity
        item.tier = as_int(raw.get('tier'), cfg.rarity_tier(rarity), 1, 9)

        price = clean_price(raw.get('price'))
        known = set(c['id'] for c in cfg.currencies)
        bad = [c for c in price if c not in known]
        if bad:
            return None, ['unknown currency in price: %s' % ', '.join(bad)], warnings
        item.price = price

        acquisition = raw.get('acquisition')
        if acquisition is None:
            acquisition = 'shop' if price else 'reward'
        if acquisition not in ACQUISITIONS:
            return None, ['"acquisition" must be one of %s' % ', '.join(ACQUISITIONS)], warnings
        if acquisition in ('shop', 'fragment') and not price:
            return None, ['acquisition "%s" needs a "price"' % acquisition], warnings
        item.acquisition = acquisition

        avail = raw.get('availability', {'type': 'permanent'})
        if isinstance(avail, str):
            avail = {'type': avail}
        if not isinstance(avail, dict) or avail.get('type', 'permanent') not in AVAILABILITY_TYPES:
            return None, ['availability.type must be one of %s' % ', '.join(AVAILABILITY_TYPES)], warnings
        avail = {'type': avail.get('type', 'permanent'), 'event': as_str(avail.get('event'), '', 40)}
        if avail['type'] in ('seasonal', 'event') and not avail['event']:
            return None, ['%s availability needs an "event" id' % avail['type']], warnings
        item.availability = avail

        conditions = raw.get('unlock_conditions', [])
        cond_problems = validate_conditions(conditions)
        if cond_problems:
            return None, cond_problems, warnings
        item.unlock_conditions = conditions or []
        item.secret = bool(raw.get('secret', False))
        item.hint = as_str(raw.get('hint'), '', 80)

        stackable = bool(raw.get('stackable', item.type == 'consumable'))
        if item.type == 'consumable' and not stackable:
            warnings.append('consumables always stack')
            stackable = True
        if item.type != 'consumable' and stackable:
            warnings.append('only consumables can stack - stackable ignored')
            stackable = False
        item.stackable = stackable
        item.max_stack = as_int(raw.get('max_stack'), 9 if stackable else 1, 1, 999) if stackable else 1

        modes = raw.get('modes')
        if item.is_gameplay:
            modes = [m for m in modes if isinstance(m, str)] if isinstance(modes, list) else ['powerup']
            blocked = [m for m in modes if m in GAMEPLAY_FORBIDDEN_MODES or m == '*']
            if blocked:
                warnings.append('gameplay items cannot be used in %s - removed' % ', '.join(blocked))
                modes = [m for m in modes if m not in blocked]
            if not modes:
                return None, ['gameplay item has no usable mode'], warnings
        else:
            modes = [m for m in modes if isinstance(m, str)] if isinstance(modes, list) and modes else ['*']
        item.modes = tuple(modes)

        effect = None
        if item.is_gameplay:
            effect, reason = validate_effect(raw.get('effect'), item.type)
            if effect is None:
                return None, [reason], warnings
        item.effect = effect

        render = raw.get('render', {})
        if item.render_kind:
            render_problems = validate_render(item.render_kind, render)
            if render_problems:
                return None, ['render: ' + '; '.join(render_problems)], warnings
        item.render = render if isinstance(render, dict) else {}

        assets = {}
        raw_assets = raw.get('assets')
        if isinstance(raw_assets, dict):
            for key, rel in raw_assets.items():
                if isinstance(key, str) and isinstance(rel, str):
                    assets[key] = rel
        item.assets = assets
        item.missing_assets = []
        if self.asset_root:
            for key, rel in assets.items():
                if not os.path.isfile(os.path.join(self.asset_root, rel.replace('/', os.sep))):
                    item.missing_assets.append(rel)
                    warnings.append('missing asset "%s" (%s) - the drawn art is used instead' % (rel, key))

        conflicts = raw.get('conflicts', [])
        item.conflicts = tuple(c for c in conflicts if isinstance(c, str)) if isinstance(conflicts, list) else ()

        rotation = raw.get('rotation')
        if isinstance(rotation, list):
            item.rotation = tuple(r for r in rotation if r in ROTATIONS)
        else:                                                # default: cheap things daily, premium things weekly
            eligible = (item.acquisition == 'shop' and not item.secret and avail['type'] == 'permanent'
                        and not item.unlock_conditions)
            item.rotation = (('daily', 'weekly') if item.tier <= 3 else ('weekly',)) if eligible else ()
        item.bundle_eligible = bool(raw.get('bundle_eligible', True))
        item.order = as_int(raw.get('order'), 1000 + len(self.items), 0, 10 ** 6)
        tags = raw.get('tags')
        item.tags = tuple(t for t in tags if isinstance(t, str)) if isinstance(tags, list) else ()
        return item, [], warnings

    # -- queries ---------------------------------------------------------------------------------------
    def get(self, item_id):
        return self.items.get(item_id)

    def __contains__(self, item_id):
        return item_id in self.items

    def __len__(self):
        return len(self.items)

    def all(self):
        """Every item in display order."""
        if self._ordered is None:
            self._ordered = sorted(self.items.values(), key=lambda i: (i.order, i.id))
        return list(self._ordered)

    def by_category(self, category):
        return [i for i in self.all() if i.category == category]

    def by_slot(self, slot):
        return [i for i in self.all() if i.slot == slot]

    def by_type(self, item_type):
        return [i for i in self.all() if i.type == item_type]

    def check_references(self):
        """Cross-checks that need every item loaded (conflicts naming unknown items, ...). Warnings only."""
        for item in self.items.values():
            for c in item.conflicts:
                if not c.startswith('slot:') and c not in self.items:
                    self.warnings.append('%s: conflicts with unknown item "%s"' % (item.id, c))
            for cond in item.unlock_conditions:
                if cond.get('type') == 'owns' and cond.get('id') not in self.items:
                    self.warnings.append('%s: unlock condition needs unknown item "%s"' % (item.id, cond.get('id')))
