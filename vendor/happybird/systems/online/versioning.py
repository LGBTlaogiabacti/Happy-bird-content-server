"""Dotted version numbers. The GAME version (2.5.0) and the CONTENT version (2.5.3) are separate things."""
import re

_VERSION_RE = re.compile(r'^[0-9]{1,4}(\.[0-9]{1,4}){1,3}$')


def is_valid_version(text):
    return isinstance(text, str) and bool(_VERSION_RE.match(text))


def parse_version(text):
    """'2.5.10' -> (2, 5, 10). Raises ValueError for anything that is not a plain dotted number."""
    if not is_valid_version(text):
        raise ValueError('invalid version: %r' % (text,))
    parts = [int(p) for p in text.split('.')]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts)


def compare_versions(a, b):
    """-1, 0 or 1."""
    pa, pb = parse_version(a), parse_version(b)
    return (pa > pb) - (pa < pb)


def at_least(game_version, minimum):
    """True when `game_version` >= `minimum`."""
    return compare_versions(game_version, minimum) >= 0
