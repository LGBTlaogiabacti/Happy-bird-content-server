"""DailyRewards: one claim per calendar day, a configurable reward cycle (data/rewards/daily_rewards.json).

    {"on_missed": "continue" | "reset",
     "cycle": [ {"day": 1, "grants": [{"type": "currency", "id": "coins", "amount": 100}]}, ...,
                {"day": 7, "grants": [{"type": "item", "id": "acc_streak_crown",
                                       "fallback": [{"type": "currency", "id": "gems", "amount": 15}]}]} ]}

State (saved): last_claim 'YYYY-MM-DD', index (0-based position of the NEXT reward), total claims, cycles done.
The claim is a normal transaction keyed "daily:<date>", so it cannot be paid twice - not by double clicks, not
by restarting, not by moving the clock back.
"""
from systems.common.clock import day_key, parse_day_key
from systems.common.util import as_int
from systems.economy.transaction_manager import Grant, Transaction


class DailyRewards(object):
    def __init__(self, config, items, inventory, currency, transactions, store, guard, events=None):
        self.items = items
        self.inventory = inventory
        self.currency = currency
        self.transactions = transactions
        self.store = store
        self.guard = guard
        self.events = events
        raw = config.daily_rewards if isinstance(config.daily_rewards, dict) else {}
        self.on_missed = raw.get('on_missed', 'continue') if raw.get('on_missed') in ('continue', 'reset') else 'continue'
        self.cycle = self._clean_cycle(raw.get('cycle'))
        self.errors = []

    def _clean_cycle(self, raw):
        out = []
        for entry in raw if isinstance(raw, list) else ():
            grants = []
            for g in entry.get('grants', []) if isinstance(entry, dict) else ():
                clean = self._clean_grant(g)
                if clean:
                    grants.append(clean)
            if grants:
                out.append(grants)
        return out

    def _clean_grant(self, g):
        if not isinstance(g, dict):
            return None
        if g.get('type') == 'currency' and g.get('id') in self.currency.ids and as_int(g.get('amount'), 0) > 0:
            return {'type': 'currency', 'id': g['id'], 'amount': as_int(g['amount'], 1)}
        if g.get('type') == 'item' and self.items.get(g.get('id')) is not None:
            fb = [self._clean_grant(f) for f in g.get('fallback', [])] if isinstance(g.get('fallback'), list) else []
            return {'type': 'item', 'id': g['id'], 'qty': as_int(g.get('qty'), 1, 1, 99),
                    'fallback': [f for f in fb if f and f['type'] == 'currency']}
        return None

    # -- state ---------------------------------------------------------------------------------------------
    @property
    def state(self):
        return self.store.state['daily_rewards']

    def length(self):
        return len(self.cycle)

    def today_key(self):
        return day_key(self.guard.today())

    def _normalise(self):
        """Repair odd dates (claim recorded in the future) so the player is never locked out or double-paid."""
        st = self.state
        last = parse_day_key(st['last_claim']) if st['last_claim'] else None
        today = self.guard.today()
        if last is not None and last > today:
            st['last_claim'] = day_key(today)               # treated as claimed today: no second claim, resumes tomorrow
        if self.cycle and st['index'] >= len(self.cycle):
            st['index'] = st['index'] % len(self.cycle)

    def can_claim(self):
        if not self.cycle:
            return False
        self._normalise()
        return self.state['last_claim'] != self.today_key()

    def next_index(self):
        """Position (0-based) of the reward the next claim gives, after the missed-days policy."""
        if not self.cycle:
            return 0
        self._normalise()
        st = self.state
        last = parse_day_key(st['last_claim']) if st['last_claim'] else None
        if self.on_missed == 'reset' and last is not None and (self.guard.today() - last).days > 1:
            return 0
        return st['index'] % len(self.cycle)

    def preview(self):
        """[{day, grants, state: 'claimed'|'today'|'upcoming'}] for the UI."""
        if not self.cycle:
            return []
        nxt = self.next_index()
        claimed_today = not self.can_claim()
        rows = []
        for i, grants in enumerate(self.cycle):
            if i < nxt or (i == nxt and claimed_today):
                st = 'claimed'
            elif i == nxt:
                st = 'today'
            else:
                st = 'upcoming'
            rows.append({'day': i + 1, 'grants': grants, 'state': st})
        if claimed_today and nxt == 0 and self.state['total']:      # a finished cycle: show the next one fresh
            for r in rows:
                r['state'] = 'claimed' if r['day'] == len(rows) else 'upcoming'
        return rows

    # -- claiming --------------------------------------------------------------------------------------------
    def claim(self):
        """Claim today's reward. Returns the TxResult (result.reward_text lists what was given)."""
        from systems.economy.transaction_manager import TxResult
        if not self.cycle:
            return TxResult(False, 'error', 'NO REWARDS CONFIGURED')
        if not self.can_claim():
            return TxResult(False, 'claimed', 'ALREADY CLAIMED TODAY')
        idx = self.next_index()
        credits, grants = {}, []
        for g in self.cycle[idx]:
            if g['type'] == 'currency':
                credits[g['id']] = credits.get(g['id'], 0) + g['amount']
            else:
                room = self.inventory.room(g['id'])
                if room > 0:
                    grants.append(Grant(g['id'], min(g['qty'], room), 'daily', {'source': 'daily reward'}, required=False))
                else:                                         # already owned: the explicit fallback reward instead
                    for f in g.get('fallback', []):
                        credits[f['id']] = credits.get(f['id'], 0) + f['amount']
        today = self.today_key()
        tx = Transaction('daily', 'DAY %d REWARD' % (idx + 1), credits=credits, grants=grants,
                         once_key='daily:' + today, stat='daily_claims')
        # the counters move in the same transaction: wrap them via a pre-commit hook by editing state now and
        # relying on the snapshot to undo them if the transaction fails
        st = self.state
        snap = dict(st)
        st['last_claim'] = today
        nxt = idx + 1
        if nxt >= len(self.cycle):
            nxt = 0
            st['cycles'] += 1
        st['index'] = nxt
        st['total'] += 1
        result = self.transactions.execute(tx)
        if not result.ok:
            st.update(snap)
            return result
        result.day = idx + 1
        if self.events is not None:
            self.events.emit('daily_claimed', result=result, day=idx + 1)
        return result
