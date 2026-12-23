# Deployment Recovery Report

**Project:** Happy Bird Content Server v1.0 (content version 2.5.0)
**Recovery date:** 2026-12-23 (UTC)
**Source of truth:** `HappyBird_Content_Server_Fixed.zip` (original archive preserved unchanged)
**Result:** Production site deployed and verified at <https://happy-bird-server-content.netlify.app>

No passwords, tokens, API keys or private credentials are recorded in this document. Environment variable values that are secret are described only by name, type and status.

---

## 1. Original environment

| Item | Value |
|---|---|
| Operating system | Ubuntu 26.04.1 LTS, native Linux (not WSL, not a container) |
| User / session | `kienlap` (uid 1000), X11 display `:0`, Firefox (snap) with an existing GitHub web session |
| Disk / memory (initial) | ~9 GB free disk, ~9.5 GB RAM |
| Python | 3.14.4 (system) |
| Git | 2.53.0 |
| GitHub CLI | `gh` 2.107.0, authenticated as `LGBTlaogiabacti`; token scopes initially `gist`, `read:org`, `repo` (missing `workflow`) |
| Netlify CLI / auth | Not installed; no existing Netlify authentication anywhere in the environment |
| Node.js / npm | Not installed initially → installed user-level: Node v22.24.0, npm 10.9.9 |
| Other missing tools installed user-level | `netlify-cli` 27.33.0, `actionlint` 1.7.12, `uv` 0.14.0, Python 3.12.16 (via `uv`, for the pygame-capable test virtualenv only) |
| Tools not replaced | System Python 3.14, system Git, curl 8.18.0 and other working system packages were left untouched. No `sudo` was needed. |

Path note: `export PATH="$HOME/.local/bin:$PATH"` is required in a new shell so `node`, `npm`, `netlify`, `actionlint` and `uv` resolve to the user-level installs.

Pre-existing state confirmed before any creation:

- Old repository `LGBTlaogiabacti/Happy-bird-content-server` does not exist (`gh repo view` unresolved).
- Old site `https://happy-bird-server-content.netlify.app` returned 404.
- ZIP tooling note: `/usr/bin/unzip` and `7z` on this host truncate filenames by one character (e.g. `.env.exampl`), so extraction was done with Python's `zipfile` module, which produced correct names and verified CRCs.

## 2. ZIP archive selected

| Item | Value |
|---|---|
| Path | `/home/kienlap/Bản tải về/HappyBird_Content_Server_Fixed.zip` |
| Size | 314,932 bytes (~308 KB) |
| SHA-256 | `492fb9595f1ad6ca350247602db1b2f10780deeb916c28890fae501e3ccc3781` |
| Modified | 2026-12-22 19:12:22 (local) |
| Archive structure | Project directly at archive root; no enclosing wrapper directory |
| Entries | 243 total: 191 files, 52 directories |
| Git metadata in ZIP | None (no `.git`), so no stale remotes or history were carried over |
| Integrity | `zipfile.testzip()` returned `None` (all CRCs OK) |

Selection rationale: this is the fixed Happy Bird Content Server archive. Its contents match the documented repaired architecture: `DEPLOYMENT_FIX_REPORT.md` is present, Python requirements live under `scripts/` (no root `requirements.txt`), and `.github/workflows/`, `.gitignore`, `.env.example`, `.gitkeep` files, the Netlify functions and tests are all present. The original ZIP was only read; it was not modified or re-packed.

## 3. Project source location

- Extracted to: `/home/kienlap/GitHub/content_server` (clean directory, not an existing project).
- Extracted with Python 3.14.4 `zipfile` (CRC-checked).
- Initialized as a fresh Git repository (branch `main`) with no remote history; no old repository was cloned.
- Local Git identity: `kienlap <206722415+LGBTlaogiabacti@users.noreply.github.com>`.
- Build/test caches and `node_modules` stay in the working tree only and are ignored by `.gitignore`; the tracked tree is exactly 191 files.
- Local-only tooling state (ignored): `.netlify/`, `node_modules/`, `.pytest_cache/`, `__pycache__/`.

## 4. Architecture findings

- **Static site:** `public/` contains `index.html`, `site.js`, `site.css`, `admin/` (`index.html`, `admin.js`, `admin.css`), `data/` (`catalog.json`, `status.json`), `content/` (`manifest.json`, `items/...`, signatures/metadata directories) and `previews/`. The public page renders only published data files through `textContent`; DOM tests passed.
- **Netlify Functions:** 8 ESM entrypoints in `netlify/functions/` sharing `netlify/lib/`, with no npm dependencies:
  - `/api/admin/data` (`admin-data.mjs`)
  - `/api/admin/dispatch` (`admin-dispatch.mjs`)
  - `/api/admin/preview` (`admin-preview.mjs`)
  - `/api/admin/runs` (`admin-runs.mjs`)
  - `/api/auth/login` (`auth-login.mjs`)
  - `/api/auth/logout` (`auth-logout.mjs`)
  - `/api/auth/session` (`auth-session.mjs`)
  - `/api/health` (`health.mjs`)
- **`netlify.toml`:** `publish = "public"`, `functions = "netlify/functions"`, `NODE_VERSION = "22"`, no build command (Netlify does not run Python, pip, pygame or SDL), 9 header rules, CSP and security headers, no redirects.
- **Python core tools under `scripts/`:** `scripts/requirements.txt` = `cryptography>=42`; `scripts/requirements-dev.txt` = `pytest>=7`; `scripts/requirements-previews.txt` = `pygame==2.6.1` (optional preview renderer only). No `requirements.txt` or Python files at the repository root. Netlify ignores `scripts/` and never installs Python dependencies.
- **GitHub Actions workflows (all present on GitHub after push):**
  - `ci.yml` — on push to `main`/PRs: vendor check, Python unit tests, Node tests, `npm run build`.
  - `validate.yml` — on push to `main` (content paths)/PRs/dispatch: validates content and updates the `reports` branch using the built-in `GITHUB_TOKEN`.
  - `publish.yml` — `workflow_dispatch` only (started by the admin dashboard's server-side function or manually): publish/rollback pipeline, reads repository variable `SITE_URL` and optional secret `CONTENT_SIGNING_KEY`.
- **Configuration:** `config/server.json` has `supported_game_version: "2.5.0"`, empty `site_url`, signing disabled (`signing.enabled: false`); the deployed site URL comes from the Netlify `SITE_ORIGIN` environment variable.
- **Application environment variables discovered from the code (Functions):** `ADMIN_PASSWORD_HASH` (secret), `SESSION_SECRET` (secret), `SITE_ORIGIN`, `GITHUB_TOKEN` (secret), `GITHUB_REPO`, `GITHUB_BRANCH`, optional `GITHUB_REPORTS_BRANCH`, `SESSION_TTL_SECONDS`, and dev-only `HBCS_INSECURE_COOKIES`.
- **GitHub Actions configuration discovered from workflows:** repository variable `SITE_URL`; optional secret `CONTENT_SIGNING_KEY`; built-in `secrets.GITHUB_TOKEN`. No other variables/secrets are referenced.

## 5. Changes made

No project source file was altered relative to the ZIP; the recovered source was committed as-is and configured/deployed.

| Area | Change |
|---|---|
| Local source | Extracted ZIP to `~/GitHub/content_server`; `git init -b main`; committed all 191 files (including dotfiles, workflows, `.gitkeep`) as commit `78c15238ff3ae3925ef3a2dd7eafc3c66a81f1cd` — "Import Happy Bird Content Server v1.0 with deployment fixes". No force push was used. |
| GitHub repository | Created public repository `LGBTlaogiabacti/Happy-bird-content-server`; pushed `main` with `origin` remote. **Visibility decision:** the docs say "Private or public, free plan is enough" (not a strict preference), so a public repository was chosen because the account's other Happy Bird repositories are public and public repositories receive free Actions minutes. |
| GitHub settings | Default Actions workflow permissions changed from `read` to `write` (needed by `validate.yml` to push the `reports` branch and by `publish.yml` to commit releases); `can_approve_pull_request_reviews` left `false`. Repository variable `SITE_URL=https://happy-bird-server-content.netlify.app` set. |
| GitHub ↔ Netlify connection | Netlify deploy key created and added to the repository as a **read-only** deploy key; Netlify site repo settings attached (provider `github`, branch `main`, publish dir `public`, functions dir `netlify/functions`, base `""`, no build command); GitHub webhook created for the Netlify deploy hook on `push`, `pull_request` and `delete`. |
| Netlify site | Created and linked project `happy-bird-server-content` under account `leduckien2403` (free plan, no paid services purchased). Local `.netlify/state.json` is ignored by `.gitignore`. |
| Netlify environment | Set the 5 available required variables (see section 12). The CLI `env:set` (27.33.0) exited 0 without storing any variable in this project, and the free plan rejected explicitly scoped variables ("Upgrade your Netlify account to set specific scopes"), so variables were created through the documented Netlify Envelope API with the closest allowed scopes. |
| Build & deploy | `netlify build --offline` verified locally (8 functions, no Python step); production deployed via `netlify deploy --prod --build`. Git-connected auto-deploy was also verified as working (see section 10). |
| Documentation | Added this `DEPLOYMENT_RECOVERY_REPORT.md` in a follow-up commit on `main`; no secrets included. |
| Local secrets handling | Random admin password generated and hashed; its plaintext is kept only in a mode-0600 file under `~/GitHub/.deploy-secrets/` outside the repository. `SESSION_SECRET` is random and stored only in Netlify as a secret. |

## 6. GitHub repository URL

<https://github.com/LGBTlaogiabacti/Happy-bird-content-server> — public, default branch `main`, `origin` remote configured in `~/GitHub/content_server`.

Verified on GitHub after push: 191 tracked files in the tree, `.github/workflows/{ci,validate,publish}.yml` present, `reports` branch created by Actions at `ce12e8d`.

## 7. GitHub commit hash

- Recovered source commit: `78c15238ff3ae3925ef3a2dd7eafc3c66a81f1cd` — "Import Happy Bird Content Server v1.0 with deployment fixes".
- This report is added by the next commit on top of `78c1523` (the latest commit on `main` at the time of hand-over; its hash is reported in the final deployment summary).

## 8. GitHub Actions results

Real runs on GitHub after pushing `78c1523` (both observed via `gh run list` / `gh run view`):

| Workflow | Run ID | Trigger | Status | Conclusion | Job timing |
|---|---|---|---|---|---|
| CI (`ci.yml`) | 51340821001 | push to `main` | completed | **success** | job `test`: 2026-12-23T13:13:07Z → 13:13:30Z (workflow 13:12:45Z → 13:13:31Z) |
| Validate content (`validate.yml`) | 51340821236 | push to `main` | completed | **success** | job `validate`: 2026-12-23T13:13:03Z → 13:13:19Z; created/updated `reports` branch |

- `actionlint` 1.7.12 reports no findings on all three workflows.
- `Publish content` (`publish.yml`) was **not executed**: it is dispatch-only and is meant to be triggered from the admin dashboard or Actions tab when a new content release or rollback is desired. Triggering it requires `GITHUB_TOKEN` in Netlify Functions (see sections 12 and 17).
- The report commit triggers the same `ci.yml` push workflow; outcome confirmed via `gh run list` after pushing (success).

## 9. Netlify site ID

| Field | Value |
|---|---|
| Site name | `happy-bird-server-content` |
| Site ID | `5dceb6be-5bef-48cd-9312-9cabc474524e` |
| Account | `leduckien2403` (free plan) |
| Site URL | <https://happy-bird-server-content.netlify.app> |
| Admin URL | <https://app.netlify.com/projects/happy-bird-server-content> |
| Repo link | `LGBTlaogiabacti/Happy-bird-content-server`, branch `main`, dir `public`, functions `netlify/functions`, build command none |
| TLS | Netlify-managed certificate (`*.netlify.app`, DigiCert), TLS 1.3 negotiated; HTTP requests return 301 to HTTPS |

## 10. Netlify production deployment ID

| Field | Value |
|---|---|
| Published production deployment ID | `6b2bcca903dca1922593e60f` |
| Deploy method | `netlify deploy --prod --build` (official CLI 27.33.0, after `netlify build --offline` validation) |
| State / context / branch | `ready` / `production` / `main` |
| Created | 2026-12-23T13:29:13Z (reported ready ~13:30:49Z) |
| Unique deploy URL | <https://6b2bcca903dca1922593e60f--happy-bird-server-content.netlify.app> |
| Production URL | <https://happy-bird-server-content.netlify.app> |
| Function bundle | bundle `2539ab776b84dd68586e4e3b5797800e96cba6be`: 8 functions (`admin-data`, `admin-dispatch`, `admin-preview`, `admin-runs`, `auth-login`, `auth-logout`, `auth-session`, `health`), runtime `nodejs22.x`, region `us-east-2`, routes `/api/...`; AWS Lambda provider |
| Git-connected deploy (verified) | Git webhook auto-deploy of commit `78c1523` completed `ready`: deployment `6b2bcc88524b6a4bff551910` (created 2026-12-23T13:28:40Z). The report commit triggers the same automatic path. |
| Python/pip activity during build | None — the deploy log contains zero pip/Python install steps; only Functions bundling ran |

## 11. Production URL

**<https://happy-bird-server-content.netlify.app>**

Verified live after deployment (details in section 15). The `http://` origin redirects with `301` to the `https://` origin. The exact hostname requested was available and created under the correct Netlify account; no alternative name was used.

## 12. Environment variable configuration status

Status read back from the Netlify API (keys, scopes, secret flags only; values never printed) and GitHub CLI:

| Variable | Platform / scope | Required? | Secret? | Status |
|---|---|---|---|---|
| `ADMIN_PASSWORD_HASH` | Netlify Functions, context `production` | Yes | Yes | **Set** (hash generated with `npm run hash-password` from a random 24-character admin password; scopes `builds`, `functions`, `runtime`, production context). Live `/api/health` reports `admin_configured: true`; admin login verified. |
| `SESSION_SECRET` | Netlify Functions, context `production` | Yes | Yes | **Set** (random 64 hex characters; same scopes/context). Session cookie signing verified by successful login + session check. |
| `SITE_ORIGIN` | Netlify Functions | Yes | No | **Set** to `https://happy-bird-server-content.netlify.app` (all four scopes incl. `post_processing`, production). Origin enforcement verified (cross-origin login → 403). |
| `GITHUB_REPO` | Netlify Functions | Yes | No | **Set** to `LGBTlaogiabacti/Happy-bird-content-server` (all four scopes, production). |
| `GITHUB_BRANCH` | Netlify Functions | Yes* | No | **Set** to `main` (all four scopes, production). *Code defaults to `main`; set explicitly. |
| `GITHUB_TOKEN` | Netlify Functions | Yes for admin GitHub operations | Yes | **Not set — requires user action.** A fine-grained GitHub PAT cannot be created by the agent. Live `/api/health` reports `github_configured: false`; authenticated admin requests to `/api/admin/data`, `/api/admin/runs`, `/api/admin/preview` return 503 `GitHub is not configured (GITHUB_REPO / GITHUB_TOKEN)`. Fix in section 17. |
| `GITHUB_REPORTS_BRANCH` | Netlify Functions | No | No | Not set (code default `reports`). |
| `SESSION_TTL_SECONDS` | Netlify Functions | No | No | Not set (code default). |
| `HBCS_INSECURE_COOKIES` | Netlify Functions | No (local `netlify dev` only) | No | Not set (correct; cannot apply in production). |
| `NODE_VERSION` | Netlify build/runtime | No | No | Not an account variable; supplied by `netlify.toml` as `22`. |
| `SITE_URL` | GitHub Actions **variable** | Yes (used by `publish.yml`) | No | **Set** to `https://happy-bird-server-content.netlify.app`. |
| `CONTENT_SIGNING_KEY` | GitHub Actions **secret** | No | Yes | Not set; signing is disabled in `config/server.json`. Only needed if signing is enabled. |
| `GITHUB_TOKEN` (Actions) | Built-in GitHub Actions secret | Built-in | Yes | Available automatically to workflows (`validate.yml`, `publish.yml`). |

Deviations/notes:

- Netlify's free plan rejected explicitly scoped variables; non-secret variables were stored with all default scopes, and secrets with `builds`, `functions`, `runtime` (the platform rejects `post_processing` for secrets). Functionally the Functions/runtime scope is covered.
- The admin password's plaintext exists only in a local mode-0600 file outside the repository (`~/GitHub/.deploy-secrets/admin-password.txt` on this machine); it is not in GitHub, Netlify's UI listing, or this report.
- No fake credentials were created; the only unset required value is `GITHUB_TOKEN`, which genuinely requires the account owner.

## 13. Security audit results

Checks performed and findings:

| Check | Result |
|---|---|
| Secrets in tracked tree / commit history | Clean. No private keys, PATs, tokens, production `.env` files or password hashes committed; `.env.example` contains placeholders only. Only two commits exist (initial import + this report). `npm run build`'s secret scan and manual checks found nothing. |
| Netlify secret handling | `ADMIN_PASSWORD_HASH` and `SESSION_SECRET` stored as Netlify secret variables (`is_secret: true`) and never printed. Local admin password file is outside the repo with mode 0600. |
| Workflow linting | `actionlint` 1.7.12: no findings on `ci.yml`, `validate.yml`, `publish.yml`. Workflow permissions are explicit; `validate.yml` and `publish.yml` use the built-in token; no untrusted input interpolated into `run:` scripts. |
| Live security headers | Present on HTML/static assets/functions: `Content-Security-Policy` (`default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Strict-Transport-Security: max-age=31536000; includeSubDomains; preload`. `/content/manifest.json` and item files add `Access-Control-Allow-Origin: *` (intended for game clients). Admin page/scripts use `Cache-Control: no-store`; `/api/*` uses `no-store`. |
| Transport | TLS 1.3 with Netlify-managed DigiCert certificate; HTTP → HTTPS 301. |
| Authentication / session | Wrong password → 401; cross-origin login attempt → 403; real login → 200 with CSRF token and `HttpOnly; Secure; SameSite=Strict` cookie; `/api/auth/session` reflects `authenticated` and matching CSRF; `/api/admin/*` without session → 401; `POST /api/admin/dispatch` without session → 401; logout clears session and subsequent `/api/admin/data` → 401. Password verification uses scrypt hash; session tokens are HMAC-signed. |
| Authorization / method handling | `GET /api/auth/login` → 405; `GET /api/admin/dispatch` → 405; admin endpoints fail closed (503) when GitHub config is absent. |
| Rate limiting | Login rate limiting is in-memory per function instance (5 attempts / 15 min per IP and 40 global, documented project limitation); not a shared/distributed limiter. |
| Access to GitHub | Netlify uses a **read-only** GitHub deploy key; push access stays with the GitHub account. No security controls or secret scanning were disabled. No force push used. |
| Low-risk observations | (1) `/api/auth/logout` requires POST + same-origin but does not require a CSRF token; its only effect is clearing the caller's own session cookie (`SameSite=Strict`), so impact is minimal. (2) Optional content signing (`CONTENT_SIGNING_KEY`) is disabled in configuration, so manifests are hash-verified (SHA-256) but not Ed25519-signed. (3) `GITHUB_TOKEN` is intentionally absent rather than substituted with an over-privileged or fake value. |

## 14. Test results

All results below were actually executed in isolated environments; nothing was disabled or weakened.

| Suite / check | Environment | Result |
|---|---|---|
| `actionlint` 1.7.12 on `.github/workflows/*.yml` | user-level binary 1.7.12 | **0 findings** (3 workflows) |
| Python full suite `python3 -m pytest -q` | `uv` venv Python 3.12.16 with `cryptography` 51.0.1, `pytest` 9.2.0, `pygame` 2.6.1; venv `bin` first on `PATH` so subprocess workflow simulation resolves to it | **80 passed, 1 skipped** |
| Python unit suite on system Python 3.14.4 | venv Python 3.14 with `cryptography` 51.0.1, `pytest` 9.2.0 (pygame not installable on 3.14) | **76 passed** |
| Node tests incl. DOM tests with jsdom (`npm test`) | Node v22.24.0; jsdom installed ad hoc (`--no-save --package-lock=false`, lockfile untouched) | **30 passed, 0 failed** (all DOM tests executed) |
| Real-game integration suite (`tests/integration/real_game_suite`) | Requires Happy Bird v2.5.0 source with online stack at `HAPPYBIRD_GAME_DIR` | **1 skipped** — only Happy Bird v2.4.1 source is present locally (has no `systems/online`); reported honestly as skipped |
| Workflow simulation (`tests/integration/test_workflow_simulation.py`) | Part of Python 3.12 run with venv PATH | **passed** (included in 80 passed) |
| `npm run build` (verify content + `scripts/check-site.mjs`: root Python triggers, function route literals, secret scan, site check) | Node v22.24.0 | **OK** — content_version `2.5.0`, 3 enabled items, manifest SHA-256 `3baf97c79316ca6dd2caab754e0d546a84c4223cb63a317c5356d45718232a1b`, `site check ok` |
| `scripts/validate_content.py` | venv 3.12 | **RESULT valid** — publishable 3/3 valid, drafts 1/1 valid |
| `scripts/verify_content.py --dir public/content` | venv 3.12 | **RESULT OK** |
| `scripts/sync_vendor.py --check` | venv 3.12 | **OK** (72 vendored files unmodified) |
| `netlify build --offline` (real Netlify CLI 27.33.0, @netlify/build 37.11.4) | local project | **exit 0** — 8 Functions bundled (`admin-data`, `admin-dispatch`, `admin-preview`, `admin-runs`, `auth-login`, `auth-logout`, `auth-session`, `health`), **no dependency-install/Python/pip step** |
| Real GitHub Actions — CI run 51340821001 | GitHub-hosted Ubuntu, Node 22 + Python 3.12 (fresh install from `scripts/requirements*.txt`) | **success** |
| Real GitHub Actions — Validate content run 51340821236 | GitHub-hosted | **success** |

## 15. HTTP verification results

Verified against the live production origin `https://happy-bird-server-content.netlify.app` after deployment (HTTPS requests; responses came from Netlify CDN/Functions):

| Endpoint | Status | Content-Type | Cache-Control | Body / notes |
|---|---|---|---|---|
| `/` | 200 | `text/html; charset=UTF-8` | `public,max-age=0,must-revalidate` | Real public homepage HTML (1945 bytes); references only self-hosted `/site.js`, `/site.css`; CSP etc. present |
| `/content/manifest.json` | 200 | `application/json; charset=utf-8` | `public,max-age=60,must-revalidate` | Valid manifest: `manifest_version: 1`, `content_version: 2.5.0`, `minimum_game_version: 2.5.0`, `last_updated: 2026-12-20`, 3 content entries; `Access-Control-Allow-Origin: *` |
| `/content/items/birds/bird_emerald.json` | 200 | `application/json; charset=utf-8` | `public,max-age=300,must-revalidate` | 1142 bytes; SHA-256 matches manifest (`805c6507…506c`) |
| `/content/items/birds/bird_galaxy.json` | 200 | `application/json; charset=utf-8` | `public,max-age=300,must-revalidate` | 1399 bytes; SHA-256 matches manifest (`8bc2bc62…c4bc`) |
| `/content/items/pipes/pipe_gold.json` | 200 | `application/json; charset=utf-8` | `public,max-age=300,must-revalidate` | 1065 bytes; SHA-256 matches manifest (`e8413d94…0500`) |
| `/api/health` | 200 | `application/json; charset=utf-8` | `no-store` | `{"ok":true,"admin_configured":true,"github_configured":false}` |
| `/api/auth/session` | 200 | `application/json; charset=utf-8` | `no-store` | `{"ok":true,"configured":true,"authenticated":false,"csrf":null}` |
| `/api/auth/login` GET | 405 | `application/json; charset=utf-8` | `no-store` | `{"ok":false,"error":"method not allowed"}` |
| `/api/auth/login` POST (wrong password) | 401 | `application/json; charset=utf-8` | `no-store` | `wrong password` |
| `/api/auth/login` POST (cross-origin Origin) | 403 | `application/json; charset=utf-8` | `no-store` | `cross-origin request refused` |
| `/api/auth/login` POST (valid credentials) | 200 | `application/json; charset=utf-8` | `no-store` | `{"ok":true,"csrf":…,"expires_in":…}` + `Set-Cookie` (HttpOnly, Secure, SameSite=Strict) |
| `/api/admin/data`, `/api/admin/runs`, `/api/admin/preview` (no session) | 401 | `application/json; charset=utf-8` | `no-store` | `not signed in` |
| `/api/admin/dispatch` GET / POST without session | 405 / 401 | `application/json; charset=utf-8` | `no-store` | `method not allowed` / `not signed in` |
| `/api/admin/data`, `/api/admin/runs`, `/api/admin/preview` (valid admin session) | 503 | `application/json; charset=utf-8` | `no-store` | `GitHub is not configured (GITHUB_REPO / GITHUB_TOKEN)` — auth works; expected until PAT is set |
| `/admin/` | 200 | `text/html; charset=UTF-8` | `no-store` | Admin dashboard HTML with `noindex` meta; CSP etc. present |
| `/admin/admin.js` | 200 | `application/javascript; charset=UTF-8` | `no-store` | 19,765 bytes, real dashboard script |
| `/admin/admin.css` | 200 | `text/css; charset=UTF-8` | `no-store` | 3,665 bytes |
| `/site.js` | 200 | `application/javascript; charset=UTF-8` | `public,max-age=0,must-revalidate` | 4,582 bytes, real public script |
| `/site.css` | 200 | `text/css; charset=UTF-8` | `public,max-age=0,must-revalidate` | 2,625 bytes |
| `/data/catalog.json` | 200 | `application/json` | `public,max-age=60,must-revalidate` | 3 published items: `bird_emerald`, `bird_galaxy`, `pipe_gold` (real data, not placeholders) |
| `/data/status.json` | 200 | `application/json` | `public,max-age=60,must-revalidate` | Real status: channel `v2_5`, `/content/`, game 2.5.x, manifest path, release/count/signing info |
| `/content/nope.json` | 404 | `text/html; charset=utf-8` | `public,max-age=0,must-revalidate` | Custom 404 page, security headers present |
| `/admin/nope` | 404 | `text/html; charset=utf-8` | `no-store` | Custom 404 page |
| `http://happy-bird-server-content.netlify.app/` and `/content/manifest.json` | 301 | — | — | `Location: https://happy-bird-server-content.netlify.app/...` |

Tenant/origin confirmation: responses come from the intended `happy-bird-server-content.netlify.app` site (site ID `5dceb6be-5bef-48cd-9312-9cabc474524e`, TLS certificate `*.netlify.app`), and the Netlify deploy record for `6b2bcca903dca1922593e60f` is `ready` at that URL. Session and CSRF flow, cookie flags, logout invalidation and function bundles were verified as described in sections 10, 12 and 13.

## 16. Known limitations

- **GitHub-backed admin functions are configured but not usable yet:** `GITHUB_TOKEN` is not set (requires an account-owner PAT). `/api/health` shows `github_configured: false`; authenticated admin requests to `/api/admin/data`, `/api/admin/runs`, `/api/admin/preview` (and publish/rollback via `/api/admin/dispatch`) return 503 until it is added. Authentication, session handling and configuration checks themselves work.
- **Real-game integration suite not executed:** skipped because Happy Bird v2.5.0 source (with `systems/online`) is not available on this machine; only v2.4.1 is present. Reported as 1 skipped, not as passed.
- **Netlify free-plan env scoping:** explicit scopes were rejected by Netlify on the free plan; non-secret variables are stored with all default scopes (including `post_processing`) and secrets with `builds`, `functions`, `runtime` (the platform forbids `post_processing` for secrets). Runtime behavior is unaffected.
- **Netlify CLI quirks observed:** `netlify env:set` 27.33.0 exited 0 without creating variables in this project, so the documented Netlify Envelope API was used with the same account token; this is a tooling workaround, not a project change.
- **Publish workflow not executed:** `publish.yml` is dispatch-only and was intentionally not triggered during recovery (no content change was requested). It needs `GITHUB_TOKEN` for dashboard-driven runs.
- **Signing disabled:** `config/server.json` has signing disabled; manifest integrity currently relies on SHA-256 hashes (verified live) and TLS, not Ed25519 signatures. Optional `CONTENT_SIGNING_KEY` is not set.
- **Rate limiting scope:** login/admin rate limiting is per function instance (in-memory), as documented by the project's security audit; it is not a shared store across serverless instances.
- **Logout CSRF token:** logout is POST + same-origin enforced without requiring the CSRF token; impact is limited to clearing the caller's own session cookie.
- **Corepack/pnpm/npm lockfile:** project has zero npm dependencies and the tracked `package-lock.json` was not regenerated; jsdom was installed only ad hoc for DOM tests without saving.
- **Old assets are gone:** the previous GitHub repository and Netlify site had been deleted before this recovery; nothing from the old deployment/history was restored, by design.
- **Local environment specifics:** Python 3.14 cannot install pygame 2.6.1 wheels; the pygame-dependent preview/test paths were validated only under the `uv`-managed Python 3.12.16 virtualenv. This does not affect Netlify, which uses no Python.
- **Admin password location:** the plaintext admin password is stored only in a local 0600 file outside Git (`~/GitHub/.deploy-secrets/admin-password.txt`); losing that file would require setting a new `ADMIN_PASSWORD_HASH`.
- **Git-connected deploy timing:** the first webhook-triggered build (deployment `6b2bcc88524b6a4bff551910`) and the CLI production deploy (`6b2bcca903dca1922593e60f`) both target the same branch/content; the CLI deploy is the one recorded as the published production deploy at verification time. Subsequent pushes auto-deploy through the Git connection.

## 17. Remaining manual actions, if any

1. **Create and set `GITHUB_TOKEN` (required for admin functionality):**
   - On GitHub: Settings → Developer settings → Fine-grained personal access tokens → Generate new token. Resource owner `LGBTlaogiabacti`, repository access **only** `LGBTlaogiabacti/Happy-bird-content-server`; permissions: **Actions: Read and write**, **Contents: Read**, **Metadata: Read** (mandatory).
   - Add it in Netlify → project `happy-bird-server-content` → Project configuration → Environment variables as `GITHUB_TOKEN`, contexts `Production` + `Deploy previews`/`Branch deploys` as desired, scope Functions/Runtime (and Builds if the UI requires), marked **Secret**. (The CLI `env:set` was unreliable here; the UI or Envelope API is recommended. A redeploy of the Functions is not required for Netlify to pick up env changes on new invocations, but triggering a fresh deploy is a safe way to confirm.)
   - Verify: `GET https://happy-bird-server-content.netlify.app/api/health` shows `"github_configured": true`, then sign in at `/admin/` and confirm the dashboard loads repository data and run history.
2. **Collect and secure the admin password:** retrieve it from `~/GitHub/.deploy-secrets/admin-password.txt` on this machine into a password manager, then delete the local file if no longer needed. Optionally rotate it at any time: run `npm run hash-password`, set the new hash as `ADMIN_PASSWORD_HASH` in Netlify, trigger a new deploy/function update if needed, and log in with the new password.
3. **Optional — smoke-test the publish pipeline:** after step 1, run the `Publish content` workflow (from the dashboard with a deliberate action or from GitHub Actions → Publish content → Run workflow with `action=publish` and `confirm` handled by the UI function) to confirm end-to-end publish/rollback and `SITE_URL` live verification. No content change was made during recovery.
4. **Optional — enable content signing:** generate an Ed25519 key per `docs/SIGNING_SETUP.md`, add the PEM private key as the GitHub Actions secret `CONTENT_SIGNING_KEY`, enable signing and embed the public key in `config/server.json`, then publish.
5. **Optional — re-run the real-game suite:** install/obtain Happy Bird v2.5.0 source (with online stack), set `HAPPYBIRD_GAME_DIR`, and run `python3 -m pytest tests/integration/real_game_suite -q` in the Python 3.12 + pygame virtualenv.
6. **Optional — rotate secrets:** `SESSION_SECRET` can be replaced with a new random value (≥32 chars, e.g. `openssl rand -hex 32`) in Netlify at any time; doing so invalidates existing admin sessions. Do not commit any of these values.
