"""Time handling for rotations and daily rewards.

Everything date based goes through a Clock (so tests can move time) and a DateGuard
(so a wrong system clock can neither re-roll the shop nor claim a reward twice).
"""
import datetime
import time


class Clock(object):
    """The real clock."""

    def now(self):
        return time.time()

    def today(self):
        try:
            return datetime.date.fromtimestamp(self.now())
        except (OverflowError, OSError, ValueError):
            return datetime.date(2000, 1, 1)


class FixedClock(Clock):
    """A clock you can set and advance (tests, previews)."""

    def __init__(self, year=2026, month=12, day=12, hour=12):
        self._ts = time.mktime(datetime.datetime(year, month, day, hour, 0, 0).timetuple())

    def now(self):
        return self._ts

    def set(self, year, month, day, hour=12):
        self._ts = time.mktime(datetime.datetime(year, month, day, hour, 0, 0).timetuple())

    def advance_days(self, days):
        d = datetime.datetime.fromtimestamp(self._ts) + datetime.timedelta(days=days)
        self._ts = time.mktime(d.timetuple())

    def advance_seconds(self, seconds):
        self._ts += seconds


def day_key(date):
    return date.isoformat()


def week_key(date):
    year, week, _weekday = date.isocalendar()
    return '%04d-W%02d' % (year, week)


def parse_day_key(text):
    """'2026-12-12' -> date, or None."""
    try:
        return datetime.date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except (TypeError, ValueError, IndexError):
        return None


def seconds_until_next_day(clock):
    now = datetime.datetime.fromtimestamp(clock.now())
    tomorrow = datetime.datetime.combine(now.date() + datetime.timedelta(days=1), datetime.time(0, 0))
    return max(0, int((tomorrow - now).total_seconds()))


def seconds_until_next_week(clock):
    now = datetime.datetime.fromtimestamp(clock.now())
    days = 7 - now.date().weekday()                      # next Monday 00:00
    target = datetime.datetime.combine(now.date() + datetime.timedelta(days=days), datetime.time(0, 0))
    return max(0, int((target - now).total_seconds()))


def format_countdown(seconds):
    seconds = max(0, int(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return '%dD %02dH' % (days, hours)
    return '%02d:%02d:%02d' % (hours, minutes, secs)


class DateGuard(object):
    """Gives the shop a 'today' that survives a wrong system clock.

    * A small step backwards (the clock was set back by a day or two) is ignored: today stays at the
      latest day ever seen, so nothing re-rolls and no reward can be claimed twice.
    * A big jump into the future that is then undone (clock set to 2030 and back) would lock the player
      out for years, so a recorded day more than MAX_FUTURE_DAYS ahead of the real clock is treated as a
      mistake: the guard trusts the present and reports `rewound`.
    """
    MAX_FUTURE_DAYS = 2

    def __init__(self, clock, state):
        self.clock = clock
        self.state = state            # the shop state dict: uses and updates 'last_seen_ts'
        self.rewound = False

    def today(self):
        real = self.clock.today()
        ts = self.state.get('last_seen_ts', 0)
        seen = None
        if isinstance(ts, (int, float)) and ts > 0:
            try:
                seen = datetime.date.fromtimestamp(ts)
            except (OverflowError, OSError, ValueError):
                seen = None
        if seen is not None and seen > real:
            if (seen - real).days > self.MAX_FUTURE_DAYS:
                self.rewound = True
                self.state['last_seen_ts'] = self.clock.now()
                return real
            return seen
        self.state['last_seen_ts'] = max(float(ts) if isinstance(ts, (int, float)) else 0.0, self.clock.now())
        return real

    def now(self):
        return self.clock.now()
