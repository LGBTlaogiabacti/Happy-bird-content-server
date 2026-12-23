"""DownloadManager: fetch one manifest entry into temporary storage and verify it. Never installs anything.

* streams to `temporary/<id>.<n>.part` (never loads a whole file in memory, never writes into the install folders)
* enforces the declared size (exact) and the global per-file limit while streaming
* computes SHA-256 while streaming and compares it with the manifest; mismatch -> file deleted, OnlineError
* retries per ConnectionManager; supports cancellation through a threading.Event
* reports progress through a thread-safe ProgressTracker that the UI reads
"""
import os
import threading
import time

from systems.online.states import OnlineError


class ProgressTracker(object):
    """Lock-protected progress that the worker writes and the UI reads (as a copy)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.reset()

    def reset(self):
        with self._lock:
            self._d = {'item': '', 'op': '', 'item_bytes': 0, 'item_total': 0, 'done_items': 0, 'total_items': 0,
                       'bytes_done': 0, 'bytes_total': 0}

    def begin(self, total_items, total_bytes):
        with self._lock:
            self._d.update(total_items=total_items, bytes_total=total_bytes, done_items=0, bytes_done=0, item='', op='')

    def item(self, item_id, op, total=0):
        with self._lock:
            self._d.update(item=item_id, op=op, item_bytes=0, item_total=total)

    def operation(self, op):
        with self._lock:
            self._d['op'] = op

    def bytes(self, done, total=None):
        with self._lock:
            self._d['item_bytes'] = done
            if total:
                self._d['item_total'] = total

    def finish_item(self, size):
        with self._lock:
            self._d['done_items'] += 1
            self._d['bytes_done'] += size

    def snapshot(self):
        with self._lock:
            d = dict(self._d)
        d['overall_bytes'] = d['bytes_done'] + d['item_bytes']
        total = d['bytes_total'] or 0
        d['overall_fraction'] = min(1.0, d['overall_bytes'] / float(total)) if total else 0.0
        d['item_fraction'] = min(1.0, d['item_bytes'] / float(d['item_total'])) if d['item_total'] else 0.0
        return d


class DownloadManager(object):
    def __init__(self, connection, paths, config, progress=None):
        self.connection = connection
        self.paths = paths
        self.config = config
        self.progress = progress or ProgressTracker()
        self._counter = 0

    def download_entry(self, entry, cancel=None):
        """Returns the path of a verified temporary file. Raises OnlineError (the temp file is removed)."""
        self._counter += 1
        part = os.path.join(self.paths.temporary, '%s.%d.%d.part' % (entry.id, os.getpid(), self._counter))
        self.progress.item(entry.id, 'DOWNLOADING', entry.size)
        try:
            response = self.connection.client.fetch(
                entry.file, max_bytes=min(entry.size, self.config.max_item_bytes), expected_size=entry.size,
                dest_path=part, progress=self.progress.bytes, cancel=cancel)
            self.progress.operation('VERIFYING')
            if response.size != entry.size:
                raise OnlineError('size_mismatch', '%s: %d != %d' % (entry.id, response.size, entry.size))
            if response.sha256 != entry.sha256:
                raise OnlineError('hash_mismatch', '%s: sha256 %s != manifest %s' % (entry.id, response.sha256, entry.sha256),
                                  retryable=False)
            return part
        except BaseException:
            try:
                if os.path.exists(part):
                    os.remove(part)
            except OSError:
                pass
            raise
