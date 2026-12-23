# Happy Bird Content Server v1.0

Delivers online skins (bird and pipe) to **Happy Bird v2.5.0** without repackaging the game. Independent project: GitHub (source of truth) + GitHub Actions (validate, build, sign, verify, publish) + Netlify Free (static hosting and a small admin API). No database, no VPS, no paid service.

* The game downloads `https://<site>/content/manifest.json` and the item files it lists. Everything the game checks (schema, SHA-256, optional Ed25519, size, paths) is checked by the **game's own code**, vendored unmodified in `vendor/happybird/`.
* Items in v2.5.0 are JSON recolour recipes, not image files; previews are rendered with the game's renderer.
* Admin dashboard `/admin/`: overview, content manager with previews and JSON, publishing with real pipeline status, release history, rollback. The browser never holds the GitHub token.
* Public site `/`: available skins, current manifest, supported versions, live status - all from real published data.

## Quick start (no accounts needed)

```bash
pip install -r scripts/requirements.txt                       # core tools: cryptography only (no pygame)
pip install -r scripts/requirements-previews.txt -r scripts/requirements-dev.txt   # optional: previews (pygame) + pytest
python scripts/validate_content.py                           # validate content/ with the game's validator
python scripts/release_tools.py publish                      # build manifest + previews, snapshot a release
python scripts/verify_content.py --dir public/content        # verify like the game would
python -m pytest tests/unit -q && npm test && npm run build
HAPPYBIRD_GAME_DIR=/path/to/HappyBird_v2.5.0 python -m pytest tests/integration -q   # real game, optional
```

Go live: `docs/DEPLOYMENT.md`. The package ships with a sample release (3 sample items, unsigned, never deployed).

## Layout

| Path | Purpose |
|---|---|
| `content/` | source items (`items/` published, `drafts/` never), `metadata/disabled.json` |
| `public/` | generated site served by Netlify; `public/content/` is what the game reads |
| `releases/` | immutable snapshots + `history.json` (rollback source) |
| `scripts/` | validation, manifest, verification, release/rollback, previews, vendor sync |
| `netlify/` | admin API functions |
| `.github/workflows/` | `ci`, `validate`, `publish` |
| `docs/` | full documentation |
| `tests/` | unit, integration, real-game suite |

## Documentation

[Compatibility audit](docs/SERVER_COMPATIBILITY_AUDIT.md) - [Architecture](docs/ARCHITECTURE.md) - [Content schema](docs/CONTENT_SCHEMA.md) - [Content management](docs/CONTENT_MANAGEMENT.md) - [Manifest spec](docs/MANIFEST_SPEC.md) - [Publishing workflow](docs/PUBLISHING_WORKFLOW.md) - [Version compatibility](docs/VERSION_COMPATIBILITY.md) - [Security model](docs/SECURITY_MODEL.md) - [Signing setup](docs/SIGNING_SETUP.md) - [Deployment](docs/DEPLOYMENT.md) - [GitHub setup](docs/GITHUB_SETUP.md) - [Netlify setup](docs/NETLIFY_SETUP.md) - [Rollback guide](docs/ROLLBACK_GUIDE.md) - [Testing](docs/TESTING.md) - [Troubleshooting](docs/TROUBLESHOOTING.md)

## Honest status

Verified by execution: tooling, manifest/signature compatibility and the full consume/purchase/equip/withdraw/rollback/offline/failure behaviour against the real v2.5.0 source (headless, local HTTPS). **Not** verified: a real GitHub Actions run, a real Netlify deploy, browser rendering of the dashboard, Windows 7. Multiple game versions are prepared in the layout but **not operational** because the game cannot select a channel (`docs/VERSION_COMPATIBILITY.md`). Details in `docs/TESTING.md`.
