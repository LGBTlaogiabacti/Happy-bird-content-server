"""ConnectionManager: an HTTPS-only client locked to the configured origin, plus the connection state.

Rules enforced here (see docs/V2.5.0_SECURITY_MODEL.md):
* https only; the host/port must equal the configured origin; no userinfo, no query strings.
* Redirects are NEVER followed automatically. A redirect is accepted only when it stays on the same https origin and
  inside the configured base path (at most 3 hops); anything else is rejected (`redirect_rejected`).
* Hard size limit (Content-Length is checked up front, and again while streaming), connect + read timeouts.
* `Accept-Encoding: identity`, HTML responses (captive portals) rejected.
* The request carries only a generic User-Agent: no cookies, no identifiers, no personal information.
* Retries (network errors, 5xx) with exponential back-off; each attempt starts a fresh download; cancellable at any time.

Standard library only (http.client + ssl): works on Python 3.8 / Windows 7 and adds nothing to the executable.
"""
import hashlib
import http.client
import os
import socket
import ssl
import threading
import time
from urllib.parse import urljoin, urlsplit

from systems.online import states
from systems.online.config import safe_relative_path
from systems.online.states import OnlineError

CHUNK = 16384
MAX_REDIRECTS = 3
REDIRECT_CODES = (301, 302, 303, 307, 308)
USER_AGENT = 'HappyBird-ContentClient/2.5'


class Response(object):
    __slots__ = ('data', 'size', 'sha256')

    def __init__(self, data, size, sha256):
        self.data, self.size, self.sha256 = data, size, sha256


class HttpsClient(object):
    """One GET at a time per call; safe to use from the worker thread."""

    def __init__(self, config, ssl_context=None):
        self.config = config
        self.ssl_context = ssl_context

    # -- URL policy ------------------------------------------------------------------------------------
    def resolve(self, rel):
        """Absolute URL for a relative content path (validated)."""
        if not safe_relative_path(rel):
            raise OnlineError('insecure_url', 'unsafe relative path %r' % (rel,))
        return self.config.base_url + rel

    def check_url(self, url):
        """(host, port, path) when `url` is allowed, else raises OnlineError."""
        parts = urlsplit(url)
        try:
            port = parts.port or 443
        except ValueError:
            raise OnlineError('insecure_url', 'bad port')
        if parts.scheme != 'https':
            raise OnlineError('insecure_url', 'scheme %r is not allowed' % parts.scheme)
        if parts.username or parts.password or parts.fragment or parts.query:
            raise OnlineError('insecure_url', 'userinfo/query/fragment not allowed')
        if (parts.hostname or '').lower() != self.config.origin[0] or port != self.config.origin[1]:
            raise OnlineError('redirect_rejected', 'origin %s:%s is not the configured origin' % (parts.hostname, port))
        base_path = urlsplit(self.config.base_url).path
        if not parts.path.startswith(base_path) or '..' in parts.path.split('/') or '%' in parts.path:
            raise OnlineError('redirect_rejected', 'path outside the content folder: %s' % parts.path)
        return parts.hostname, port, parts.path

    # -- one attempt --------------------------------------------------------------------------------------
    def _connect(self, host, port):
        context = self.ssl_context or ssl.create_default_context()
        return http.client.HTTPSConnection(host, port, timeout=self.config.connect_timeout, context=context)

    def _once(self, url, max_bytes, expected_size, sink, progress, cancel):
        for _hop in range(MAX_REDIRECTS + 1):
            host, port, path = self.check_url(url)
            conn = self._connect(host, port)
            try:
                try:
                    conn.request('GET', path, headers={'Host': host if port == 443 else '%s:%d' % (host, port),
                                                       'User-Agent': USER_AGENT, 'Accept': 'application/json, */*;q=0.1',
                                                       'Accept-Encoding': 'identity', 'Connection': 'close'})
                    if conn.sock is not None:
                        conn.sock.settimeout(self.config.read_timeout)
                    resp = conn.getresponse()
                except ssl.SSLError as error:
                    raise OnlineError('tls', str(error))
                except socket.gaierror as error:
                    raise OnlineError('offline', 'dns: %s' % error)
                except socket.timeout:
                    raise OnlineError('timeout', 'timed out contacting %s' % host)
                except ConnectionRefusedError as error:
                    raise OnlineError('offline', 'connection refused: %s' % error)
                except (ConnectionError, http.client.RemoteDisconnected) as error:
                    raise OnlineError('interrupted', str(error))
                except (OSError, http.client.HTTPException) as error:
                    raise OnlineError('offline', str(error))

                if resp.status in REDIRECT_CODES:
                    location = resp.getheader('Location') or ''
                    url = urljoin(url, location)
                    self.check_url(url)                       # rejects off-origin / http / outside the content folder
                    continue
                if resp.status == 404:
                    raise OnlineError('not_found', 'HTTP 404 for %s' % path)
                if resp.status != 200:
                    raise OnlineError('http_error', 'HTTP %d for %s' % (resp.status, path),
                                      retryable=resp.status >= 500 or resp.status == 429)
                ctype = (resp.getheader('Content-Type') or '').lower()
                if 'html' in ctype:
                    raise OnlineError('bad_response', 'HTML received (captive portal or error page)')
                encoding = (resp.getheader('Content-Encoding') or 'identity').lower()
                if encoding != 'identity':
                    raise OnlineError('bad_response', 'unexpected Content-Encoding %s' % encoding, retryable=False)
                declared = resp.getheader('Content-Length')
                length = None
                if declared is not None:
                    try:
                        length = int(declared)
                    except ValueError:
                        raise OnlineError('bad_response', 'bad Content-Length')
                    if length < 0 or length > max_bytes:
                        raise OnlineError('too_large', 'Content-Length %s exceeds %d' % (declared, max_bytes))
                    if expected_size is not None and length != expected_size:
                        raise OnlineError('size_mismatch', 'Content-Length %d != declared %d' % (length, expected_size))
                return self._read_body(resp, length, max_bytes, expected_size, sink, progress, cancel)
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
        raise OnlineError('redirect_rejected', 'too many redirects')

    def _read_body(self, resp, length, max_bytes, expected_size, sink, progress, cancel):
        digest = hashlib.sha256()
        chunks = [] if sink is None else None
        total = 0
        while True:
            if cancel is not None and cancel.is_set():
                raise OnlineError('cancelled')
            try:
                block = resp.read1(CHUNK)          # returns what has arrived (read() would wait for a full chunk and delay cancel)
            except socket.timeout:
                raise OnlineError('timeout', 'read timed out')
            except (http.client.IncompleteRead, ConnectionError) as error:
                raise OnlineError('interrupted', str(error))
            except (OSError, http.client.HTTPException) as error:
                raise OnlineError('interrupted', str(error))
            if not block:
                break
            total += len(block)
            if total > max_bytes or (expected_size is not None and total > expected_size):
                raise OnlineError('too_large', 'more than %d bytes received' % max_bytes)
            digest.update(block)
            if sink is not None:
                sink.write(block)
            else:
                chunks.append(block)
            if progress is not None:
                progress(total, length if length is not None else expected_size)
        if length is not None and total != length:                 # http.client does not flag a short body by itself
            raise OnlineError('interrupted', 'got %d of %d bytes' % (total, length))
        if expected_size is not None and total != expected_size:
            raise OnlineError('size_mismatch', 'got %d bytes, manifest says %d' % (total, expected_size))
        return Response(b''.join(chunks) if chunks is not None else None, total, digest.hexdigest())

    # -- with retries --------------------------------------------------------------------------------------
    def fetch(self, rel, max_bytes, expected_size=None, dest_path=None, progress=None, cancel=None, on_retry=None):
        """GET `rel` (relative to base_url). Returns Response (data is None when written to dest_path).
        Retries retryable failures; raises OnlineError."""
        url = self.resolve(rel)
        attempts = 1 + max(0, int(self.config.max_retries))
        last = None
        for attempt in range(attempts):
            if cancel is not None and cancel.is_set():
                raise OnlineError('cancelled')
            sink = open(dest_path, 'wb') if dest_path else None
            ok = False
            try:
                result = self._once(url, max_bytes, expected_size, sink, progress, cancel)
                ok = True
                return result
            except OnlineError as error:
                last = error
                if not error.retryable or attempt == attempts - 1:
                    raise
            finally:
                if sink is not None:
                    sink.close()
                    if not ok and os.path.exists(dest_path):
                        try:
                            os.remove(dest_path)               # never leave a partial file behind
                        except OSError:
                            pass
            if on_retry is not None:
                on_retry(attempt + 1, last)
            delay = min(8.0, self.config.retry_backoff * (2 ** attempt))
            if cancel is not None:
                if cancel.wait(delay):
                    raise OnlineError('cancelled')
            elif delay:
                time.sleep(delay)
        raise last


class ConnectionManager(object):
    """Holds the connection state (thread-safe) and the HTTPS client."""

    def __init__(self, config, ssl_context=None):
        self.config = config
        self.client = HttpsClient(config, ssl_context)
        self._lock = threading.Lock()
        self._state = states.NOT_CHECKED
        self._reason = ''
        self.last_error = None

    @property
    def state(self):
        with self._lock:
            return self._state

    @property
    def reason(self):
        with self._lock:
            return self._reason

    def set_state(self, state, reason=''):
        assert state in states.ALL_STATES
        with self._lock:
            self._state = state
            self._reason = reason

    def fail(self, error):
        """Record an OnlineError: network problems -> OFFLINE, everything else -> FAILED."""
        self.last_error = error
        if error.code in ('offline', 'timeout', 'not_configured', 'disabled', 'tls', 'http_error'):
            self.set_state(states.OFFLINE, error.code)
        elif error.code == 'cancelled':
            self.set_state(states.UPDATE_AVAILABLE, 'cancelled')
        else:
            self.set_state(states.FAILED, error.code)

    def is_busy(self):
        return self.state in states.BUSY_STATES
