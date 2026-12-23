# Manifest specification (as generated and served)

The format is the game's (see `SERVER_COMPATIBILITY_AUDIT.md` section 2). This server produces it with the game's own builder (`vendor/happybird/tools/build_content_manifest.py`, function `build()`), serialised exactly like the game tool (`json.dumps(indent=4)` + newline, UTF-8).

```json
{
    "manifest_version": 1,
    "content_version": "2.5.1",
    "minimum_game_version": "2.5.0",
    "last_updated": "2026-12-20",
    "content": [
        { "id": "bird_emerald", "type": "bird_skin", "version": 2, "file": "items/birds/bird_emerald.json",
          "sha256": "<64 hex>", "size": 812, "minimum_game_version": "2.5.0", "enabled": true }
    ]
}
```

## How fields are produced

| Field | Source |
|---|---|
| `content_version` | `--content-version` or previous patch + 1 (first release `2.5.0`); must be strictly higher than the live one |
| `minimum_game_version` | channel in `config/channels.json` |
| `last_updated` | UTC date of the release |
| `version` (entry) | 1 for a new item; previous + 1 when the file bytes changed; unchanged otherwise |
| `sha256`, `size` | computed from the exact bytes that are published |
| `enabled` | `false` for ids in `disabled.json` and for items whose source file disappeared (entry is kept so the game can withdraw it) |

Entries are ordered by the builder: bird skins first, then pipe skins, each by file name. Generation is deterministic: the same content and release date give identical bytes (tested).

## Files served under `/content/`

`manifest.json`; `items/birds/<id>.json`; `items/pipes/<id>.json`; `signatures/manifest.sig` (only when signing is enabled); `metadata/categories.json` (informational, not read by v2.5.0). Nothing else is allowed; `verify_content.py` fails on any other file.

## Verification performed on every release (before commit) and on the live site (after deploy)

The game's `parse_manifest`; size and SHA-256 of every file; the game's item validator for every enabled entry; signature check when configured; folder allowlist; for the live site also HTTPS, content type, no cross-origin redirects, manifest cache lifetime.
