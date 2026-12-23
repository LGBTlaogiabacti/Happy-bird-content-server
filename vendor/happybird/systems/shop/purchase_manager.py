"""PurchaseManager: the validated purchase flow.

    1 identify the item        2 exists and is on sale (availability window)
    3 ownership restrictions   4 unlock conditions
    5 balances                 6 final price (rotation discount x quantity; bundles pro rata)
    7-10 one transaction: debit -> grant to inventory -> save   (TransactionManager, with rollback)
    11 notification (EventBus 'purchase_success' / 'purchase_failed')

quote_*() performs steps 1-6 without changing anything - the dialogs use it to explain WHY something cannot be
bought. buy_*() repeats the checks (never trust a stale dialog) and then executes the transaction.
"""
import uuid

from systems.economy.transaction_manager import Grant, Transaction
from systems.shop.item_helpers import apply_discount, multiply_price


class Quote(object):
    def __init__(self, kind, target, qty=1):
        self.kind = kind                    # 'item' | 'bundle'
        self.target = target                # Item or Bundle
        self.qty = qty
        self.base_price = {}
        self.price = {}
        self.discount = 0
        self.ok = False
        self.code = ''                      # '' | unknown | not_for_sale | unavailable | owned | stack_full | locked | insufficient | complete
        self.message = ''
        self.missing = {}
        self.conditions = []                # ConditionResult list for locked items
        self.availability_text = ''
        self.bundle_quote = None
        self.max_qty = 1

    def fail(self, code, message):
        self.ok = False
        self.code = code
        self.message = message
        return self


class PurchaseManager(object):
    def __init__(self, items, bundles, currency, inventory, transactions, evaluator, calendar, today_fn,
                 discount_fn=None, events=None, config=None):
        self.items = items
        self.bundles = bundles
        self.currency = currency
        self.inventory = inventory
        self.transactions = transactions
        self.evaluator = evaluator
        self.calendar = calendar
        self.today_fn = today_fn
        self.discount_fn = discount_fn or (lambda item_id: 0)
        self.events = events
        self.config = config

    @staticmethod
    def new_request_id():
        return uuid.uuid4().hex[:16]

    # -- items ---------------------------------------------------------------------------------------------
    def quote_item(self, item_id, qty=1):
        item = self.items.get(item_id)
        q = Quote('item', item, qty)
        if item is None:
            return q.fail('unknown', 'UNKNOWN ITEM')
        q.discount = self.discount_fn(item_id)
        q.base_price = multiply_price(item.price, qty)
        q.price = multiply_price(apply_discount(item.price, q.discount), qty)
        if not item.purchasable:
            return q.fail('not_for_sale', 'THIS ITEM CANNOT BE BOUGHT')
        available, text = self.calendar.availability(item, self.today_fn())
        q.availability_text = text
        if not available:
            return q.fail('unavailable', text or 'NOT AVAILABLE RIGHT NOW')
        room = self.inventory.room(item_id)
        q.max_qty = max(0, room)
        if room <= 0:
            if item.stackable:
                return q.fail('stack_full', 'YOU CARRY THE MAXIMUM (%d)' % item.max_stack)
            return q.fail('owned', 'YOU ALREADY OWN THIS')
        if qty < 1 or qty > room:
            return q.fail('stack_full', 'ONLY ROOM FOR %d MORE' % room)
        met, results = self.evaluator.evaluate(item.unlock_conditions)
        q.conditions = results
        if not met:
            return q.fail('locked', 'LOCKED: ' + ' / '.join(r.text for r in results if not r.met))
        q.missing = self.currency.missing(q.price)
        if q.missing:
            return q.fail('insufficient', 'NOT ENOUGH FUNDS')
        q.ok = True
        return q

    def buy_item(self, item_id, qty=1, request_id=None):
        q = self.quote_item(item_id, qty)
        if not q.ok:
            return self._failed(q)
        item = q.target
        method = 'craft' if item.acquisition == 'fragment' else 'purchase'
        label = ('%s x%d' % (item.name, qty)) if qty > 1 else item.name
        tx = Transaction('craft' if method == 'craft' else 'purchase', label, debits=q.price,
                         grants=[Grant(item_id, qty, method, {'source': 'shop'})], request_id=request_id)
        result = self.transactions.execute(tx)
        return self._finish(result, q)

    # -- bundles -------------------------------------------------------------------------------------------
    def quote_bundle(self, bundle_id):
        bundle = self.bundles.get(bundle_id)
        q = Quote('bundle', bundle)
        if bundle is None:
            return q.fail('unknown', 'UNKNOWN BUNDLE')
        available, text = self.calendar.availability(_Avail(bundle.availability), self.today_fn())
        q.availability_text = text
        if not available:
            return q.fail('unavailable', text or 'NOT AVAILABLE RIGHT NOW')
        met, results = self.evaluator.evaluate(bundle.unlock_conditions)
        q.conditions = results
        if not met:
            return q.fail('locked', 'LOCKED: ' + ' / '.join(r.text for r in results if not r.met))
        bq = self.bundles.quote(bundle)
        q.bundle_quote = bq
        q.base_price = dict(bundle.price)
        q.price = dict(bq.price)
        if bq.blocked:
            return q.fail(bq.blocked, bq.blocked_message)
        q.missing = self.currency.missing(q.price)
        if q.missing:
            return q.fail('insufficient', 'NOT ENOUGH FUNDS')
        q.ok = True
        return q

    def buy_bundle(self, bundle_id, request_id=None):
        q = self.quote_bundle(bundle_id)
        if not q.ok:
            return self._failed(q)
        bundle, bq = q.target, q.bundle_quote
        grants = [Grant(i, n, 'bundle', {'source': bundle.id}) for i, n in bq.grants]
        tx = Transaction('bundle', bundle.name, debits=q.price, credits=bundle.rewards, grants=grants,
                         request_id=request_id, stat='bundles_purchased')
        result = self.transactions.execute(tx)
        return self._finish(result, q)

    # -- results -------------------------------------------------------------------------------------------
    def _failed(self, q):
        from systems.economy.transaction_manager import TxResult
        result = TxResult(False, q.code, q.message)
        result.missing = dict(q.missing)
        if self.events is not None:
            self.events.emit('purchase_failed', quote=q, result=result)
        return result

    def _finish(self, result, q):
        if self.events is not None:
            self.events.emit('purchase_success' if result.ok else 'purchase_failed', quote=q, result=result)
        return result


class _Avail(object):
    """Lets the calendar read a bundle's availability like an item's."""

    def __init__(self, availability):
        self.availability = availability
