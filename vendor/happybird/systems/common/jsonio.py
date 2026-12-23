"""Tolerant JSON loading for data files.

A broken data file must never crash the game: every loader returns (value, error)
and the caller decides what to do with the error (log it, skip the file, ...).
"""
import json
import os


def load_json(path):
    """Return (data, None) on success or (None, 'reason') on any problem."""
    try:
        with open(str(path), 'r', encoding='utf-8') as handle:
            return json.load(handle), None
    except FileNotFoundError:
        return None, 'file not found: %s' % os.path.basename(str(path))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return None, 'cannot read %s: %s' % (os.path.basename(str(path)), exc)


def json_files(directory):
    """Sorted *.json paths of a directory (empty list when it does not exist)."""
    try:
        names = sorted(n for n in os.listdir(str(directory)) if n.lower().endswith('.json'))
    except OSError:
        return []
    return [os.path.join(str(directory), n) for n in names]
