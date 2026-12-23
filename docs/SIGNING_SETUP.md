# Signing setup (optional Ed25519)

Signing is **off** by default (`config/server.json`: `signing.enabled=false`). Without it the game still verifies SHA-256 of every file against the manifest, but not who wrote the manifest. See `SECURITY_MODEL.md`.

## Format (the game's, unchanged)

`signatures/manifest.sig` = raw 64-byte Ed25519 signature of the exact bytes of `manifest.json`, served next to it. The game reads the public key (64 hex characters) from `data/online/content_config.json` -> `public_key`. When a key is configured the signature is mandatory: missing, wrong or tampered signature => the update is rejected and installed content stays as it was (tested with the real game).

## Steps

1. On a trusted machine, outside the repository: `python scripts/release_tools.py generate-key --out ~/hb-keys` (needs `pip install -r scripts/requirements.txt`). It prints the public key and writes `private.key` (mode 600). The command refuses to write inside the repository.
2. In GitHub: Settings -> Secrets and variables -> Actions -> **New repository secret** `CONTENT_SIGNING_KEY` = the full PEM text of `private.key`. Keep an offline backup of the key; losing it means shipping a new game build with a new public key.
3. In the repository set `config/server.json`:
   ```json
   { "signing": { "enabled": true, "public_key": "<the 64 hex characters>" } }
   ```
4. Publish. The release shows `signature: signed` with a key fingerprint. The pipeline checks the signature with the game's own function before committing and again on the live site.
5. **Before** a game build that carries the public key reaches players, publish signed content; once players have the key, unsigned content is rejected by design.
6. Put the same public key into the game's `data/online/content_config.json` (`"public_key"`).

## Safeguards in the tooling

Publishing fails if signing is enabled but no key is present, or if the key does not match `signing.public_key`; a stale signature is deleted when signing is turned off; the private key is never written to `public/`, `releases/` or logs (tested); `npm run build` fails if a private key appears in the repository.

## Local signing (without GitHub)

`python scripts/release_tools.py publish --key-file ~/hb-keys/private.key`

## Rotation

The game supports a single key and has no rotation or revocation. Changing the key requires a new game release; until then keep the old key's channel unchanged. (Future game-side work.)
