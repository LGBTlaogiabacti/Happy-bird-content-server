"""RemoteItemValidator: a strict WHITELIST schema for downloaded cosmetic JSON.

A file is not trusted because it came from the official server. Every file is checked, in this order:
size -> UTF-8 -> JSON syntax (no duplicate keys, no NaN/Infinity) -> top-level shape -> whitelisted fields only ->
field rules -> render rules (op names from the trusted renderer, integer colours 0..255, bounded lists).

The result is a NEW dictionary rebuilt from validated fields only (`ValidatedItem.data`); nothing from the raw file
reaches the item database except through that dictionary. Unknown fields are REJECTED, except keys that start with
"_" (author comments, e.g. "_comment") which are dropped and ignored (documented compatibility policy).

Remote content can describe: bird skins and pipe skins. It cannot set `acquisition`, `assets`, `slot`, `effect`,
`stackable`, `modes`, `conflicts` or `tier`, cannot grant itself for free, and cannot point at files.
"""
import json
import re

from systems.items.cosmetic_manager import OP_TARGETS, SKIN_BASES, SKIN_OPS, validate_render
from systems.online.states import OnlineError

REMOTE_CATEGORIES = ('bird_skin', 'pipe_skin')
ALLOWED_FIELDS = ('id', 'name', 'description', 'category', 'rarity', 'price', 'tags', 'render', 'order', 'version',
                  'availability', 'unlock_conditions', 'secret', 'hint', 'rotation', 'bundle_eligible', 'schema')
ID_RE = re.compile(r'^[a-z0-9_]{2,48}$')
TAG_RE = re.compile(r'^[a-z0-9_ -]{1,24}$')
EVENT_RE = re.compile(r'^[a-z0-9_]{1,40}$')
DEFAULT_RARITIES = ('common', 'uncommon', 'rare', 'epic', 'legendary')
DEFAULT_PRICE_LIMITS = {'coins': 1000000, 'gems': 100000}
MAX_OPS = 12
MAX_ORDER = 99999
BINARY_MAGICS = ((b'MZ', 'a Windows executable'), (b'PK', 'an archive'), (b'\x7fELF', 'an executable'),
                 (b'#!', 'a script'), (b'\xca\xfe\xba\xbe', 'compiled code'))

OP_KEYS = {
    'colorize': ('op', 'target', 'color', 'top', 'bottom'),
    'hue': ('op', 'target', 'shift'),
    'tint': ('op', 'target', 'color'),
    'multiply': ('op', 'target', 'color'),
    'speckle': ('op', 'target', 'color'),
    'outline': ('op', 'color'),
    'brighten': ('op', 'target', 'amount'),
}


class ContentRules(object):
    """What the validator needs to know about the local game (rarities, currencies, events)."""

    def __init__(self, rarities=None, price_limits=None, event_ids=None, max_item_bytes=16384):
        self.rarities = tuple(rarities or DEFAULT_RARITIES)
        self.price_limits = dict(price_limits or DEFAULT_PRICE_LIMITS)
        self.event_ids = None if event_ids is None else set(event_ids)
        self.max_item_bytes = max_item_bytes

    @classmethod
    def from_shop_config(cls, config, max_item_bytes=16384):
        limits = {}
        for cur in config.currencies:
            if cur.get('kind', 'currency') == 'currency' and cur['id'] in DEFAULT_PRICE_LIMITS:
                limits[cur['id']] = DEFAULT_PRICE_LIMITS[cur['id']]
        events = [e.get('id') for e in config.events if isinstance(e.get('id'), str)]
        return cls(config.rarity_order, limits or None, events, max_item_bytes)


class ValidatedItem(object):
    def __init__(self, data, warnings):
        self.data = data              # sanitised dict, safe to hand to ItemDatabase.validate
        self.warnings = warnings


def _fail(detail):
    raise OnlineError('invalid_content', detail)


def _no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError('duplicate key %r' % key)
        out[key] = value
    return out


def _bad_constant(name):
    raise ValueError('constant %s is not allowed' % name)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _color(value, where):
    if not (isinstance(value, list) and len(value) == 3 and all(_is_int(c) and 0 <= c <= 255 for c in value)):
        _fail('%s must be [r, g, b] with integers 0..255' % where)
    return list(value)


def _text(value, where, low, high):
    if not isinstance(value, str) or not low <= len(value.strip()) <= high:
        _fail('%s must be text of %d..%d characters' % (where, low, high))
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        _fail('%s contains control characters' % where)
    return value.strip()


def _ops(ops, where):
    if not isinstance(ops, list) or not 1 <= len(ops) <= MAX_OPS:
        _fail('%s must be a list of 1..%d operations' % (where, MAX_OPS))
    clean = []
    for i, op in enumerate(ops):
        tag = '%s[%d]' % (where, i)
        if not isinstance(op, dict) or op.get('op') not in SKIN_OPS:
            _fail('%s: unsupported operation (allowed: %s)' % (tag, ', '.join(SKIN_OPS)))
        kind = op['op']
        extra = set(op) - set(OP_KEYS[kind])
        if extra:
            _fail('%s: unknown field(s) %s' % (tag, ', '.join(sorted(str(k) for k in extra))))
        out = {'op': kind}
        if 'target' in op:
            if op['target'] not in OP_TARGETS:
                _fail('%s: bad target' % tag)
            out['target'] = op['target']
        for key in ('color', 'top', 'bottom'):
            if key in op:
                out[key] = _color(op[key], '%s.%s' % (tag, key))
        if kind == 'colorize' and not ('color' in out or ('top' in out and 'bottom' in out)):
            _fail('%s: colorize needs color or top+bottom' % tag)
        if kind in ('tint', 'multiply', 'speckle', 'outline') and 'color' not in out:
            _fail('%s: needs color' % tag)
        if kind == 'hue':
            shift = op.get('shift')
            if isinstance(shift, bool) or not isinstance(shift, (int, float)) or not -360 <= shift <= 360:
                _fail('%s: shift must be -360..360' % tag)
            out['shift'] = shift
        if kind == 'brighten':
            amount = op.get('amount')
            if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not -255 <= amount <= 255:
                _fail('%s: amount must be -255..255' % tag)
            out['amount'] = amount
        clean.append(out)
    return clean


def _render(kind, render):
    if not isinstance(render, dict):
        _fail('render must be an object')
    if kind == 'bird_skin':
        if set(render) - {'recipe', 'skin'} or ('recipe' in render) == ('skin' in render):
            _fail('bird render needs exactly one of "recipe" or "skin"')
        if 'skin' in render:
            if render['skin'] not in SKIN_BASES:
                _fail('render.skin must be one of %s' % ', '.join(SKIN_BASES))
            return {'skin': render['skin']}
        recipe = render['recipe']
        if not isinstance(recipe, dict) or set(recipe) - {'base', 'ops'}:
            _fail('render.recipe must contain only "base" and "ops"')
        if recipe.get('base') not in SKIN_BASES:
            _fail('recipe.base must be one of %s' % ', '.join(SKIN_BASES))
        return {'recipe': {'base': recipe['base'], 'ops': _ops(recipe.get('ops'), 'recipe.ops')}}
    # pipe_skin
    if set(render) - {'ops', 'night_ops'}:
        _fail('pipe render may only contain "ops" and "night_ops"')
    out = {'ops': _ops(render.get('ops'), 'render.ops')}
    if 'night_ops' in render:
        out['night_ops'] = _ops(render['night_ops'], 'render.night_ops')
    return out


def validate_item_bytes(raw, entry_id, entry_type, entry_version, rules):
    """Raw file bytes -> ValidatedItem. Raises OnlineError('invalid_content') / ('too_large')."""
    if not isinstance(raw, (bytes, bytearray)):
        _fail('content is not bytes')
    raw = bytes(raw)
    if len(raw) > rules.max_item_bytes:
        raise OnlineError('too_large', '%d bytes exceeds %d' % (len(raw), rules.max_item_bytes))
    if not raw:
        _fail('empty file')
    for magic, what in BINARY_MAGICS:
        if raw.startswith(magic):
            _fail('file looks like %s, not JSON' % what)
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        _fail('not valid UTF-8')
    if text.startswith('\ufeff'):
        _fail('UTF-8 byte-order mark is not allowed')
    if '\x00' in text:
        _fail('NUL byte in file')
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_bad_constant)
    except (ValueError, RecursionError) as error:
        _fail('invalid JSON: %s' % error)
    if not isinstance(data, dict):
        _fail('top level must be an object')
    data = {k: v for k, v in data.items() if not (isinstance(k, str) and k.startswith('_'))}
    unknown = [k for k in data if k not in ALLOWED_FIELDS]
    if unknown:
        _fail('unknown field(s): %s' % ', '.join(sorted(str(k) for k in unknown)))

    warnings = []
    out = {}
    if data.get('id') != entry_id or not isinstance(data.get('id'), str) or not ID_RE.match(data['id']):
        _fail('id must equal the manifest id "%s"' % entry_id)
    out['id'] = entry_id
    out['name'] = _text(data.get('name'), 'name', 1, 40)
    out['description'] = _text(data['description'], 'description', 0, 200) if 'description' in data else ''
    if data.get('category') not in REMOTE_CATEGORIES or data.get('category') != entry_type:
        _fail('category must be "%s"' % entry_type)
    out['category'] = entry_type
    rarity = data.get('rarity', 'common')
    if rarity not in rules.rarities:
        _fail('unknown rarity %r' % (rarity,))
    out['rarity'] = rarity
    price = data.get('price')
    if not isinstance(price, dict) or not price:
        _fail('price must be an object like {"coins": 600}')
    out['price'] = {}
    for cid, amount in price.items():
        limit = rules.price_limits.get(cid)
        if limit is None:
            _fail('currency %r cannot be used for remote items' % (cid,))
        if not _is_int(amount) or not 1 <= amount <= limit:
            _fail('price.%s must be an integer 1..%d' % (cid, limit))
        out['price'][cid] = amount
    if 'tags' in data:
        tags = data['tags']
        if not isinstance(tags, list) or len(tags) > 8 or not all(isinstance(t, str) and TAG_RE.match(t) for t in tags):
            _fail('tags must be up to 8 short lowercase words')
        out['tags'] = list(tags)
    out['render'] = _render(entry_type, data.get('render'))
    if 'order' in data:
        if not _is_int(data['order']) or not 0 <= data['order'] <= MAX_ORDER:
            _fail('order must be an integer 0..%d' % MAX_ORDER)
        out['order'] = data['order']
    if 'version' in data and data['version'] != entry_version:
        _fail('version %r does not match the manifest (%r)' % (data['version'], entry_version))
    if 'schema' in data and data['schema'] != 1:
        _fail('unsupported item schema %r' % (data['schema'],))
    if 'availability' in data:
        avail = data['availability']
        if not isinstance(avail, dict) or set(avail) - {'type', 'event'} or avail.get('type') not in ('permanent', 'seasonal', 'event'):
            _fail('availability must be {"type": permanent|seasonal|event, "event": id}')
        if avail['type'] != 'permanent':
            event = avail.get('event')
            if not isinstance(event, str) or not EVENT_RE.match(event):
                _fail('availability.event is required for %s' % avail['type'])
            if rules.event_ids is not None and event not in rules.event_ids:
                _fail('unknown event "%s"' % event)
        out['availability'] = dict(avail)
    if 'unlock_conditions' in data:
        conds = data['unlock_conditions']
        if not isinstance(conds, list) or len(conds) > 3 or not all(isinstance(c, dict) for c in conds):
            _fail('unlock_conditions must be a list of up to 3 objects')
        from systems.shop.unlocks import validate_conditions
        problems = validate_conditions(conds)
        if problems:
            _fail('unlock_conditions: ' + '; '.join(problems))
        out['unlock_conditions'] = json.loads(json.dumps(conds))
    if 'secret' in data:
        if not isinstance(data['secret'], bool):
            _fail('secret must be true/false')
        out['secret'] = data['secret']
    if 'hint' in data:
        out['hint'] = _text(data['hint'], 'hint', 0, 80)
    if 'rotation' in data:
        rot = data['rotation']
        if not isinstance(rot, list) or not all(r in ('daily', 'weekly') for r in rot):
            _fail('rotation must be a list of "daily" / "weekly"')
        out['rotation'] = list(rot)
    if 'bundle_eligible' in data:
        if not isinstance(data['bundle_eligible'], bool):
            _fail('bundle_eligible must be true/false')
        out['bundle_eligible'] = data['bundle_eligible']

    problems = validate_render('skin' if entry_type == 'bird_skin' else 'pipe', out['render'])   # trusted second opinion
    if problems:
        _fail('render: ' + '; '.join(problems))
    return ValidatedItem(out, warnings)
