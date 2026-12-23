"""Small helpers shared by the shop systems (no pygame, no game imports)."""
import hashlib
import math
import random


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def as_int(value, default=0, lo=0, hi=10 ** 9):
    """Clamp anything number-like to an int in [lo, hi]; garbage gives the default."""
    if not is_num(value):
        return default
    return max(lo, min(hi, int(value)))


def as_str(value, default='', maxlen=80):
    return value[:maxlen] if isinstance(value, str) else default


def stable_seed(*parts):
    """An int seed derived only from the text of the parts (same on every run and platform)."""
    digest = hashlib.sha256('|'.join(str(p) for p in parts).encode('utf-8')).hexdigest()
    return int(digest[:15], 16)


def seeded_rng(*parts):
    return random.Random(stable_seed(*parts))


def clean_price(raw):
    """{currency: positive int}; anything else is dropped."""
    out = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            if isinstance(key, str) and is_num(value) and int(value) > 0:
                out[key] = int(value)
    return out


def add_prices(a, b):
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) + v
    return out


def format_amount(n):
    """12345 -> '12,345' (digits only: the pixel font draws these)."""
    n = int(n)
    return '{:,}'.format(n)


def short_amount(n):
    n = int(n)
    if n < 10000:
        return str(n)
    if n < 1000000:
        return '%.1fK' % (n / 1000.0)
    return '%.2fM' % (n / 1000000.0)


def upper_text(text):
    """Text for the pixel font: upper-case, characters it cannot draw replaced by a space or a close relative."""
    if not isinstance(text, str):
        return ''
    table = {'&': ' AND ', '"': "'", ';': ',', '[': '(', ']': ')', '{': '(', '}': ')', '’': "'",
             '–': '-', '—': '-', '•': '*', '@': ' AT ', '$': '', '^': '', '|': '/'}
    out = []
    for ch in text.upper():
        out.append(table.get(ch, ch))
    return ''.join(out)
