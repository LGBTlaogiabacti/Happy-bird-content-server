# Repository architecture audit

Audited from a clone of the pushed repository (172 tracked files at commit `3192f54`). Classification: **E. mixed**: a static frontend (plain HTML/CSS/ES modules, no framework, no build) + Netlify Functions (Node 22, ESM, no dependencies) + Python tooling that runs only on a developer machine or in GitHub Actions.

## 1. Frontend

`public/index.html` + `site.js` + `site.css` (public site), `public/admin/{index.html,admin.js,admin.css}` (dashboard), `public/404.html`. No bundler, no framework, no inline script/style (CSP `default-src 'self'`). Data files: `public/data/{status,catalog}.json` (generated), `public/previews/*.png` (generated). The pages call only same-origin URLs.

## 2. Backend

Eight Netlify Functions under `/api/*` (`auth-login/logout/session`, `admin-data/runs/preview/dispatch`, `health`) using only Node built-ins and the GitHub REST API. No Netlify Blobs, no database. Shared code in `netlify/lib`.

## 3. Static hosting

Netlify serves `public/` as is. `public/content/` is what the game downloads (`manifest.json`, `items/{birds,pipes}/*.json`, `signatures/` when signing, `metadata/`).

## 4. Netlify Functions usage

Invoked only by an administrator using the dashboard. Players never call a function.

## 5. Python utilities

| Script | Purpose | Runs where | Needs |
|---|---|---|---|
| `scripts/validate_content.py`, `build_manifest.py`, `verify_content.py`, `release_tools.py` (publish, rollback, mark-deployment, list, generate-key), `sync_vendor.py` | validate, build, verify, sign, roll back | developer machine, GitHub Actions | stdlib + `cryptography` (signing only) |
| `scripts/render_previews.py`, `release_tools.py refresh/publish` (preview step) | render skin previews with the game's own code | GitHub Actions, publisher machine | `pygame` (optional: skipped with a warning when absent) |
| `scripts/hbcs/*` | library; imports the vendored game modules | same | same |
| `vendor/happybird/` | unmodified game modules (validator, parser, builder, renderer) + 13 sprites | same | (the renderer needs pygame) |

None runs during the Netlify deploy. **Pygame is imported only by `hbcs/previews.py`** (lazy import, failure tolerated in `catalog.py`).

## 6. Build pipeline

Netlify: no build command; publish `public/`; bundle `netlify/functions`. GitHub Actions (`ci`, `validate`, `publish`) generate and commit `public/`. The Netlify build image installs dependencies only for what it detects at the repository root: after the fix that is `package.json` (no dependencies) only.

## 7. Dependency relationships

See `docs/DEPENDENCY_ARCHITECTURE.md`. The game (Pygame application) and the server are separate; the server contains a vendored, integrity-checked copy of the game modules it reuses and does not import the game's runtime.

## 8. Publishing workflow

Dashboard -> Netlify Function (server-side token) -> `workflow_dispatch` of `publish.yml` -> validate, manifest, optional signature, verification, snapshot -> commit to `main` -> Netlify deploy -> live verification -> recorded result. Details: `docs/PUBLISHING_WORKFLOW.md`.

## 9. GitHub integration

Fine-grained token (Actions r/w, Contents r, Metadata r) only in Netlify; workflows use `GITHUB_TOKEN`; admin data is read from the orphan `reports` branch.

## 10. Architectural problems identified

1. Python requirements at the repository root (fixed).
2. Dotfiles (workflows) missing from the pushed repository (fix delivered; needs a Git push).
3. "Core" tools were not strictly pygame-free (vendor check) (fixed).
4. Two Netlify deploys per release (the release commit and the deployment-record commit). Harmless on a static site; reduce by removing the record commit if deploy count matters.
5. `public/` previews are binary files committed to Git; they are small (a few KB each) and regenerate deterministically. If content grows to hundreds of skins, repository size grows slowly (about 10 KB per skin).
