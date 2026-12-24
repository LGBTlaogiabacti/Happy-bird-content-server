# Deployment

**Current deployment:** <https://happy-bird-server-content.netlify.app> (admin `/admin/`, repository
`LGBTlaogiabacti/Happy-bird-content-server`). Live content is signed with Ed25519 and the game package points at
`https://happy-bird-server-content.netlify.app/content/`.

The original package was not deployed by its author. The steps below reproduce a deployment from scratch; each ends
with a check.

1. **Create the repository** and push this folder (`GITHUB_SETUP.md`). Branch `main`.
2. **Create the Netlify site** from the repository, no build command, publish directory `public` (already in `netlify.toml`) (`NETLIFY_SETUP.md`). Note the site URL.
3. **Netlify environment variables** (Functions scope): `ADMIN_PASSWORD_HASH`, `SESSION_SECRET`, `SITE_ORIGIN`, `GITHUB_TOKEN`, `GITHUB_REPO`, `GITHUB_BRANCH` (see `.env.example`). Generate the hash locally with `npm run hash-password`. The fine-grained `GITHUB_TOKEN` needs Actions read/write, Contents read and Metadata read on this repository only (the publish workflow pushes with the built-in Actions token).
4. **GitHub**: repository variable `SITE_URL` (the Netlify URL), secret `CONTENT_SIGNING_KEY` (`SIGNING_SETUP.md`), Actions workflow permissions. Every workflow declares its own `permissions:` block (`contents: write` only in `validate.yml` and `publish.yml`, `contents: read` in `ci.yml`), so the repository default can be **read**.
5. Run **Actions -> Validate content** once: it creates the `reports` branch the dashboard reads.
6. Open `https://<site>/admin/`, sign in, Publish tab -> Run validation -> Publish. The pipeline must end green, including *Verify deployment*. Overview -> Verify live site now re-checks the live manifest, signature and items on demand.
7. Open `https://<site>/content/manifest.json` and `/content/signatures/manifest.sig` (JSON/raw bytes, not HTML) and the public site `https://<site>/`.
8. In the game set `data/online/content_config.json`: `"enabled": true`, `"base_url": "https://<site>/content/"`, `"public_key": "<server public key>"`, `"require_signature": true`.

The repository contains production history `r0001` (original unsigned sample) and `r0002` (signed bootstrap release
with the same three sample items). The three sample items are real published content; add new items to `content/items`
and publish, or withdraw/roll back as described in `CONTENT_MANAGEMENT.md` and `ROLLBACK_GUIDE.md`.

## Local checks without any account

```
pip install -r scripts/requirements.txt -r scripts/requirements-previews.txt -r scripts/requirements-dev.txt
python scripts/validate_content.py && python -m pytest tests/unit -q
npm test && npm run build
HAPPYBIRD_GAME_DIR=/path/to/HappyBird_v2.5.0 python -m pytest tests/integration -q   # real game
```
