# Rollback guide

## Principle

A rollback never deletes or edits history. It restores the files of an earlier release into `content/` and publishes them as a **new release** (`type: rollback`, `rollback_of: rNNNN`) through the normal pipeline, because the game ignores any item whose `version` is lower than the installed one. Restored items therefore get a version higher than anything published before, with the old bytes.

## From the dashboard

Releases tab -> *Roll back to this* -> confirm. The Publish tab then follows the run: **Verify rollback target**, **Generate manifest...**, **Commit**, **Verify deployment**.

## Checks before anything changes (`release_tools.py rollback --to rNNNN --check-only`)

Release exists and is not already current; its snapshot manifest matches the recorded SHA-256; the game's parser accepts it; its `minimum_game_version` is supported by the channel; every referenced enabled item file still exists in the snapshot, matches size and SHA-256 and passes the current validator. Any problem aborts with the list; nothing is modified.

## What changes

* Items in the old release: their old bytes return to `content/items/...`; disabled ones stay disabled.
* Items that did not exist then: moved to `content/drafts/` and withdrawn in the manifest (owned copies stay with players; files stay hosted).
* `content/metadata/disabled.json` is set to the old state.
* If the publish step fails, the source tree is restored automatically.

## Undo a rollback

Roll back to the release you left (it is still in the history): `rollback --to r0004`. Each step is its own release.

## CLI

```
python scripts/release_tools.py rollback --to r0002 --check-only
python scripts/release_tools.py rollback --to r0002
python scripts/release_tools.py list
```

Limit: a rollback cannot restore a release whose snapshot is missing (for example `releases/` was deleted); keep `releases/` in git.
