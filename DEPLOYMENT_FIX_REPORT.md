# Deployment fix report

Scope: the repository as pushed to GitHub (branch `main`, commit `3192f54`) and its first Netlify deploy. Everything below was checked by running the code; items that could not be checked here are marked **unverified**.

## 1. Original Netlify error

The build stopped in *Installing dependencies*: `pip install -r requirements.txt` tried to build `pygame==2.6.1` from source and failed with `sdl2-config: not found`. "Building: Complete / Deploying: Skipped".

## 2. Confirmed root cause

* The repository root contained `requirements.txt` with `pygame==2.6.1` and `cryptography>=42` (plus `requirements-dev.txt`). Netlify's build image detects a root-level `requirements.txt`, selects Python through mise (it picked 3.14.3) and runs pip before anything else. **No setting in `netlify.toml` was involved**; the file's mere presence triggers the install.
* **Why pygame was listed (my mistake in v1.0):** the optional preview renderer (`scripts/hbcs/previews.py`, used only in GitHub Actions or on the publisher's machine) needs pygame to draw skins with the game's own code. I put its dependency in the root file together with the tools' real dependency (`cryptography`). Nothing that runs on Netlify imports pygame; Netlify serves static files and Node functions.
* **Python 3.14.3 mattered:** PyPI lists wheels for pygame 2.6.1 only up to CPython 3.13 (2.6.1 is still the newest release), so on 3.14 pip had to compile the source distribution, which needs SDL development files. On Python 3.12 a wheel would have been installed and the deploy would not have failed *at this step* (it would still have installed a useless 15 MB package on every build). So the 3.14 runtime turned an unnecessary dependency into a fatal one. Pinning Python was **not** chosen as the fix: the right fix is that Netlify needs no Python at all.

## 3. Classification of the other log lines

| Message | Class |
|---|---|
| `Failed to fetch cache, continuing with build` | informational: normal cache miss on the first build; the log says it continues |
| pip "new version available" notice | informational |
| `sdl2-config: not found`, `Failed to build 'pygame'` | **fatal** (the blocker) |
| Python 3.14.3 selected by mise | contributing factor (section 2); would also have affected any future Python dependency without wheels |

## 4. Files changed (commit on top of the existing history, nothing recreated)

| File | Change |
|---|---|
| `requirements.txt`, `requirements-dev.txt` (root) | **moved** to `scripts/requirements.txt` (core: `cryptography` only), `scripts/requirements-dev.txt` (pytest) |
| `scripts/requirements-previews.txt` | **new**: `pygame==2.6.1`, only for previews |
| `.github/workflows/{ci,validate,publish}.yml` | **restored** (see 6.1) and pointed at the new requirement files; deploy-check now keeps draft previews (6.5) |
| `.gitignore`, `.env.example`, `.gitkeep` files | **restored** (see 6.1) |
| `scripts/sync_vendor.py` | PNG comparison no longer imports pygame (stdlib decoder; hashes unchanged) |
| `netlify.toml` | comment explaining the root-file rule; settings unchanged |
| `netlify/functions/*.mjs` (8) | `export const config = { path }` literal form (hardening, see 6.6) |
| `public/admin/admin.js` | final run result no longer erased by the page refresh (6.4) |
| `scripts/check-site.mjs` | build check now fails if a Python manifest appears at the root or a function lacks a literal route |
| `tests/unit/test_deployment_config.py`, `tests/node/dashboard.test.mjs`, `tests/node/public.test.mjs` | **new** regression tests |
| docs | `README.md`, `docs/DEPLOYMENT.md`, `docs/SIGNING_SETUP.md` updated; five audit documents added |

## 5. Dependencies removed / relocated

Removed from the Netlify path: pygame (and therefore any SDL requirement), cryptography and pytest. Relocated: all three into `scripts/` (Netlify ignores that folder). The Node side has **no** dependencies (`package.json` is empty of dependencies; the lockfile is consistent). See `docs/DEPENDENCY_ARCHITECTURE.md`.

## 6. Other defects found by the audit

| # | Finding | Class | Evidence |
|---|---|---|---|
| 1 | The GitHub repository has **no `.github/` folder, no `.gitignore`, no `.env.example`, no `.gitkeep` files**: the web "Add files via upload" dropped every dotfile. Consequence: the publish/validate/CI workflows **do not exist on GitHub**, so the dashboard's Publish button would receive "workflow not found" | confirmed defect | `git ls-files` of the clone vs the package |
| 2 | Python dependencies at the repository root (the blocker) | confirmed defect | log + file listing |
| 3 | The vendor integrity check imported pygame just to hash PNGs, so the "core" tools were not actually pygame-free | confirmed defect | `sync_vendor.py` source; now tested with pygame made unimportable |
| 4 | The dashboard erased the final success/failure message of a run when it refreshed its data | confirmed defect | found by the new jsdom test, fixed |
| 5 | In the publish workflow's last step the reports branch was pushed without draft previews (the `reports/previews` folder does not exist in a fresh checkout), so admin previews of drafts vanished after each deployment record | confirmed defect (by reading the workflow; not run on GitHub) | fixed by running `release_tools.py refresh` first |
| 6 | Function route export written as `export { config_ as config }` | **potential defect, not confirmed**: the real Netlify bundler (`netlify build`, @netlify/build 37.11.2) produced the same routes for the original and the fixed form | route metadata compared; kept the documented literal form as hardening |
| 7 | Netlify Secrets Scanning could flag env-var *values* found in committed files (e.g. a real site URL or the repo slug) | potential future problem | no real identifier is committed (grep: placeholders only); keep it that way |
| 8 | Previews: if pygame is missing the release must not fail | verified working | unit test + subprocess test |
| 9 | Multi-game-version channels | limitation, not a defect | the game has one fixed `base_url`; documented in `VERSION_COMPATIBILITY.md` |

Verified working (no change needed): manifest generation and verification, SHA-256, Ed25519 signing, validation, rollback, publishing safety, auth/CSRF/authorization, headers syntax, public site, game compatibility (real game suite).

## 7. Tests executed

See `docs/CONTENT_INTEGRITY_TEST_REPORT.md` (content) and `docs/TESTING.md`. Summary, all run from a fresh clone of the fix commit with fresh virtualenvs:

| Suite | Result |
|---|---|
| Python unit tests (incl. 9 new deployment-config/pygame-free tests) | 76 passed |
| Node tests without jsdom | 18 passed, 12 skipped (DOM tests need the optional jsdom) |
| Node tests with jsdom (real `admin.js` and `site.js` executed) | 30 passed |
| Workflow simulation (local git remote + HTTP server) and real-game suite (14 tests, local HTTPS) | 5 passed |
| `npm run build` (content verification, HTML references, config rules, function routes, secret scan) | ok |
| `netlify build --offline` with the real Netlify CLI 27.31.0 (@netlify/build 37.11.2) | completed: no dependency-install step, no Python, 8 functions bundled with their routes |
| `@netlify/config` + `@netlify/headers-parser` on `netlify.toml` | 9 header rules, 0 errors, no build command, 0 redirects |
| `actionlint` 1.7.12 on all workflows | no findings |
| Core tools in a virtualenv containing only `cryptography` | validate, build manifest, verify, vendor check, publish, rollback, key generation all work |

## 8. Remaining limitations (not hidden)

* **No real Netlify deploy and no real GitHub Actions run were performed.** `netlify dev` could not serve HTTP here (its edge-function runtime needs a download that is blocked in this sandbox), so response headers on a live Netlify site are **unverified**; their syntax and rule set were validated with Netlify's own parsers.
* Netlify and GitHub free-plan quotas were **not** looked up (no access to the official pages here). The design avoids build minutes (no build command) and function calls from players, but check the current limits yourself.
* Rate limiting of the login is per function instance (see `SECURITY_AUDIT.md`).
* Multi-version channels are not operational (game limitation).
* The jsdom DOM tests are optional (`npm install --no-save jsdom`); they are not part of CI by default so that `package.json` stays dependency-free.
* The pushed repository still lacks the dotfiles until you push this commit with Git (not the web uploader).

## 9. Exact next steps

1. Apply the fix to your repository **with Git, not the web uploader** (it drops dotfiles):
   ```
   git clone <your repository URL> && cd <folder>
   git am /path/to/fix-netlify-deploy.patch        # delivered next to the ZIP; or copy the files from the ZIP and run: git add -A
   git status                                       # confirm .github/ and .gitignore are listed
   git push origin main
   ```
   If the push is refused for workflow files, use a credential that may update workflows (GitHub web: *Add file -> Create new file* for each `.github/workflows/*.yml` also works).
2. In Netlify: *Deploys -> Trigger deploy -> Clear cache and deploy site*. Expect the log to show **no** "Installing pip dependencies" and no Python. Publish directory `public`, no build command.
3. Open `/`, `/content/manifest.json` (JSON), `/api/health`.
4. Follow `docs/NETLIFY_DEPLOYMENT_GUIDE.md` for the admin variables, the GitHub repository variable `SITE_URL`, and the first *Validate content* run.
