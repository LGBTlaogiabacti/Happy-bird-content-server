# Dependency architecture

| Layer | Where declared | Contents | Installed by |
|---|---|---|---|
| Happy Bird game | **not in this repository** | pygame etc. | the game project |
| Frontend (public site, dashboard) | nothing to install | plain browser JS | nobody |
| Netlify Functions | `package.json` / `package-lock.json` | **no dependencies** (Node built-ins only) | Netlify (`npm install` is a no-op) |
| Python core tools | `scripts/requirements.txt` | `cryptography>=42` | developer, GitHub Actions |
| Python previews | `scripts/requirements-previews.txt` | `pygame==2.6.1` | GitHub Actions, publisher machine |
| Tests | `scripts/requirements-dev.txt` | `pytest>=7` | developer, CI |
| Optional DOM tests | none committed (`npm install --no-save jsdom`) | jsdom | developer |
| Vendored game modules | `vendor/happybird/` + `VENDOR.json` | game source files, 13 sprites | copied by `scripts/sync_vendor.py --game <path>`; integrity checked by `--check` |

## Rules (enforced by tests and `npm run build`)

1. **No Python dependency file at the repository root** (`requirements*.txt`, `Pipfile*`, `pyproject.toml`, `runtime.txt`, `.python-version`, `.tool-versions`, `mise.toml`, `poetry.lock`, `uv.lock`, `setup.py/cfg`). Netlify's build image detects these and installs a runtime and packages on every deploy.
2. `pygame` is allowed only in `scripts/requirements-previews.txt`.
3. The core tools must run without pygame (tested with pygame made unimportable: sync check, validate, build, verify, publish with `--no-previews`, rollback, key generation).
4. `package.json` has no dependencies; anything the functions need comes from Node itself.
5. Workflows install only from files under `scripts/` (tested that the referenced files exist).

## Python version

The tools are tested on Python 3.12 (the version pinned in the workflows). Netlify never runs them. If you run them locally on a newer Python, the core tools only need `cryptography` (it ships wheels for new versions); previews need a Python version for which pygame publishes a wheel (3.8-3.13 for pygame 2.6.1 at the time of writing, verified on PyPI).

## Local use

```
pip install -r scripts/requirements.txt                                   # validate, build, verify, sign, rollback
pip install -r scripts/requirements-previews.txt -r scripts/requirements-dev.txt   # previews + tests
```
