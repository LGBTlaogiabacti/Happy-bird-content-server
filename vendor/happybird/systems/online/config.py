"""OnlineConfig: the ONE place that knows the content endpoint.

    data/online/content_config.json         shipped, read-only: endpoint + limits (edit THIS file to set the server)
    downloaded_content/online_settings.json the player's two toggles (auto_update, check_on_startup)

Nothing else in the code base contains a URL. The shipped file holds a PLACEHOLDER host: while it is unchanged the
system never opens a connection and reports "content server is not configured".

Only requests to the configured HTTPS origin are allowed (scheme + host + port); see connection_manager.
"""
import json
import os
import re

try:                                    # urllib.parse is pure python and part of the standard library
    from urllib.parse import urlsplit
except ImportError:                     # pragma: no cover
    urlsplit = None

PLACEHOLDER_HOST = 'your_official_domain'
_RESERVED_SUFFIXES = ('.invalid', '.example', '.test', '.localhost')
_RESERVED_HOSTS = ('example.com', 'example.org', 'example.net')

DEFAULTS = {
    'enabled': True,
    'base_url': 'https://YOUR_OFFICIAL_DOMAIN/content/',
    'manifest_path': 'manifest.json',
    'signature_path': 'signatures/manifest.sig',
    'connect_timeout': 8,
    'read_timeout': 20,
    'max_retries': 3,
    'retry_backoff': 1.0,
    'auto_update': True,
    'check_on_startup': True,
    'max_manifest_bytes': 262144,
    'max_item_bytes': 16384,
    'max_items': 500,
    'max_total_download_bytes': 8 * 1024 * 1024,
    'public_key': '',
    'require_signature': False,
    'startup_delay': 1.5,
}
_NUMERIC = {'connect_timeout': (1, 120, float), 'read_timeout': (1, 300, float), 'max_retries': (0, 6, int),
            'retry_backoff': (0.0, 30.0, float), 'max_manifest_bytes': (1024, 4 * 1024 * 1024, int),
            'max_item_bytes': (256, 262144, int), 'max_items': (1, 5000, int),
            'max_total_download_bytes': (1024, 128 * 1024 * 1024, int), 'startup_delay': (0.0, 60.0, float)}
_BOOLS = ('enabled', 'auto_update', 'check_on_startup', 'require_signature')
_HEX_KEY = re.compile(r'^[0-9a-fA-F]{64}$')


class ConfigError(Exception):
    pass


def parse_base_url(url):
    """(origin, base_url) for a valid https URL, else raises ConfigError. A trailing slash is added."""
    if not isinstance(url, str) or not url or len(url) > 300:
        raise ConfigError('base_url missing')
    if any(ord(c) < 33 or ord(c) > 126 for c in url):
        raise ConfigError('base_url contains unsafe characters')
    parts = urlsplit(url)
    if parts.scheme != 'https':
        raise ConfigError('base_url must use https')
    if not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ConfigError('base_url must be a plain https host/path')
    try:
        port = parts.port or 443
    except ValueError:
        raise ConfigError('invalid port')
    path = parts.path or '/'
    if not path.endswith('/'):
        path += '/'
    if '..' in path.split('/') or '//' in path or '%' in path or '\\' in url:
        raise ConfigError('base_url path is not allowed')
    host = parts.hostname.lower()
    return (host, port), 'https://%s%s%s' % (host, '' if port == 443 else ':%d' % port, path)


def is_placeholder_host(host):
    host = (host or '').lower()
    return (PLACEHOLDER_HOST in host or host in _RESERVED_HOSTS or host.endswith(_RESERVED_SUFFIXES)
            or host.endswith(tuple('.' + h for h in _RESERVED_HOSTS)))


def _read_json(path):
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class OnlineConfig(object):
    def __init__(self, shipped=None, settings=None):
        """`shipped` / `settings` are dicts (or None). Invalid values fall back to the defaults, never raise."""
        self.problems = []
        values = dict(DEFAULTS)
        for source in (shipped, settings):
            if isinstance(source, dict):
                for key in DEFAULTS:
                    if key in source and (source is shipped or key in ('auto_update', 'check_on_startup')):
                        values[key] = source[key]
        for key in _BOOLS:
            if not isinstance(values[key], bool):
                self.problems.append('%s must be true or false' % key)
                values[key] = DEFAULTS[key]
        for key, (low, high, kind) in _NUMERIC.items():
            value = values[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                self.problems.append('%s must be a number' % key)
                value = DEFAULTS[key]
            values[key] = kind(min(high, max(low, value)))
        for key in ('manifest_path', 'signature_path'):
            if not isinstance(values[key], str) or not _safe_rel(values[key]):
                self.problems.append('%s is not a safe relative path' % key)
                values[key] = DEFAULTS[key]
        key_text = values['public_key']
        if key_text and not (isinstance(key_text, str) and _HEX_KEY.match(key_text)):
            self.problems.append('public_key must be 64 hex characters (Ed25519)')
            values['public_key'] = ''
            values['require_signature'] = True            # a broken key never downgrades to "unsigned": fail closed
        self.__dict__.update(values)
        self.public_key = (self.public_key or '').lower()
        self.origin = None
        self.url_ok = False
        try:
            self.origin, self.base_url = parse_base_url(values['base_url'])
            self.url_ok = True
        except ConfigError as error:
            self.problems.append(str(error))
            self.base_url = ''
        self.placeholder = (not self.url_ok) or is_placeholder_host(self.origin[0])

    @classmethod
    def load(cls, config_path, settings_path=None):
        shipped = _read_json(config_path) if config_path and os.path.exists(config_path) else {}
        settings = _read_json(settings_path) if settings_path and os.path.exists(settings_path) else {}
        return cls(shipped, settings)

    @property
    def configured(self):
        """True when a real (non-placeholder) https endpoint is set and online content is enabled."""
        return self.enabled and self.url_ok and not self.placeholder

    @property
    def signature_required(self):
        return bool(self.public_key) or self.require_signature

    def url_for(self, rel):
        return self.base_url + rel


def _safe_rel(path):
    return (isinstance(path, str) and 0 < len(path) <= 120 and not path.startswith('/') and '..' not in path
            and '\\' not in path and '%' not in path and ':' not in path and '//' not in path
            and re.match(r'^[A-Za-z0-9_./-]+$', path) is not None)


def safe_relative_path(path):
    """True when `path` is a plain relative URL path (no traversal, no scheme, no encoding tricks)."""
    return _safe_rel(path)
