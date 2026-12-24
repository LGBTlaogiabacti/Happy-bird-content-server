# Security model

## Admin API (Netlify Functions)

* Server-side password check: scrypt (`N=16384, r=8, p=1`, per-user random salt, constant-time compare). Only the hash is stored (`ADMIN_PASSWORD_HASH`).
* Session: HMAC-SHA256-signed token (`SESSION_SECRET` >= 32 chars), expiry 8 h by default, cookie `__Host-hbcs` with `HttpOnly; Secure; SameSite=Strict; Path=/` (no `Domain`). The browser JavaScript never sees the session token.
* CSRF: every non-GET request needs the `Origin` header equal to `SITE_ORIGIN` and an `X-CSRF-Token` derived from the session by HMAC; a token from another session is refused.
* Authorization on **every** privileged endpoint (`requireAdmin`): data, runs, previews, dispatch and the read-only live verification endpoint (`/api/admin/verify`). The client UI hides nothing that the server does not enforce.
* Input validation: allowlisted workflow actions, strict regexes for `release_id`, `content_version`, `run_id`, preview ids; request bodies capped at 4 KiB; `confirm:true` required to publish/rollback.
* Rate limiting: 5 login failures / 15 min per address and 40 globally; 120 admin requests / min. **Limitation:** counters live in function memory, so they are per instance and reset on cold start; they slow brute force but are not a hard guarantee. The scrypt cost and a long random password are the real defence. For stronger limits put Netlify's rate limiting / an edge rule in front of `/api/auth/login`.
* GitHub token: only in Netlify environment variables, only used server-side, never returned (tested). Use a fine-grained token limited to the repository: Actions (read/write), Contents (read), Metadata (read). It cannot push code.
* `/api/health` is public and returns booleans only.

## Content

* Allowlist: only `.json` item files at fixed paths, `.sig`, `manifest.json`, `metadata/*.json`. Rejected: Python/EXE/DLL/BAT/PowerShell/script files, executable magic bytes, symlinks, nested folders, path traversal (`..`, `\`, `%`, `:`), oversize, invalid UTF-8/JSON, duplicate keys, unknown fields, unsupported render operations. All checks are the game's own plus the layout rules in `CONTENT_SCHEMA.md`.
* Nothing in this project uses `eval`/`exec` on content. Item JSON is data interpreted by the game's recolour code.
* The dashboard and public site render data only through `textContent`; CSP `default-src 'self'` with no inline script/style; `X-Frame-Options: DENY`.

## SHA-256 vs Ed25519

* **SHA-256** (in the manifest) detects that a file differs from what the manifest says. It protects against corruption and against replacing a single item file, but whoever can replace the manifest can replace the hashes too.
* **Ed25519** (`signatures/manifest.sig`) proves the manifest was produced by the holder of the private key. With a public key configured in the game, a compromised hosting account cannot publish content the game accepts. **Signing is enabled in the production `config/server.json`** (public key fingerprint `13a9e240ce3bd303`); the private key exists only as the GitHub Actions secret `CONTENT_SIGNING_KEY` and an offline backup outside the repository. `publish.yml` refuses to publish if the key is missing or does not match `signing.public_key`.
* Not covered by the game's design: replay of an older *validly signed* manifest (the game compares item versions, so an old manifest cannot downgrade items but can hide new ones), key rotation/revocation.

## Secrets

`.gitignore` excludes keys, `.env*`, `reports/`. `npm run build` scans the repository and `public/` for private keys, GitHub tokens and password hashes and fails if found. Netlify Secrets Scanning is left enabled; do not add it to the omit lists. The private signing key lives only in the GitHub secret `CONTENT_SIGNING_KEY` (or a local file outside the repository); `generate-key` refuses to write inside the repository.

## Residual risks

Anyone with push access to `main` can still disrupt the site or the unsigned repository state, but with signing enabled and the public key shipped in the game they cannot make the game accept content they publish without the private key; protecting `main` is still recommended. The admin password is a single shared secret; GitHub Actions and Netlify are trusted third parties; rate limiting is best-effort (above).
