"""ShopManager: builds and wires every shop system. The UI and the game integration only talk to this object.

    ShopManager(save, data_dir, asset_root, view)
        .config .store .items .bundles .currency .inventory .equipment .transactions .purchases
        .rotation .catalog .daily .rewards .gameplay .fragments .inventory_service .events .calendar

There is no pygame here and no import of the game: `save` needs .data / .set(durable), `view` is a
GameStateView. That is what makes the whole system testable without a window.
"""
import os

from systems.common.clock import Clock, DateGuard
from systems.economy.currency_manager import CurrencyManager
from systems.economy.fragment_manager import FragmentManager
from systems.economy.reward_rules import RewardEngine
from systems.economy.transaction_manager import Transaction, TransactionManager
from systems.inventory.equipment_manager import EquipmentManager
from systems.inventory.inventory_manager import InventoryManager
from systems.inventory.inventory_service import InventoryService
from systems.items.gameplay_item_manager import GameplayItemManager
from systems.items.item_manager import ItemDatabase
from systems.persistence.shop_store import ShopStore
from systems.shop.bundle_manager import BundleManager
from systems.shop.config import ShopConfig
from systems.shop.daily_rewards import DailyRewards
from systems.shop.purchase_manager import PurchaseManager
from systems.shop.shop_catalog import ShopCatalog
from systems.shop.shop_events import EventBus, EventCalendar
from systems.shop.shop_rotation import ShopRotation
from systems.shop.unlocks import GameStateView, UnlockEvaluator


class _ShopAwareView(object):
    """Delegates to the game's view, but answers the stats that only the shop knows."""

    def __init__(self, inner, store, inventory):
        self.inner = inner
        self.store = store
        self.inventory = inventory

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def stat(self, name):
        if name == 'purchases':
            return self.store.stats.get('purchases', 0)
        if name == 'items_owned':
            return self.inventory.count_owned()
        return self.inner.stat(name)


class ShopManager(object):
    def __init__(self, save, data_dir, asset_root=None, view=None, clock=None, rng=None, content=None):
        self.clock = clock or Clock()
        self.config = ShopConfig(data_dir)
        self.store = ShopStore(save, self.clock)
        self.events = EventBus()
        self.calendar = EventCalendar(self.config.events)
        self.guard = DateGuard(self.clock, self.store.state)

        self.items = ItemDatabase(self.config, asset_root)
        self.items.load_directory(os.path.join(str(data_dir), 'items'))
        self.content = content                       # v2.5.0: ContentRegistry with downloaded cosmetics (or None)
        if content is not None:
            try:                                     # installed content joins the built-in items BEFORE start-up repairs run
                content.attach(self.items)
                content.reload(owns=lambda iid: self.store.inventory.get(iid, {}).get('qty', 0) > 0)
            except Exception as error:               # downloaded content can never stop the game from starting
                self.content_error = str(error)
        self.items.check_references()

        self.currency = CurrencyManager(self.store, self.config)
        self.inventory = InventoryManager(self.store, self.items, self.clock)
        self.transactions = TransactionManager(self.store, self.currency, self.inventory, self.events, self.clock)
        self.equipment = EquipmentManager(self.store, self.items, self.inventory, self.config.slots)
        self.view = _ShopAwareView(view or GameStateView(), self.store, self.inventory)
        self.evaluator = UnlockEvaluator(self.view, owns=self.inventory.owns)
        self.fragments = FragmentManager(self.currency, self.items)
        self.gameplay = GameplayItemManager(self.items, self.inventory, self.equipment, self.transactions,
                                            self.store, int(self.config.economy.get('max_armed', 3)))
        self.bundles = BundleManager(self.config, self.items, self.inventory)
        self.bundles.load(self.config.bundles)
        self.rotation = ShopRotation(self.config, self.items, self.inventory, self.currency, self.evaluator,
                                     self.calendar, self.store, self.guard, self.clock)
        self.purchases = PurchaseManager(self.items, self.bundles, self.currency, self.inventory, self.transactions,
                                         self.evaluator, self.calendar, self.guard.today,
                                         discount_fn=self.rotation.discount_for, events=self.events,
                                         config=self.config)
        self.catalog = ShopCatalog(self.config, self.items, self.bundles, self.inventory, self.equipment,
                                   self.currency, self.purchases, self.evaluator, self.calendar, self.rotation,
                                   self.store, self.guard, self.gameplay, self.fragments)
        self.daily = DailyRewards(self.config, self.items, self.inventory, self.currency, self.transactions,
                                  self.store, self.guard, self.events)
        self.rewards = RewardEngine(self.config, self.currency, self.transactions, self.store, rng)
        self.inventory_service = InventoryService(self.config, self.items, self.inventory, self.equipment,
                                                  self.gameplay, self.store, self.events)
        for name in ('transaction_ok', 'equipment_changed', 'daily_claimed'):
            self.events.subscribe(name, lambda n, d: self.catalog.invalidate())
        self.equipment.listeners.append(lambda kind, item_id: self.catalog.invalidate())
        self.welcome_result = None
        self._last_day = None
        self.content_error = getattr(self, 'content_error', '')

    # -- start-up ------------------------------------------------------------------------------------------------
    @property
    def problems(self):
        """Every data problem found while loading (for the log; never shown to the player)."""
        out = list(self.config.errors) + list(self.items.errors) + list(self.bundles.errors) + \
            list(self.calendar.errors) + list(self.daily.errors)
        if self.content is not None:
            out += ['online content: %s' % e for e in self.content.errors]
        return out

    def startup(self, legacy_owned=()):
        """Bring a loaded state into a consistent shape. Safe to call on every launch."""
        self.inventory.sync_defaults(set(legacy_owned))
        self.equipment.validate_all(keep_missing=self.inventory.owns)   # an owned skin without a definition stays worn
        if not self.store.state['welcomed']:
            grant = {c: a for c, a in self.config.economy.get('welcome_grant', {}).items() if c in self.currency.ids}
            tx = Transaction('reward', 'WELCOME GIFT', credits=grant, once_key='welcome')
            result = self.transactions.execute(tx)
            if result.ok or result.code == 'claimed':   # a failed save is retried on the next launch
                self.store.state['welcomed'] = True
            if result.ok and grant:
                self.welcome_result = result
        self.rotation.refresh()
        self._last_day = self.guard.today()
        self.store.commit(durable=True)
        self.catalog.invalidate()

    def tick(self):
        """Call about once a second: rolls the daily / weekly shops over at midnight."""
        today = self.guard.today()
        if today != self._last_day:
            self._last_day = today
            if self.rotation.refresh():
                self.events.emit('rotation_changed')
                self.catalog.invalidate()

    def sync_legacy_birds(self, legacy_owned):
        """A hidden bird was found in the game: make sure the shop owns it too."""
        added = self.inventory.sync_defaults(set(legacy_owned))
        if added:
            self.store.commit(durable=False)
            self.catalog.invalidate()
        return added
