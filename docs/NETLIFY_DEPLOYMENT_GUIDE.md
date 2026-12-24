# Netlify deployment guide (free plan)

Configuration (all in `netlify.toml`): publish `public`, functions `netlify/functions`, `NODE_VERSION=22`, **no build command**, no redirects, header rules for the game and security.

## What happens on a deploy

1. Netlify clones the repository. It finds `package.json` (no dependencies) and installs nothing meaningful. It must **not** find any Python dependency file at the root; if you ever see "Installing pip dependencies" in the log, a file from the list in `DEPENDENCY_ARCHITECTURE.md` has crept into the root.
2. The 9 functions (`admin-data`, `admin-dispatch`, `admin-preview`, `admin-runs`, `admin-verify`, `auth-login`, `auth-logout`, `auth-session`, `health`) are bundled (verified locally with the real Netlify CLI).
3. `public/` is published. The log lines `Failed to fetch cache, continuing with build` and pip's upgrade notice are harmless.

## One-time setup

1. Push the repository **with Git** so `.github/` is included.
2. Netlify: import the repository; leave the build command empty; publish directory `public`.
3. Environment variables (scope **Functions** only, not Builds): `ADMIN_PASSWORD_HASH` (from `npm run hash-password`), `SESSION_SECRET` (>=32 random characters), `SITE_ORIGIN` (the site's origin, no trailing slash), `GITHUB_TOKEN` (fine-grained, this repository only: Actions r/w, Contents r, Metadata r), `GITHUB_REPO` (`owner/name`), `GITHUB_BRANCH` (`main`).
4. GitHub: repository variable `SITE_URL`; secret `CONTENT_SIGNING_KEY` (required while `config/server.json` has `signing.enabled: true`); every workflow declares explicit `permissions`, so the repository default can stay read-only.
5. Run **Actions -> Validate content** once to create the `reports` branch.
6. Deploy; open `/`, `/content/manifest.json`, `/admin/`, `/api/health`.

## Secrets Scanning

Left enabled. Netlify looks for the *values* of your environment variables in the repository and build output. Do not write the real site URL, repository slug or any secret into committed files or docs (the repository currently contains only placeholders). Scoping variables to Functions should keep them out of the build scan (Netlify setting; not verified here).

## Checks you can run yourself

| Check | Command |
|---|---|
| Repo rules (no Python files at root, routes, CSP-safe HTML, no secrets) | `npm run build` |
| Netlify's own build | `npx netlify-cli build --offline` (bundles functions; no install step) |
| Content as the game sees it | `python scripts/verify_content.py --url https://<site>/content/` |

## Free-plan considerations (limits **not** verified here; check Netlify's current pricing page)

The site needs no build minutes (no build command) and players cause only static requests. Each release produces two deploys (release commit, deployment record). Functions run only for admin use.
