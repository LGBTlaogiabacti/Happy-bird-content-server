"""OnlineContentService: the one object the game talks to.

    service = OnlineContentService(content_dir, data_dir, game_version)
    service.registry            -> pass to ShopManager (installed content is loaded BEFORE the shop starts)
    service.bind(owns, on_changed)
    every frame:  service.update(dt, safe=game_is_not_in_a_run)      # main thread
    UI:           service.snapshot()  /  request_check()  request_download()  cancel()  retry_failed()
    on quit:      service.shutdown()

Threading
    * ONE daemon worker thread runs network + file work. It never touches pygame, the item database or the shop.
    * It publishes progress/status through lock-protected objects and sets a flag when installed content changed.
    * `update()` (main thread) applies that flag with registry.reload() - only when `safe` (no run in progress) -
      and then calls `on_changed(ChangeSet)` so the shop and caches refresh. Nothing is applied mid-run.
    * Without a configured endpoint no thread is ever started and no connection is ever opened.
"""
import os
import queue
import threading
import time

from systems.online import states
from systems.online.config import OnlineConfig
from systems.online.connection_manager import ConnectionManager
from systems.online.content_installer import ContentInstaller, InstalledStore
from systems.online.content_registry import ContentRegistry
from systems.online.content_validator import ContentRules
from systems.online.download_manager import DownloadManager, ProgressTracker
from systems.online.manifest_manager import parse_manifest, plan_updates
from systems.online.paths import ContentPaths, atomic_write_bytes, atomic_write_json
from systems.online.signature import verify_manifest_signature
from systems.online.states import OnlineError
from systems.online.update_history import UpdateHistory

LOG_LIMIT = 200
LOG_FILE_MAX = 120000
NETWORK_CODES = ('offline', 'timeout', 'tls', 'http_error', 'not_configured', 'disabled')


class OnlineContentService(object):
    def __init__(self, content_dir, data_dir, game_version, ssl_context=None, clock=time.time, config=None):
        self.game_version = game_version
        self.clock = clock
        self.paths = ContentPaths(content_dir)
        self.storage_ok = self.paths.ensure()
        if self.storage_ok:
            self.paths.clean_temporary()
        self.config = config or OnlineConfig.load(os.path.join(str(data_dir), 'online', 'content_config.json'),
                                                  self.paths.settings)
        self.rules = self._build_rules(data_dir)
        self.history = UpdateHistory(self.paths.history, clock)
        self.store = InstalledStore(self.paths.installed_manifest, clock)
        self.installer = ContentInstaller(self.paths, self.store, self.history, self.rules, game_version, clock)
        self.registry = ContentRegistry(self.paths, self.store, self.installer, self.rules, self.log)
        self.connection = ConnectionManager(self.config, ssl_context)
        self.progress = ProgressTracker()
        self.downloader = DownloadManager(self.connection, self.paths, self.config, self.progress)

        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._stop = threading.Event()
        self._commands = queue.Queue()
        self._thread = None
        self._busy = False
        self._reload_flag = False
        self._plan = None
        self._manifest = None
        self._failed = []
        self._message = ''
        self._signature_mode = 'unsigned'
        self._owns = None
        self._on_changed = None
        self._startup_timer = None
        self._storage_cache = (0.0, 0)
        self._log = []
        self.reloads = 0
        if not self.config.enabled:
            self.connection.set_state(states.OFFLINE, 'disabled')
            self._message = states.ERRORS['disabled'][0]
        elif not self.config.configured:
            self.connection.set_state(states.OFFLINE, 'not_configured')
            self._message = states.ERRORS['not_configured'][0]
        elif not self.storage_ok:
            self.connection.set_state(states.OFFLINE, 'storage')
            self._message = states.ERRORS['storage'][0]

    # -- set-up ---------------------------------------------------------------------------------------------
    @staticmethod
    def _build_rules(data_dir):
        try:
            from systems.shop.config import ShopConfig
            return ContentRules.from_shop_config(ShopConfig(data_dir))
        except Exception:
            return ContentRules()

    def bind(self, owns, on_changed):
        self._owns = owns
        self._on_changed = on_changed

    def log(self, message):
        line = '[online] %s' % message
        with self._lock:
            self._log.append(line)
            del self._log[:-LOG_LIMIT]
        try:
            print(line)
        except Exception:
            pass
        if self.storage_ok:
            try:
                path = os.path.join(self.paths.history_dir, 'online.log')
                if os.path.exists(path) and os.path.getsize(path) > LOG_FILE_MAX:
                    os.replace(path, path + '.old')
                with open(path, 'a', encoding='utf-8') as handle:
                    handle.write('%s %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), line))
            except OSError:
                pass

    def recent_log(self):
        with self._lock:
            return list(self._log)

    # -- settings --------------------------------------------------------------------------------------------
    def set_auto_update(self, value):
        self.config.auto_update = bool(value)
        self._save_settings()

    def set_check_on_startup(self, value):
        self.config.check_on_startup = bool(value)
        self._save_settings()

    def _save_settings(self):
        if self.storage_ok:
            try:
                atomic_write_json(self.paths.settings, {'auto_update': self.config.auto_update,
                                                        'check_on_startup': self.config.check_on_startup})
            except OSError:
                self.log('could not save online settings')

    # -- main-thread API ---------------------------------------------------------------------------------------
    def start(self):
        """Schedule the startup check (after `startup_delay`, from update()). Never blocks."""
        if self.config.configured and self.config.check_on_startup and self.storage_ok:
            self._startup_timer = self.config.startup_delay

    def update(self, dt, safe=True):
        """Call every frame from the main thread. Applies finished installs when `safe`; fires the startup check."""
        if self._startup_timer is not None:
            self._startup_timer -= dt
            if self._startup_timer <= 0:
                self._startup_timer = None
                self.request_check()
        return self.poll(safe)

    def poll(self, safe=True):
        """Apply installed changes to the item database (main thread, not during a run). Returns the ChangeSet or None."""
        if not self._reload_flag or not safe:
            return None
        self._reload_flag = False
        changes = self.registry.reload(self._owns)
        self.reloads += 1
        if changes.changed and self._on_changed is not None:
            try:
                self._on_changed(changes)
            except Exception as error:
                self.log('refresh after install failed: %s' % error)
        return changes

    def request_check(self, download=None):
        """Ask the worker to check the manifest. `download`: None = follow the Auto Update setting."""
        blocked = self._blocked_reason()
        if blocked:
            self.connection.fail(OnlineError(blocked))
            with self._lock:
                self._message = states.ERRORS[blocked][0]
            return False
        return self._submit(('check', self.config.auto_update if download is None else bool(download)))

    def request_download(self):
        """Download what the last check found (or check first when nothing is known)."""
        blocked = self._blocked_reason()
        if blocked:
            return self.request_check()
        if self._plan is None or not self._plan.actionable:
            return self.request_check(download=True)
        return self._submit(('download',))

    def retry_failed(self):
        if not self._failed:
            return self.request_check(download=True)
        return self._submit(('retry',))

    def cancel(self):
        self._cancel.set()

    def _blocked_reason(self):
        if not self.config.enabled:
            return 'disabled'
        if not self.config.configured:
            return 'not_configured'
        if not self.storage_ok:
            return 'storage'
        return None

    def _submit(self, command):
        with self._lock:
            if self._busy:
                return False
            self._busy = True
            self._cancel.clear()
        self.connection.set_state(states.CONNECTING if command[0] == 'check' else states.DOWNLOADING)
        self._ensure_worker()
        self._commands.put(command)
        return True

    def report_failure(self, item_id, reason):
        """A downloaded definition failed at runtime (main thread). Restore the last good version or quarantine it."""
        self.log('runtime failure in %s: %s' % (item_id, reason))
        outcome = self.installer.recover(item_id, 'runtime failure: %s' % reason)
        self._reload_flag = True
        return outcome

    def shutdown(self, timeout=2.0):
        """Stop the worker without freezing the game: cancel, signal, join briefly (the thread is a daemon anyway)."""
        self._stop.set()
        self._cancel.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            self._commands.put(('stop',))
            thread.join(timeout)
        if self.storage_ok:
            self.paths.clean_temporary()

    # -- status for the UI ---------------------------------------------------------------------------------------
    def snapshot(self):
        state = self.connection.state
        with self._lock:
            message = self._message
            failed = len(self._failed)
            plan = self._plan
        meta = dict(self.store.meta)
        now = self.clock()
        if now - self._storage_cache[0] > 3.0 and self.storage_ok:
            self._storage_cache = (now, self.paths.storage_bytes())
        return {
            'state': state, 'reason': self.connection.reason, 'message': message,
            'configured': self.config.configured, 'enabled': self.config.enabled, 'storage_ok': self.storage_ok,
            'installed_version': meta.get('content_version') or '-', 'latest_version': meta.get('latest_available') or '-',
            'last_check': meta.get('last_check') or 0.0, 'last_success': meta.get('last_success') or 0.0,
            'installed_count': self.store.count('active') + self.store.count('withdrawn'),
            'quarantined_count': self.store.count('quarantined'),
            'storage_bytes': self._storage_cache[1],
            'auto_update': self.config.auto_update, 'check_on_startup': self.config.check_on_startup,
            'busy': state in states.BUSY_STATES, 'can_cancel': state in (states.DOWNLOADING, states.CONNECTING),
            'can_download': state == states.UPDATE_AVAILABLE and plan is not None and bool(plan.actionable),
            'pending': len(plan.actionable) if plan is not None else 0, 'failed_count': failed,
            'progress': self.progress.snapshot(), 'signature': self._signature_mode,
            'recent': self.history.recent_installs(5), 'history': self.history.entries(12),
        }

    # -- worker -----------------------------------------------------------------------------------------------------
    def _ensure_worker(self):
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._worker, name='happybird-content', daemon=True)
            self._thread.start()

    def _worker(self):
        while not self._stop.is_set():
            try:
                command = self._commands.get(timeout=0.25)
            except queue.Empty:
                continue
            if command[0] == 'stop':
                break
            try:
                if command[0] == 'check':
                    self._run_check(download=command[1])
                elif command[0] == 'download':
                    self._run_download(self._plan.actionable if self._plan else [])
                elif command[0] == 'retry':
                    self._run_download(list(self._failed))
            except OnlineError as error:
                self._fail(error)
            except Exception as error:                              # the worker must survive anything
                self.log('unexpected error: %r' % (error,))
                self._fail(OnlineError('internal', repr(error)))
            finally:
                self.progress.operation('')
                with self._lock:
                    self._busy = False

    def _fail(self, error):
        self.log('%s (%s)' % (error.message, error.detail or error.code))
        self.connection.fail(error)
        with self._lock:
            self._message = error.message

    def _run_check(self, download):
        manifest, plan = self._fetch_plan()
        now = self.clock()
        changed = False
        with self.store.lock:
            self.store.set_meta(last_check=now, latest_available=manifest.content_version)
            for item_id in plan.withdrawn:
                changed |= self.installer.set_status(item_id, 'withdrawn', 'removed or disabled by the content server')
            for item_id in plan.reactivate:
                changed |= self.installer.set_status(item_id, 'active', '')
            try:
                self.store.save()
            except OSError as error:
                self.log('could not save installed manifest: %s' % error)
        if changed:
            self._reload_flag = True
        for warning in plan.warnings:
            self.log(warning)
        with self._lock:
            self._manifest, self._plan = manifest, plan
            self._failed = []
        if plan.actionable:
            self.connection.set_state(states.UPDATE_AVAILABLE)
            with self._lock:
                self._message = states.MSG_AVAILABLE
            if download:
                self._run_download(plan.actionable)
        else:
            self.store.set_meta(content_version=manifest.content_version)      # nothing left to install: in sync
            try:
                self.store.save()
            except OSError as error:
                self.log('could not save installed manifest: %s' % error)
            self.connection.set_state(states.UP_TO_DATE)
            with self._lock:
                self._message = states.MSG_UP_TO_DATE

    def _fetch_plan(self):
        cfg = self.config
        self.connection.set_state(states.CONNECTING)
        response = self.connection.client.fetch(cfg.manifest_path, cfg.max_manifest_bytes, cancel=self._cancel)
        self.connection.set_state(states.CONNECTED)
        raw = response.data
        if cfg.signature_required:
            if not cfg.public_key:
                raise OnlineError('signature_invalid', 'a signature is required but no public key is configured')
            try:
                sig = self.connection.client.fetch(cfg.signature_path, 4096, cancel=self._cancel).data
            except OnlineError as error:
                if error.code == 'cancelled' or error.code in NETWORK_CODES:
                    raise
                raise OnlineError('signature_invalid', 'signature could not be fetched: %s' % error.detail)
            ok, reason = verify_manifest_signature(raw, sig, cfg.public_key)
            if not ok:
                self.log('SECURITY: manifest signature rejected: %s' % reason)
                raise OnlineError('signature_invalid', reason)
            self._signature_mode = 'verified'
        else:
            self._signature_mode = 'unsigned'
        manifest = parse_manifest(raw, self.game_version, cfg.max_manifest_bytes, cfg.max_items, cfg.max_item_bytes)
        plan = plan_updates(manifest, self.store.items())
        if plan.total_bytes > cfg.max_total_download_bytes:
            raise OnlineError('too_large', 'update of %d bytes exceeds the limit' % plan.total_bytes)
        atomic_write_bytes(self.paths.manifest, raw)                # cache only a manifest that passed every check
        return manifest, plan

    def _run_download(self, entries):
        entries = list(entries)
        if not entries:
            return
        self.progress.begin(len(entries), sum(e.size for e in entries))
        installed, failed, cancelled, network_down = [], [], False, None
        for entry in entries:
            if self._cancel.is_set() or self._stop.is_set():
                cancelled = True
                break
            temp = None
            try:
                self.connection.set_state(states.DOWNLOADING)
                temp = self.downloader.download_entry(entry, self._cancel)
                self.connection.set_state(states.VALIDATING)
                self.progress.operation('VALIDATING')
                self.connection.set_state(states.INSTALLING)
                self.progress.operation('INSTALLING')
                self.installer.install(entry, temp)
                temp = None
                self.progress.finish_item(entry.size)
                installed.append(entry.id)
            except OnlineError as error:
                if error.code == 'cancelled':
                    cancelled = True
                    break
                status = 'failed' if error.code in NETWORK_CODES + ('interrupted', 'http_error', 'not_found', 'storage') else 'rejected'
                if status == 'rejected':
                    self.log('SECURITY: rejected %s: %s' % (entry.id, error))
                else:
                    self.log('download of %s failed: %s' % (entry.id, error))
                self.history.record(entry.id, entry.version, status, error.message, error.detail or error.code)
                self.progress.finish_item(0)
                failed.append(entry)
                with self._lock:
                    self._message = error.message
                if error.code in NETWORK_CODES:
                    network_down = error
                    failed.extend(e for e in entries[entries.index(entry) + 1:])
                    break
            finally:
                if temp and os.path.exists(temp):
                    try:
                        os.remove(temp)
                    except OSError:
                        pass
        with self._lock:
            self._failed = failed
        done_all = not failed and not cancelled
        if installed:
            with self.store.lock:
                meta = {'last_success': self.clock()}
                if done_all and self._manifest is not None:
                    meta['content_version'] = self._manifest.content_version
                self.store.set_meta(**meta)
                try:
                    self.store.save()
                except OSError as error:
                    self.log('could not save installed manifest: %s' % error)
            self._reload_flag = True
            if self._plan is not None:
                self._plan.new = [e for e in self._plan.new if e.id not in installed]
                self._plan.updated = [e for e in self._plan.updated if e.id not in installed]
        if cancelled:
            self.connection.set_state(states.UPDATE_AVAILABLE, 'cancelled')
            with self._lock:
                self._message = states.ERRORS['cancelled'][0]
        elif network_down is not None:
            self.connection.fail(network_down)
        elif failed:
            self.connection.set_state(states.FAILED, 'download_failed')
        else:
            self.connection.set_state(states.UP_TO_DATE)
            with self._lock:
                self._message = states.MSG_INSTALLED
