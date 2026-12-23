# Deployment

Nothing in this project has been deployed by the author of the package: no GitHub repository, Netlify site, token or key existed. Follow the steps below once; each ends with a check.

1. **Create the repository** and push this folder (`GITHUB_SETUP.md`). Branch `main`.
2. **Create the Netlify site** from the repository, no build command, publish directory `public` (already in `netlify.toml`) (`NETLIFY_SETUP.md`). Note the site URL.
3. **Netlify environment variables** (Functions scope): `ADMIN_PASSWORD_HASH`, `SESSION_SECRET`, `SITE_ORIGIN`, `GITHUB_TOKEN`, `GITHUB_REPO`, `GITHUB_BRANCH` (see `.env.example`). Generate the hash locally with `npm run hash-password`.
4. **GitHub**: repository variable `SITE_URL` (the Netlify URL), optional secret `CONTENT_SIGNING_KEY` (`SIGNING_SETUP.md`), Actions allowed to write (Settings -> Actions -> General -> Workflow permissions -> Read and write).
5. Run **Actions -> Validate content** once: it creates the `reports` branch the dashboard reads.
6. Open `https://<site>/admin/`, sign in, Publish tab -> Run validation -> Publish. The pipeline must end green, including *Verify deployment*.
7. Open `https://<site>/content/manifest.json` (JSON, not HTML) and the public site `https://<site>/`.
8. In the game set `data/online/content_config.json`: `"enabled": true`, `"base_url": "https://<site>/content/"` (and `"public_key"` if signing).

The repository ships with a sample release `r0001` (three sample items, unsigned, deployment status `pending` because it was never deployed). Delete the sample items (or keep them as drafts) before the first real publish if you do not want players to see them; the pipeline then withdraws them.

## Local checks without any account

```
pip install -r scripts/requirements.txt -r scripts/requirements-previews.txt -r scripts/requirements-dev.txt
python scripts/validate_content.py && python -m pytest tests/unit -q
npm test && npm run build
HAPPYBIRD_GAME_DIR=/path/to/HappyBird_v2.5.0 python -m pytest tests/integration -q   # real game
```
