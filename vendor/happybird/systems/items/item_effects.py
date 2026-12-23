"""The controlled item-effect system for Gameplay Items.

An item can only do what is listed in EFFECTS: it names an effect id and a value, the registry
validates the value, caps the total and writes the description the player reads in the shop.
There is no way for a data file to run code or invent a new kind of advantage.

Modes opt in explicitly: a mode lists the effect ids it implements (GameplayItemManager.register_mode).
An effect that a mode did not list is simply not applied there. Classic lists nothing.
"""
from systems.common.util import is_num

# Modes that may never receive gameplay items, whatever a data file says.
GAMEPLAY_FORBIDDEN_MODES = ('classic',)


class EffectSpec(object):
    """One allowed effect.

    kind     'passive' | 'consumable' | 'both'   which item types may use it
    lo, hi   allowed range of the item's value
    combine  how several active copies add up: 'sum' | 'max'
    cap      hard ceiling of the combined value (keeps stacking from becoming unfair)
    """

    def __init__(self, effect_id, kind, lo, hi, combine, cap, describe, integer=False, extra=None):
        self.id = effect_id
        self.kind = kind
        self.lo, self.hi = lo, hi
        self.combine = combine
        self.cap = cap
        self.describe_fn = describe
        self.integer = integer
        self.extra = extra or {}                # optional extra parameters: name -> (lo, hi, default)

    def validate(self, effect):
        """(clean effect dict, None) or (None, 'reason')."""
        value = effect.get('value')
        if not is_num(value) or not (self.lo <= value <= self.hi):
            return None, 'effect %s: value must be between %s and %s' % (self.id, self.lo, self.hi)
        clean = {'id': self.id, 'value': int(value) if self.integer else float(value)}
        for name, (lo, hi, default) in self.extra.items():
            v = effect.get(name, default)
            if not is_num(v) or not (lo <= v <= hi):
                return None, 'effect %s: %s must be between %s and %s' % (self.id, name, lo, hi)
            clean[name] = int(v)
        return clean, None

    def combine_values(self, values):
        if not values:
            return 0
        total = sum(values) if self.combine == 'sum' else max(values)
        return min(self.cap, total)

    def describe(self, effect):
        return self.describe_fn(effect)


def _pct(v):
    return int(round(v * 100))


EFFECTS = {}


def _register(spec):
    EFFECTS[spec.id] = spec


_register(EffectSpec('pickup_reach', 'passive', 0.02, 0.30, 'sum', 0.30,
                     lambda e: '+%d%% POWER-UP PICK-UP RANGE' % _pct(e['value'])))
_register(EffectSpec('coin_bonus', 'both', 0.02, 1.0, 'sum', 1.0,
                     lambda e: '+%d%% COINS FROM A RUN' % _pct(e['value'])))
_register(EffectSpec('start_shields', 'consumable', 1, 2, 'sum', 2,
                     lambda e: 'START THE RUN WITH %d SHIELD%s' % (e['value'], '' if e['value'] == 1 else 'S'),
                     integer=True))
_register(EffectSpec('score_bonus', 'consumable', 1, 2, 'max', 2,
                     lambda e: '+%d POINT%s PER PIPE FOR THE FIRST %d PIPES' % (
                         e['value'], '' if e['value'] == 1 else 'S', e.get('passes', 8)),
                     integer=True, extra={'passes': (1, 20, 8)}))
_register(EffectSpec('weather_scanner', 'passive', 1, 1, 'max', 1,
                     lambda e: 'SHOWS THE WEATHER AND ITS TIME LEFT', integer=True))
_register(EffectSpec('event_warning', 'passive', 0.2, 1.5, 'sum', 1.5,
                     lambda e: '+%.1f S EXTRA WARNING BEFORE A RANDOM EVENT' % e['value']))


def get_effect(effect_id):
    return EFFECTS.get(effect_id)


def validate_effect(effect, item_type):
    """Used by the item loader. (clean, None) or (None, reason)."""
    if not isinstance(effect, dict):
        return None, 'gameplay items need an "effect" object'
    spec = EFFECTS.get(effect.get('id'))
    if spec is None:
        return None, 'unknown effect "%s"' % (effect.get('id'),)
    if spec.kind != 'both' and spec.kind != item_type:
        return None, 'effect %s cannot be used by a %s item' % (spec.id, item_type)
    return spec.validate(effect)


def describe_effect(effect):
    spec = EFFECTS.get(effect.get('id')) if isinstance(effect, dict) else None
    return spec.describe(effect) if spec else ''
