# Content integrity test report

Tested on the content as pushed (release `r0001`: 3 sample items, unsigned) from a fresh clone. "Executed" means the command was run and passed; nothing here describes a live Netlify site.

## Published content (`public/content`)

| Check | Result | How |
|---|---|---|
| `manifest.json` parses with the **game's own parser** for game 2.5.0 | pass | `verify_content.py --dir public/content` |
| Schema: `manifest_version` 1, `content_version` 2.5.0, `minimum_game_version` 2.5.0 | pass | same |
| 3 entries, 3 unique ids, 3 unique file paths | pass | script over the manifest |
| Every entry's file exists; size and SHA-256 equal the manifest | pass (3/3) | same |
| Every enabled item passes the game's item validator | pass (3/3) | same |
| Bird skins (`bird_emerald`, `bird_galaxy`) and pipe skin (`pipe_gold`) | pass | same |
| Files under `public/content` not referenced by the manifest | none (only `manifest.json`, `metadata/categories.json` besides the items) | folder walk |
| Forbidden file types / unexpected folders in `public/content` | none | verifier allowlist |
| Signature | not applicable: signing disabled; the manifest is reported as `unsigned`, never as signed | `info.signature` |
| Path traversal / unsafe names | rejected by validator and verifier (unit tests with `..`, `\`, `%`, `:`, extensions `.py .exe .dll .bat .ps1`) | `tests/unit/test_scan.py`, `test_verify.py` |
| Duplicate ids (also across `items/` and `drafts/`) | rejected | unit test |
| Case / filename rules | ids are lowercase `[a-z0-9_]{2,48}`; file name must equal id | unit tests |
| "Asset" files | none exist: v2.5.0 skins are JSON recipes, not images | audit |

## Generator behaviour (unit-tested)

Deterministic output; refuses invalid content without writing anything; keeps previous release intact on failure; withdraws (never deletes) removed items; bumps an item's version only when its bytes change; content version must increase; `--dry-run` writes nothing.

## SHA-256 and Ed25519

SHA-256 mismatch is detected locally (modified file, wrong size, missing file) and by the real game (modified item refused, nothing installed). Ed25519: signed releases verify with the game's own function; tampered signature, wrong key, missing signature and unsigned content against a key-configured game are all rejected by the real game. The private key never appears in `public/`, `releases/` or logs (tests scan the tree).

## Against the real game (headless, local HTTPS with certificate verification)

14 tests passed: download, install, shop catalogue, purchase, equip, offline restart, withdrawal keeps owned items, rollback delivered as an update, seven server failure modes do not corrupt installed data, previews pixel-identical to the game's Shop icons.

## Not covered

Live Netlify responses (headers, caching, CDN), a real signed release in production, content with more than 3 items (limits are tested synthetically: 501 entries are refused).
