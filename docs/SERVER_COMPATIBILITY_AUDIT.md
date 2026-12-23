# Server compatibility audit (Happy Bird v2.5.0)

Source inspected: `HappyBird_v2_5_0_COMPLETE.zip` (217 files). Everything below was read from the code, not assumed. File names are relative to the game source.

## 1. Most important findings

| # | Finding | Consequence for this server |
|---|---|---|
| 1 | **Remote content is JSON only.** There are no remote PNG/audio assets. A skin is a *recolour recipe* (`render.recipe` / `render.ops`) applied by the game to its own sprites (`systems/render/skin_factory.py`, `world_skins.py`). | "Asset" validation, hashing and preview are done on item JSON files. Previews must be rendered by running the game's own render code, which this server does (CI, pygame). |
| 2 | **One fixed endpoint.** `data/online/content_config.json` holds a single `base_url`; the game requests `<base_url>manifest.json` and `<base_url>signatures/manifest.sig`. It cannot select a channel or send its version. | Multi-version support is *prepared* (config + path layout) but not operational. See `VERSION_COMPATIBILITY.md`. |
| 3 | **Item path is fixed by id and type** (`items/birds/<id>.json`, `items/pipes/<id>.json`); anything else is rejected (`manifest_manager.validate_content_path`). | Files cannot be content-addressed/immutable. They are revalidated (`max-age=300, must-revalidate`) and old files are never deleted. |
| 4 | **The game never downgrades an item** (`plan_updates`: a lower `version` is `older_version`, skipped). | A rollback must publish the old bytes with a *higher* `version`. Implemented. |
| 5 | **Withdrawal never removes ownership** (`enabled:false` / missing entry => `withdrawn`; owned items kept). | "Unpublish" = `enabled:false`. Verified with the real game. |
| 6 | **The game's example `netlify.toml` does not work as written**: it publishes folder `content` but sets headers for `/content/*`, so headers never match, and `base_url` would have to point at the site root. | This project publishes `public/` with the manifest at `/content/manifest.json` and headers that actually match. |
| 7 | Ids such as `bird_sunset` are **built-in** ids and rejected. | Scanner checks ids against the game's built-in item data (found while building the samples). |
| 8 | `version` inside an item file must equal the manifest's version. | Server policy: item files must not contain `version`; the builder owns it. |

## 2. Manifest schema (version 1) — `systems/online/manifest_manager.py`

Top level: `manifest_version` (must be `1`), `content_version` (dotted number, 1-4 numeric parts, up to 4 digits), `minimum_game_version` (dotted number), `last_updated` (free text <=32 chars), `content` (list, <=500 entries). Unknown keys are ignored. Whole manifest rejected for: invalid UTF-8/JSON, duplicate keys, `NaN`/`Infinity`, bad types, duplicate ids, bad hash/size/version, unsafe path, >500 entries, >256 KiB, or `minimum_game_version` newer than the game.

Entry: `id` (`^[a-z0-9_]{2,48}$`, unique), `type` (`bird_skin`|`pipe_skin`; unknown types are *skipped*, not an error), `version` (int 1..10^6), `file`, `sha256` (64 hex), `size` (1..16384), `minimum_game_version` (optional), `enabled` (bool, default true). `file` must be `items/birds/<id>.json` or `items/pipes/<id>.json`; chars `A-Za-z0-9_./-` only, <=120 chars, no `..`, `//`, `\`, `%`, `:`; `.py .pyc .pyd .pyw .exe .dll .bat .cmd .ps1 .com .msi .vbs .js .jar .zip .7z .rar .so .dylib .sh .scr .lnk` always refused.

## 3. Item schema — `systems/online/content_validator.py`

UTF-8, no BOM, no NUL, valid JSON, no duplicate keys, no `NaN`, top level object, <=16384 bytes, no executable magic bytes (`MZ`, `PK`, ELF, `#!`, `CAFEBABE`). Allowed fields: `id name description category rarity price tags render order version availability unlock_conditions secret hint rotation bundle_eligible schema`; other fields reject the file **except keys starting with `_`**, which are dropped. `name` 1-40, `description` 0-200 (no control chars), `rarity` one of `common uncommon rare epic legendary`, `price` integer coins 1..1,000,000 and/or gems 1..100,000 (never free, no other currency), `tags` <=8 (`[a-z0-9_ -]{1,24}`), `order` 0..99999 (remote items always sort after built-ins), `render` only the operations `colorize hue tint multiply speckle outline brighten`, 1..12 per list, colours `[r,g,b]` ints 0..255. Bird skins: `render.recipe{base,ops}` or `render.skin`; base in `blue red yellow black ghost`. Pipe skins: `render.ops` (+ `night_ops`). Remote items cannot set `acquisition assets slot effect modes conflicts stackable tier`.

## 4. Integrity, signing, transport

* SHA-256 of the exact bytes (streamed), compared with the manifest, re-checked at install and at every load.
* Ed25519 over the exact bytes of `manifest.json`; signature file `signatures/manifest.sig` (raw 64 bytes, hex or base64); public key (64 hex) in `content_config.json`. Key configured => signature mandatory (fail closed). Needs the `cryptography` package on the player's machine. Verification code reused as-is: `systems/online/signature.py`.
* HTTPS only, origin-locked, no query strings, redirects only inside the same origin and folder (max 3), `Accept-Encoding: identity`, HTML responses rejected, `User-Agent: HappyBird-ContentClient/2.5`, limits: manifest 256 KiB, item 16 KiB, total 8 MiB, 500 entries, timeouts 8 s / 20 s.

## 5. Behaviour the server relies on

* Cache: the last accepted manifest is cached in `downloaded_content/`; installed items are re-hashed on every load. Offline or failing server => the game keeps working with cached content (verified, see `TESTING.md`).
* Persistence: ownership and equipment live in the save, not in the content folder.
* Content applies only when no run is in progress.

## 6. Reusable code (reused unmodified, vendored in `vendor/happybird/`, provenance in `VENDOR.json`)

`content_validator.validate_item_bytes`, `manifest_manager.parse_manifest`/`plan_updates`, `signature.verify_manifest_signature`, `tools/build_content_manifest.py` (`build()`: validation, SHA-256, size, version bumps, disabled handling), `SkinFactory`, `PipeSkinCache`, `IconFactory`, `ItemDatabase`, `ShopConfig`.

## 7. Missing in the game (not claimed by this server)

Channel/version selection; key rollover or revocation; anti-replay (timestamp/sequence); per-file signatures; TLS pinning; telemetry-free update channels. Each is listed under future work in `VERSION_COMPATIBILITY.md` / `SECURITY_MODEL.md`.

## 8. Integration risks

1. Windows 7 / Python 3.8 root certificates may not trust Netlify's CA; the game then stays offline (documented by the game). Not testable here.
2. A signing key mismatch between server and the game's `public_key` makes every update fail closed; the server refuses to publish if its key does not match `config/server.json`.
3. Stale CDN content right after a deploy: handled by short manifest cache and the pipeline's live verification.
4. An item whose bytes change without a version bump would be refused; the builder always bumps.

## 9. Recommended architecture (implemented)

GitHub = source of truth (`content/`); GitHub Actions = validate/build/sign/verify/snapshot/commit and live verification; Netlify = static hosting of `public/` (no build) plus small Functions for the admin API; no database.
