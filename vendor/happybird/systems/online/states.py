"""Connection states, error codes and the messages a player may see.

Technical details (exception text, URLs, paths) go to OnlineError.detail and the log, never to the player.
"""

NOT_CHECKED = 'NOT_CHECKED'
CONNECTING = 'CONNECTING'
CONNECTED = 'CONNECTED'
OFFLINE = 'OFFLINE'
UPDATE_AVAILABLE = 'UPDATE_AVAILABLE'
DOWNLOADING = 'DOWNLOADING'
VALIDATING = 'VALIDATING'
INSTALLING = 'INSTALLING'
UP_TO_DATE = 'UP_TO_DATE'
FAILED = 'FAILED'

ALL_STATES = (NOT_CHECKED, CONNECTING, CONNECTED, OFFLINE, UPDATE_AVAILABLE, DOWNLOADING, VALIDATING,
              INSTALLING, UP_TO_DATE, FAILED)
BUSY_STATES = (CONNECTING, DOWNLOADING, VALIDATING, INSTALLING)

# error code -> (player message, retryable by default)
ERRORS = {
    'not_configured': ('The content server is not configured.', False),
    'disabled': ('Online content is turned off.', False),
    'storage': ('Downloaded content cannot be saved on this computer.', False),
    'offline': ('Unable to connect to the content server.', True),
    'timeout': ('Unable to connect to the content server.', True),
    'interrupted': ('Download failed.', True),
    'http_error': ('Unable to connect to the content server.', True),
    'not_found': ('Download failed.', False),
    'bad_response': ('Invalid content file.', True),
    'tls': ('Unable to connect to the content server.', False),
    'insecure_url': ('Unable to connect to the content server.', False),
    'redirect_rejected': ('Unable to connect to the content server.', False),
    'too_large': ('Invalid content file.', False),
    'size_mismatch': ('File integrity verification failed.', False),
    'hash_mismatch': ('File integrity verification failed.', False),
    'invalid_manifest': ('Invalid content file.', False),
    'invalid_content': ('Invalid content file.', False),
    'incompatible': ('Content is incompatible with this game version.', False),
    'signature_invalid': ('File integrity verification failed.', False),
    'cancelled': ('Download cancelled.', False),
    'internal': ('Download failed.', False),
}

MSG_UP_TO_DATE = 'No new content available.'
MSG_INSTALLED = 'Update installed successfully.'
MSG_AVAILABLE = 'New content is available.'


class OnlineError(Exception):
    """A failure with a stable `code`. `message` is safe to show; `detail` is for the log only."""

    def __init__(self, code, detail='', retryable=None):
        text, default_retry = ERRORS.get(code, ERRORS['internal'])
        Exception.__init__(self, '%s: %s' % (code, detail) if detail else code)
        self.code = code
        self.message = text
        self.detail = detail
        self.retryable = default_retry if retryable is None else bool(retryable)
