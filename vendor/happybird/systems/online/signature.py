"""Optional Ed25519 signature check for the manifest (the signed-manifest extension point).

WHY: a SHA-256 hash in the manifest only proves a downloaded file matches the manifest. If the manifest (or the
server / DNS / a stolen deploy token) is compromised, the attacker simply publishes matching hashes. A signature made
with a PRIVATE key that never leaves the publisher's machine is the only thing that proves the manifest is authentic.

HOW: the publisher signs the exact bytes of manifest.json (tools/build_content_manifest.py --sign) and publishes the
signature at `signatures/manifest.sig` (raw 64 bytes, hex or base64). The 32-byte public key (64 hex characters) is put
in data/online/content_config.json as "public_key". When a key is configured the signature is MANDATORY: a missing
or invalid signature rejects the manifest (fail closed).

DEPENDENCY: Python 3.8's standard library has no Ed25519, so verification uses the vetted `cryptography` package,
imported lazily and ONLY when a key is configured. Without a key the package is never imported and the game needs no
extra dependency (the default, unsigned mode, which gives integrity checks but NOT authenticity).
"""
import base64
import binascii


def decode_signature(blob):
    """Raw 64 bytes, or hex / base64 text of them. Returns bytes or None."""
    if not isinstance(blob, (bytes, bytearray)):
        return None
    blob = bytes(blob)
    if len(blob) == 64:
        return blob
    text = blob.strip()
    for decoder in (binascii.unhexlify, base64.b64decode):
        try:
            out = decoder(text)
        except (binascii.Error, ValueError):
            continue
        if len(out) == 64:
            return out
    return None


def verify_manifest_signature(manifest_bytes, signature_blob, public_key_hex):
    """(True, '') when valid, else (False, reason). Never raises."""
    signature = decode_signature(signature_blob)
    if signature is None:
        return False, 'signature file is missing or malformed'
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        return False, 'signature verification needs the "cryptography" package (not installed)'
    try:
        key = Ed25519PublicKey.from_public_bytes(binascii.unhexlify(public_key_hex))
        key.verify(signature, manifest_bytes)
        return True, ''
    except InvalidSignature:
        return False, 'signature does not match the manifest'
    except (ValueError, binascii.Error) as error:
        return False, 'bad public key: %s' % error
