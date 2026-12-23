"""Shop events: a tiny publish/subscribe bus for UI feedback, and the seasonal / event calendar.

EventBus      purchase_success, purchase_failed, reward_granted, equipped, unequipped, ... (UI toasts, sounds)
EventCalendar answers "is the Winter Festival on today?" for items with availability seasonal / event.
"""
import datetime


class EventBus(object):
    def __init__(self):
        self._subscribers = {}
        self.log = []                                  # the last events (handy in tests and for debugging)

    def subscribe(self, name, callback):
        self._subscribers.setdefault(name, []).append(callback)

    def emit(self, name, **data):
        self.log.append((name, data))
        del self.log[:-50]
        for callback in list(self._subscribers.get(name, ())) + list(self._subscribers.get('*', ())):
            try:
                callback(name, data)
            except Exception:                          # a broken listener must never break a transaction
                pass


_MONTHS = ('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC')


def _parse(text, today):
    """'12-01' (recurring) or '2026-12-20' (one-off) -> (month, day, year or None)."""
    try:
        parts = [int(p) for p in text.split('-')]
    except (AttributeError, ValueError):
        return None
    if len(parts) == 2:
        return parts[0], parts[1], None
    if len(parts) == 3:
        return parts[1], parts[2], parts[0]
    return None


class CalendarEvent(object):
    def __init__(self, raw):
        self.id = raw.get('id')
        self.name = raw.get('name', str(self.id)).upper()
        self.recurring = raw.get('kind', 'seasonal') != 'event'
        self.start_text = raw.get('start', '')
        self.end_text = raw.get('end', '')
        self.valid = isinstance(self.id, str) and _parse(self.start_text, None) and _parse(self.end_text, None)

    def window(self, year):
        """(start date, end date) of the occurrence that begins in `year` (recurring) or the one-off window."""
        sm, sd, sy = _parse(self.start_text, None)
        em, ed, ey = _parse(self.end_text, None)
        try:
            if not self.recurring:
                return datetime.date(sy or year, sm, sd), datetime.date(ey or sy or year, em, ed)
            start = datetime.date(year, sm, sd)
            end = datetime.date(year, em, ed)
            if end < start:                                    # wraps over New Year
                end = datetime.date(year + 1, em, ed)
            return start, end
        except ValueError:
            return None, None

    def occurrences_near(self, today):
        years = (today.year - 1, today.year, today.year + 1) if self.recurring else (None,)
        out = []
        for y in years:
            start, end = self.window(y if y else today.year)
            if start is not None:
                out.append((start, end))
        return out

    def active(self, today):
        return any(s <= today <= e for s, e in self.occurrences_near(today))

    def window_now(self, today):
        for s, e in self.occurrences_near(today):
            if s <= today <= e:
                return s, e
        return None

    def next_start(self, today):
        future = sorted(s for s, _e in self.occurrences_near(today) if s > today)
        return future[0] if future else None


class EventCalendar(object):
    def __init__(self, raw_events):
        self.events = {}
        self.errors = []
        for raw in raw_events or ():
            ev = CalendarEvent(raw)
            if not ev.valid:
                self.errors.append('bad event definition: %r' % (raw,))
                continue
            self.events[ev.id] = ev

    def active_events(self, today):
        return [e for e in self.events.values() if e.active(today)]

    def is_active(self, event_id, today):
        ev = self.events.get(event_id)
        return bool(ev and ev.active(today))

    def availability(self, item, today):
        """(available now?, text shown to the player). Never hides the truth about an item's availability."""
        avail = item.availability
        kind = avail['type']
        if kind == 'permanent':
            return True, ''
        if kind == 'exclusive':
            return False, 'PERMANENT EXCLUSIVE - EARNED ONLY'
        ev = self.events.get(avail['event'])
        if ev is None:
            return False, 'NOT AVAILABLE'
        window = ev.window_now(today)
        if window is not None:
            end = window[1]
            left = (end - today).days
            when = 'LAST DAY' if left == 0 else 'ENDS IN %d DAYS' % left if left < 8 else 'UNTIL %02d %s' % (end.day, _MONTHS[end.month - 1])
            return True, '%s: %s' % (ev.name, when)
        nxt = ev.next_start(today)
        if ev.recurring and nxt is not None:
            return False, '%s: RETURNS IN %d DAYS' % (ev.name, (nxt - today).days)
        if nxt is not None:
            return False, '%s: STARTS IN %d DAYS' % (ev.name, (nxt - today).days)
        return False, '%s HAS ENDED' % ev.name
