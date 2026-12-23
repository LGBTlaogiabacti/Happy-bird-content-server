# Version compatibility

## What works today

One channel, `v2_5`, served at `/content/`, `game_versions: 2.5.x`, `minimum_game_version: 2.5.0`. Happy Bird v2.5.0 consumes it (tested with the real game). The game compares `minimum_game_version` (manifest and per entry) with its own version and ignores what it cannot use.

## What does NOT exist yet

The game has one fixed `base_url` and does not tell the server its version, so **the server cannot send different manifests to different game versions today**. `config/channels.json` supports exactly one active channel and the build refuses more, to avoid pretending otherwise.

## How v2.6.0 / v2.7.0 will be supported

1. Keep `/content/` frozen as the v2.5.x channel: never remove fields v2.5.0 needs; new item types are skipped by 2.5.0 (`unknown type`), new fields on existing types would be *rejected* by 2.5.0, so they must not be added there.
2. A future game release ships its own `base_url`, e.g. `https://site/content/v2.6/`. The signature path is relative to `base_url`, so signing works per channel unchanged.
3. Game-side change required: only the shipped `base_url` (and, for new schema, the validator). No server change in the protocol.
4. Server-side work when that happens (not implemented in v1.0): allow several active channels, per-channel validator profile (`validator_profile` is already recorded, today only `happybird-2.5.0`), per-channel manifest/snapshots/history, a field allowlist per channel so unsupported fields are never sent to an older channel. Item compatibility metadata (`minimum_game_version` per entry) is already emitted.

## Rules this server enforces now

Existing 2.5.0 clients keep working (the item path scheme, manifest schema and signing format are the game's own); published files are never deleted; item versions only increase; rollbacks publish higher versions.
