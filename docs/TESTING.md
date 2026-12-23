# Testing

Every result below was produced by actually running the command in the build environment (Ubuntu, Python 3.12.3, pygame 2.6.1, Node 22, headless SDL). Anything not listed under "Executed" was **not** executed.

## Executed

| Level | Command | Result |
|---|---|---|
| Unit - Python (schema, ids, forbidden files, manifest building, hashes, versions, signing/verification, release state, rollback, verification, vendor integrity, deployment config, pygame-free core tools) | `python -m pytest tests/unit -q` | 76 passed |
| Unit - Node (password hashing, sessions, CSRF/Origin, rate limit, authorization, dispatch validation, GitHub calls with a stubbed `fetch`) | `npm test` | 18 passed |
| Frontend - the real `admin.js` and `site.js` executed in jsdom with mocked APIs (login, filters, details, publish pipeline incl. failed run never shown as success, rollback, expired session, XSS, stale live manifest). Needs `npm install --no-save jsdom`; skipped otherwise | `npm test` | 12 passed (skipped without jsdom) |
| Netlify build with the real CLI (27.31.0): config parsed, no dependency install, 8 functions bundled with routes | `netlify build --offline` | completed |
| Netlify config and header rules parsed by Netlify's own libraries | `@netlify/config`, `@netlify/headers-parser` | 9 rules, 0 errors |
| Workflow lint | `actionlint` 1.7.12 | no findings |
| Integration - workflow simulation: the same scripts and `git` commands the workflow runs, against a local bare git remote and a local HTTP server. **Not** GitHub Actions, **not** Netlify | `python -m pytest tests/integration/test_workflow_simulation.py` | 4 passed |
| Real game execution - the real Happy Bird v2.5.0 source (headless) over local **HTTPS with certificate verification**, content produced by this server's CLI | `HAPPYBIRD_GAME_DIR=<game> python -m pytest tests/integration/test_real_game.py` (runs `real_game_suite`, 14 tests) | 14 passed |
| Static analysis / build | `npm run build` (content verification, HTML references, CSP-incompatible inline code, netlify.toml rules, function exports, secret scan) | ok |
| Workflow files | parsed as YAML (structure only) | ok |
| Baseline of the game itself, unmodified | `pytest tests` in the game source | 476 passed |

Everything: `HAPPYBIRD_GAME_DIR=<game> python -m pytest -q` = 81 tests (the real-game wrapper counts as one) in about a minute.

## What the real-game tests verify (list from the specification)

1. connects to the server over HTTPS; 2. downloads and parses the manifest; 3. item JSON loads (remote items registered, never auto-owned); 4. assets: n/a (JSON only) - downloaded files are byte-identical to the published ones; 5. SHA-256 mismatch refused (modified item); 6. signature verified when enabled, and rejected when tampered, missing, signed by another key, or when the server is unsigned but the game has a key; 7. skins appear in the Shop catalogue; 8. preview: the game composes the skin and **the server's preview PNG is pixel-identical to the game's own Shop icon** for blue/red/yellow/black/ghost birds and a pipe; 9. purchase works (and not twice); 10. equip works; 11. owned items remain after restart; 12. withdrawn items: owned+equipped kept, non-owned removed; 13. rollback release reaches the game as a normal update (higher item version); 14. offline restart keeps cached content, ownership and equipment; 15. server failures (HTTP 500, garbage, HTML, truncated, empty manifest, missing item file, wrong size) never corrupt installed content, and the game recovers when the server does.

## NOT executed (manual or impossible here)

* A real GitHub Actions run (`ci.yml`, `validate.yml`, `publish.yml` have only been parsed and their commands simulated).
* A real Netlify deploy: headers in `netlify.toml`, the esbuild bundling of Functions, `netlify dev`, Netlify's HTTPS/CDN behaviour. Functions were tested by calling their handlers directly.
* The `GITHUB_TOKEN`-protected API calls against the real GitHub API (stubbed `fetch` only).
* Real internet TLS with a CA-signed certificate, and the game on Windows 7 / Python 3.8.10 (the target of the game); the game ran on Python 3.12.
* A real browser (layout, CSS, CSP enforcement): the scripts were executed in jsdom only.
* `netlify dev` serving HTTP (its edge-function runtime could not start in the sandbox).
* Visual comparison of the preview card against the Shop screen (only icon pixel parity is tested).
* Multiple game versions: no second game version exists.
