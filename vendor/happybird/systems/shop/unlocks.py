"""Unlock conditions: the data-driven gates in front of shop items.

A condition is a small dict in an item's "unlock_conditions" list. ALL conditions of an item must hold.

    {"type": "achievement", "id": "hold_breath"}          an existing Achievement is unlocked
    {"type": "level", "min": 10}                           Player Profile level
    {"type": "weather", "id": "cosmic"}                    that weather was discovered
    {"type": "weather_count", "min": 10}                   at least N weathers discovered
    {"type": "event", "id": "cosmic_collapse"}             that Power-Up random event was met
    {"type": "event_count", "min": 5}
    {"type": "stat", "name": "best_score", "min": 40}      a number the game/profile already tracks
    {"type": "owns", "id": "bird_cosmic"}                  another shop item is owned
    {"type": "any", "of": [ ...conditions ]} / {"type": "all", "of": [ ... ]}

Nothing is duplicated here: the evaluator only READS the existing achievement, weather, event and profile
systems through a GameStateView (see systems/integration/game_state.py). The shop never keeps its own copy
of "is this achievement done".
"""
from systems.common.util import is_num, upper_text

STAT_NAMES = ('best_score', 'games', 'pipes', 'achievements', 'weather_found', 'events_seen',
              'playtime_hours', 'level', 'purchases', 'items_owned')


class GameStateView(object):
    """What the shop needs to know about the game. The real adapter lives in integration/game_state.py;
    this base class answers 'nothing yet' and is what tests subclass."""

    def achievement_done(self, key):
        return False

    def achievement_name(self, key):
        return None

    def level(self):
        return 1

    def weather_found(self, wid):
        return False

    def weather_name(self, wid):
        return None

    def weather_count(self):
        return 0

    def event_seen(self, eid):
        return False

    def event_name(self, eid):
        return None

    def event_count(self):
        return 0

    def stat(self, name):
        return 0

    def mode_ids(self):
        return ()


class ConditionResult(object):
    __slots__ = ('met', 'text', 'progress')

    def __init__(self, met, text, progress=None):
        self.met = bool(met)
        self.text = text
        self.progress = progress            # (current, needed) or None


def validate_conditions(conditions, path='unlock_conditions'):
    """List of problems (empty = valid)."""
    problems = []
    if conditions is None:
        return problems
    if not isinstance(conditions, list):
        return ['%s must be a list' % path]
    for i, cond in enumerate(conditions):
        where = '%s[%d]' % (path, i)
        if not isinstance(cond, dict):
            problems.append('%s must be an object' % where)
            continue
        kind = cond.get('type')
        if kind in ('achievement', 'weather', 'event', 'owns'):
            if not isinstance(cond.get('id'), str) or not cond.get('id'):
                problems.append('%s needs an "id"' % where)
        elif kind in ('level', 'weather_count', 'event_count'):
            if not is_num(cond.get('min')) or cond['min'] < 1:
                problems.append('%s needs "min" >= 1' % where)
        elif kind == 'stat':
            if cond.get('name') not in STAT_NAMES:
                problems.append('%s: unknown stat "%s"' % (where, cond.get('name')))
            if not is_num(cond.get('min')):
                problems.append('%s needs "min"' % where)
        elif kind in ('any', 'all'):
            problems.extend(validate_conditions(cond.get('of'), where + '.of'))
            if not cond.get('of'):
                problems.append('%s needs a non-empty "of" list' % where)
        else:
            problems.append('%s: unknown condition type "%s"' % (where, kind))
    return problems


class UnlockEvaluator(object):
    """Checks conditions against the game (read-only) and the shop's own inventory."""

    def __init__(self, view, owns=None):
        self.view = view
        self.owns = owns or (lambda item_id: False)

    def evaluate_one(self, cond):
        v = self.view
        kind = cond.get('type')
        if kind == 'achievement':
            name = v.achievement_name(cond['id']) or cond['id'].replace('_', ' ')
            return ConditionResult(v.achievement_done(cond['id']), 'ACHIEVEMENT: ' + upper_text(name))
        if kind == 'level':
            cur = v.level()
            return ConditionResult(cur >= cond['min'], 'REACH LEVEL %d' % cond['min'], (min(cur, cond['min']), cond['min']))
        if kind == 'weather':
            name = v.weather_name(cond['id']) or cond['id'].replace('_', ' ')
            return ConditionResult(v.weather_found(cond['id']), 'DISCOVER WEATHER: ' + upper_text(name))
        if kind == 'weather_count':
            cur = v.weather_count()
            return ConditionResult(cur >= cond['min'], 'DISCOVER %d WEATHERS' % cond['min'], (min(cur, cond['min']), cond['min']))
        if kind == 'event':
            name = v.event_name(cond['id']) or cond['id'].replace('_', ' ')
            return ConditionResult(v.event_seen(cond['id']), 'MEET EVENT: ' + upper_text(name))
        if kind == 'event_count':
            cur = v.event_count()
            return ConditionResult(cur >= cond['min'], 'MEET %d EVENTS' % cond['min'], (min(cur, cond['min']), cond['min']))
        if kind == 'stat':
            cur = v.stat(cond['name'])
            labels = {'best_score': 'BEST SCORE %d', 'games': 'PLAY %d GAMES', 'pipes': 'PASS %d PIPES',
                      'achievements': 'EARN %d ACHIEVEMENTS', 'weather_found': 'DISCOVER %d WEATHERS',
                      'events_seen': 'MEET %d EVENTS', 'playtime_hours': 'PLAY %d HOURS', 'level': 'REACH LEVEL %d',
                      'purchases': 'MAKE %d PURCHASES', 'items_owned': 'OWN %d ITEMS'}
            need = int(cond['min'])
            return ConditionResult(cur >= need, labels.get(cond['name'], 'STAT') % need, (min(int(cur), need), need))
        if kind == 'owns':
            return ConditionResult(self.owns(cond['id']), 'OWN ' + upper_text(cond['id'].replace('_', ' ')))
        if kind in ('any', 'all'):
            results = [self.evaluate_one(c) for c in cond.get('of', ())]
            met = any(r.met for r in results) if kind == 'any' else all(r.met for r in results)
            joiner = ' OR ' if kind == 'any' else ' AND '
            return ConditionResult(met, joiner.join(r.text for r in results))
        return ConditionResult(False, 'UNKNOWN CONDITION')

    def evaluate(self, conditions):
        """(all met?, [ConditionResult, ...])"""
        results = [self.evaluate_one(c) for c in conditions or ()]
        return all(r.met for r in results), results

    def met(self, conditions):
        return self.evaluate(conditions)[0]
