"""Ed25519 signing of the exact manifest bytes, in the format the game verifies (raw 64-byte signature file).

SHA-256 (in the manifest) proves a file matches the manifest. Ed25519 proves the manifest came from the private-key holder.
The private key only ever comes from the CONTENT_SIGNING_KEY environment variable (a CI secret) or a local file given with
--key-file; it is never written into the repository or the published folder.
"""
import binascii
import hashlib
import os

from . import game


class SigningError(Exception):
    pass


def _crypto():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        return serialization, Ed25519PrivateKey
    except ImportError:
        raise SigningError('signing needs the "cryptography" package (pip install -r scripts/requirements.txt)')


def load_private_key(pem_text=None, key_file=None):
    serialization, ed = _crypto()
    if key_file:
        with open(key_file, 'rb') as handle:
            pem = handle.read()
    else:
        pem_text = pem_text if pem_text is not None else os.environ.get('CONTENT_SIGNING_KEY', '')
        if not pem_text.strip():
            return None
        pem = pem_text.replace('\\n', '\n').encode('utf-8')
    try:
        key = serialization.load_pem_private_key(pem, password=None)
    except (ValueError, TypeError) as error:
        raise SigningError('the signing key is not a valid unencrypted PEM private key: %s' % error)
    if not isinstance(key, ed):
        raise SigningError('the signing key is not an Ed25519 key')
    return key


def public_key_hex(private_key):
    serialization, _ = _crypto()
    return private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def fingerprint(public_hex):
    return hashlib.sha256(binascii.unhexlify(public_hex)).hexdigest()[:16] if public_hex else ''


def sign(manifest_bytes, private_key):
    return private_key.sign(manifest_bytes)


def verify(manifest_bytes, signature, public_hex):
    ok, reason = game.verify_signature(manifest_bytes, signature, public_hex)
    return ok, reason


def generate(folder):
    """Writes folder/private.key (PEM) and returns the public key hex. Choose a folder OUTSIDE the repository."""
    serialization, ed = _crypto()
    key = ed.generate()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, 'private.key')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as handle:
        handle.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    return path, public_key_hex(key)
