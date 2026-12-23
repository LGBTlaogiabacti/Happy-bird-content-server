# Netlify setup

1. Netlify -> Add new site -> Import from Git -> choose the repository.
2. Build settings: leave the build command **empty**, publish directory `public`, functions directory `netlify/functions` (all in `netlify.toml`). Node 22 is set there.
3. Site configuration -> Environment variables: add the six variables from `.env.example` (scope: Functions; mark `GITHUB_TOKEN`, `SESSION_SECRET`, `ADMIN_PASSWORD_HASH` as secret). Set `SITE_ORIGIN` to the final origin (custom domain if you add one) with no trailing slash.
4. Do **not** disable Secrets Scanning. Do not add the variables to `SECRETS_SCAN_OMIT_KEYS`. (`public/` contains no secrets; the signing *public* key is not secret.)
5. Deploy. Check: `/content/manifest.json` returns JSON with `Cache-Control: public, max-age=60, must-revalidate`; `/content/nope.json` returns 404; `/admin/` loads; `/api/health` returns booleans.
6. HTTPS is automatic. The game requires HTTPS and refuses redirects to another origin: do not add redirects for `/content/*` (an SPA catch-all would serve HTML with status 200 and the game would reject it). A custom domain works; update `SITE_ORIGIN`, `SITE_URL` and the game's `base_url`.

Free-plan notes: static requests are the only traffic from players; Functions are used only by admins; deploys triggered by every commit to `main` (publish + deployment record = two deploys per release).

Headers in `netlify.toml` (JSON content types, CORS `*` for `/content/*`, short manifest cache, CSP, `no-store` for admin/api) were written against Netlify's documented syntax but could not be exercised on a real Netlify site by the author; step 5 is the check.
