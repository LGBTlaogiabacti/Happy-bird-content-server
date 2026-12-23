# Security audit

Classification: **C** confirmed defect, **P** potential, **N/A** not applicable, **V** verified working. "V" means exercised by a test or a command listed in `TESTING.md`.

## Secrets and credentials

| Item | Class | Notes |
|---|---|---|
| Real secrets committed | V (none) | grep of the working tree and `git log -p` for private keys, GitHub tokens, scrypt hashes: no match. Only placeholders (`YOUR-SITE.netlify.app`) exist. If you ever commit a real credential, rotate it; do not just delete it |
| Private signing key | V | generated only outside the repo (`generate-key` refuses repo paths); read from `CONTENT_SIGNING_KEY` or a local file; absent from `public/`, `releases/`, logs; `npm run build` scans for PEM keys |
| GitHub token in the browser | V (none) | only read server-side in functions; tests assert it is never in any response body or header |
| `.gitignore` | C (was missing from GitHub, fixed) | ignores keys, `.env*`, `reports/`, `node_modules/` |
| Netlify Secrets Scanning | V | enabled, not disabled or loosened (build check fails otherwise) |

## Authentication and authorization

| Item | Class | Notes |
|---|---|---|
| Password check | V | scrypt, constant-time compare, cost limits on stored parameters |
| Session | V | signed token, expiry, `__Host-` cookie `HttpOnly; Secure; SameSite=Strict`; token swap/forgery rejected |
| CSRF | V | Origin must equal `SITE_ORIGIN`; per-session token required for every non-GET |
| Authorization on every privileged endpoint | V | unauthenticated calls to data/runs/preview/dispatch return 401 and nothing reaches GitHub |
| Client-side-only checks | N/A | the UI hides nothing the server does not enforce |
| Brute-force limiting | **P** | counters live in function memory: per instance, reset on cold start. Mitigated by scrypt and a long password; add a Netlify/edge rate-limit rule on `/api/auth/login` for a hard limit |
| Single shared admin password, no MFA | P | acceptable for a hobby deployment; GitHub account security protects the pipeline |
| Insecure cookie dev switch | V | `HBCS_INSECURE_COOKIES` ignored when `CONTEXT=production` |

## Publishing path

| Item | Class | Notes |
|---|---|---|
| Dispatch input validation | V | allowlisted action, strict regexes, `confirm:true`, 4 KiB body cap |
| Workflow script injection | V | inputs reach shell only through environment variables and are re-validated by regex in the first step; `actionlint` clean |
| Token scope | V (documented) | Actions r/w, Contents r, Metadata r, one repository: cannot push code |
| Overwriting unrelated content | V | output built beside the live folder, verified, swapped; previous releases are immutable snapshots; rollback is a new release |
| Unrestricted publishing endpoint | V (none) | publishing exists only as an authenticated, CSRF-protected dispatch |
| `GITHUB_TOKEN` can push to `main` from Actions | note | needed for the commit step; protect `main` with a rule that lets only the bot bypass |

## Content handling

Only `.json` item files at fixed paths; executables, scripts, symlinks, nested folders, path traversal, oversize files, invalid UTF-8/JSON, duplicate keys, unknown fields and unsupported operations are rejected (V). No `eval`/`exec` on content (V, by inspection). Dashboard and public site render all data with `textContent`; a hostile item name stayed text in both DOM tests (V). CSP without `unsafe-inline`/`unsafe-eval` (V by config parse; effect in a real browser unverified).

## Transport

HTTPS and origin rules are enforced by the game; the server never redirects `/content`. HSTS header configured (unverified on live site).

## Residual risks

Anyone able to push to `main` can publish unsigned content (enable signing + branch protection); replay of an older validly signed manifest is possible by design of the game (item versions cannot be downgraded, but new items can be hidden); no key rotation in the game.
