# Content schema

The authoritative definition is the game's validator (`vendor/happybird/systems/online/content_validator.py`); this server runs it unchanged. The summary is in `SERVER_COMPATIBILITY_AUDIT.md` section 3.

## Bird skin (`content/items/birds/bird_emerald.json`)

```json
{
  "id": "bird_emerald", "name": "Emerald Bird", "description": "A beautiful emerald-colored bird.",
  "category": "bird_skin", "rarity": "rare", "price": { "coins": 600 }, "tags": ["green", "nature"],
  "render": { "recipe": { "base": "blue", "ops": [
    { "op": "colorize", "target": "body", "top": [80, 255, 160], "bottom": [20, 140, 90] },
    { "op": "speckle", "target": "body", "color": [220, 255, 230] } ] } },
  "order": 40
}
```

## Pipe skin (`content/items/pipes/pipe_gold.json`)

```json
{
  "id": "pipe_gold", "name": "Golden Pipes", "category": "pipe_skin", "rarity": "epic", "price": { "coins": 1500 },
  "render": { "ops": [ { "op": "colorize", "target": "all", "top": [255, 235, 120], "bottom": [210, 150, 20] } ],
              "night_ops": [ { "op": "colorize", "target": "all", "top": [200, 175, 80], "bottom": [140, 95, 15] } ] },
  "order": 17
}
```

Operation parameters: `colorize` (`color` or `top`+`bottom`), `hue` (`shift` -360..360), `tint`/`multiply`/`speckle`/`outline` (`color`), `brighten` (`amount` -255..255); `target` is one of `body wing beak eye color all`.

## Rules added by this server (stricter than the game, on purpose)

* The file name must equal the id; it must live in `birds/` (bird skins) or `pipes/` (pipe skins).
* `version` must **not** appear in item files: the manifest owns it and the builder bumps it. (The game would require it to equal the manifest value, which is fragile for rollbacks.)
* Only `.json` files, no symlinks, no nested folders, nothing else under `content/items` or `content/drafts` (`.gitkeep` is tolerated).
* Ids equal to a built-in game item id are rejected (the game would quarantine them).
* Keys starting with `_` (for example `"_comment"`) are allowed; the game drops them. They are part of the hashed bytes.
* Id prefixes `bird_` / `pipe_` are recommended (warning only).
