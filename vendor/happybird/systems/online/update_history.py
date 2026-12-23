"""UpdateHistory: a persistent, capped log of installs, updates, rejections, rollbacks and quarantines.

Entry: {"ts": float, "date": "YYYY-MM-DD HH:MM", "id": str, "version": int, "status": str, "error": str, "detail": str}
`error` is a short player-readable sentence; `detail` is a short technical note (never a traceback).
Statuses: installed, updated, failed, rejected, rolled_back, quarantined, withdrawn, restored, check.
"""
import threading
import time

from systems.online.paths import atomic_write_json, read_json_file

MAX_ENTRIES = 200
STATUSES = ('installed', 'updated', 'failed', 'rejected', 'rolled_back', 'quarantined', 'withdrawn', 'restored', 'check')


class UpdateHistory(object):
    def __init__(self, path, clock=time.time):
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        data = read_json_file(path, {})
        rows = data.get('entries') if isinstance(data, dict) else None
        self._entries = [self._clean(r) for r in rows if isinstance(r, dict)][:MAX_ENTRIES] if isinstance(rows, list) else []
        self._entries = [e for e in self._entries if e is not None]

    @staticmethod
    def _clean(row):
        try:
            return {'ts': float(row.get('ts', 0)), 'date': str(row.get('date', ''))[:16], 'id': str(row.get('id', ''))[:48],
                    'version': int(row.get('version', 0)), 'status': str(row.get('status', ''))[:16],
                    'error': str(row.get('error', ''))[:120], 'detail': str(row.get('detail', ''))[:200]}
        except (TypeError, ValueError):
            return None

    def record(self, item_id, version, status, error='', detail=''):
        now = self.clock()
        row = {'ts': now, 'date': time.strftime('%Y-%m-%d %H:%M', time.localtime(now)), 'id': item_id,
               'version': int(version or 0), 'status': status, 'error': error[:120], 'detail': detail[:200]}
        with self._lock:
            self._entries.insert(0, row)
            del self._entries[MAX_ENTRIES:]
            snapshot = {'schema': 1, 'entries': list(self._entries)}
        try:
            atomic_write_json(self.path, snapshot)
        except OSError:
            pass                                   # history is a convenience: never fail an install because of it
        return row

    def entries(self, limit=None):
        with self._lock:
            rows = list(self._entries)
        return rows[:limit] if limit else rows

    def recent_installs(self, limit=5):
        out, seen = [], set()
        for row in self.entries():
            if row['status'] in ('installed', 'updated') and row['id'] not in seen:
                seen.add(row['id'])
                out.append(row)
            if len(out) >= limit:
                break
        return out

    def failures(self, since=0.0):
        return [r for r in self.entries() if r['status'] in ('failed', 'rejected') and r['ts'] >= since]
