"""Bridge to the game's OWN code (vendored under vendor/happybird, see VENDOR.json). Nothing here re-implements a schema:
validation, manifest parsing, signature checking and manifest building are the game's functions."""
import importlib
import importlib.util
import os
import sys

from .project import ROOT

VENDOR = os.path.join(ROOT, 'vendor', 'happybird')
_state = {}


def _ensure_path():
    if VENDOR not in sys.path:
        sys.path.insert(0, VENDOR)


def mod(name):
    _ensure_path()
    return importlib.import_module(name)


def rules():
    """ContentRules built from the vendored game data exactly like tools/build_content_manifest.py does."""
    if 'rules' not in _state:
        validator = mod('systems.online.content_validator')
        try:
            from systems.shop.config import ShopConfig
            _state['rules'] = validator.ContentRules.from_shop_config(ShopConfig(os.path.join(VENDOR, 'data')))
        except Exception:                                    # same fallback as the game's publisher tool
            _state['rules'] = validator.ContentRules()
    return _state['rules']


def validate_item_bytes(raw, item_id, kind, version):
    """Returns the game's ValidatedItem or raises its OnlineError(code, detail)."""
    return mod('systems.online.content_validator').validate_item_bytes(raw, item_id, kind, version, rules())


def parse_manifest(raw, game_version):
    return mod('systems.online.manifest_manager').parse_manifest(raw, game_version)


def verify_signature(manifest_bytes, signature_blob, public_key_hex):
    return mod('systems.online.signature').verify_manifest_signature(manifest_bytes, signature_blob, public_key_hex)


def is_valid_version(text):
    return mod('systems.online.versioning').is_valid_version(text)


def compare_versions(a, b):
    return mod('systems.online.versioning').compare_versions(a, b)


def builder():
    """The game's publisher tool, loaded as a module (its build() computes hashes, sizes and version bumps)."""
    if 'builder' not in _state:
        _ensure_path()
        path = os.path.join(VENDOR, 'tools', 'build_content_manifest.py')
        spec = importlib.util.spec_from_file_location('hb_build_content_manifest', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _state['builder'] = module
    return _state['builder']


def error_text(error):
    return getattr(error, 'detail', None) or getattr(error, 'code', None) or str(error)
