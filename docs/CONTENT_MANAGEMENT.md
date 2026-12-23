# Content management

Content is edited in GitHub; the dashboard inspects, previews, validates and publishes it. There is no in-browser file editor on purpose.

## Everyday tasks

| Task | How |
|---|---|
| Add a skin | Add `content/items/birds/<id>.json` (or `pipes/`) in a branch/PR or directly on `main`. `validate.yml` runs and the dashboard shows it as **new** with a preview. |
| Keep it unpublished | Put it in `content/drafts/{birds,pipes}/`. Drafts are validated and previewed (admin only) but never published. Move the file to `content/items/...` to publish. |
| Change a skin | Edit the file. Status becomes **modified**; publishing bumps its item version so players receive it. |
| Withdraw a skin | Add its id to `content/metadata/disabled.json` (`{"disabled": ["bird_x"]}`) or delete the file. The manifest entry becomes `enabled:false`; players who own it keep it, others lose it from the shop. The old file stays hosted. |
| Re-publish a withdrawn skin | Remove the id from `disabled.json` (keep the file in `content/items`). |

## Statuses shown in the dashboard

`published` (in the live manifest with the same SHA-256), `new` (valid, not yet in the manifest), `modified` (differs from the live file), `draft`, `withdrawn`, `invalid`. Statuses reflect the last validation run; a banner appears when `content/` changed since.

## Validation report

`scripts/validate_content.py` (or the **Validate content** step) reports per file: valid/invalid with the game's exact reason, duplicate ids (also across drafts), stray files (wrong extension, nested folder, symlink, executable extensions), oversize, invalid JSON, schema errors, built-in id collisions. "Incorrect hash" and "missing file" checks apply to the *generated* output (`scripts/verify_content.py`). "Unsupported formats": anything other than `.json`. There are no binary assets in v2.5.0, so there are no unreferenced/missing asset files in the usual sense; `unreferenced_files` lists items not yet in the manifest and `missing_files` lists enabled manifest entries without a file.

## Previews

`scripts/render_previews.py` renders, with the game's own code, a card (bird: 3 wing frames on the day sky; pipe: day and night sprite) and the exact Shop icon. Pixel equality with the Shop icon is tested against the real game, including the `black` and `ghost` base birds. Limits: the card is a faithful rendering of the skins, not a screenshot of the Shop screen (fonts, layout and animation are not reproduced); previews are generated in CI/locally and need pygame.

## Command line

```
python scripts/validate_content.py
python scripts/build_manifest.py            # dry run: what would the next release contain
python scripts/release_tools.py publish     # normally run by the workflow
python scripts/verify_content.py --dir public/content
```
