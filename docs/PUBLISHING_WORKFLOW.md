# Publishing workflow

`publish.yml` (GitHub Actions, `workflow_dispatch`) - the only way content reaches the live manifest. Started from the dashboard (Publish tab) or the Actions tab. Concurrency group `publish`: one run at a time.

| Job / step (names are used by the dashboard) | What it does | Stops the pipeline when |
|---|---|---|
| Check inputs | Allowlisted action, version and release id formats (inputs are passed through environment variables, never interpolated into shell) | malformed |
| Run tests | vendor integrity + Python unit tests | any failure |
| Validate content | the game's validator over `content/items` | any publishable file invalid, duplicate id, stray file |
| Check rollback (rollback only) | snapshot exists, hashes match, old manifest parses, items validate, compatible | any problem |
| Publish release | builder -> manifest -> Ed25519 signature (signing is enabled in `config/server.json` and requires the `CONTENT_SIGNING_KEY` secret) -> verification of the generated folder -> snapshot -> `releases/history.json` | validation/signing/verification error: **nothing is written** (output is built beside the live folder and swapped in only after verification) |
| Commit and push release | commits `public/`, `releases/`, `content/` to `main` | push rejected |
| Update reports branch | refreshes the dashboard data | - |
| `deploy-check`: Wait for Netlify and verify live content | polls `SITE_URL/content/` (up to 15 min) until the manifest hash equals the release, then verifies every item and the signature | timeout, mismatch, `SITE_URL` not set |
| Record deployment result | writes `verified`, `failed` or `unverified` into history and commits it | always runs |

"No changes" is reported as `UNCHANGED` and creates no release.

## What the dashboard shows

It reads the **run and its steps from GitHub** and displays them as passed / failed / running / skipped. A dispatch only answers `202 queued`; the UI says "not a result" until the run completes. A run whose deployment check failed is shown red even though the release commit exists, and the release's deployment status stays `failed`/`unverified`. The Content tab shows the manifest currently committed on `main` (entries + raw JSON); Overview -> **Verify live site now** calls the read-only `/api/admin/verify` function to re-check the live manifest hash, its Ed25519 signature and every enabled item against the current release.

## Free-tier budget

A publish run takes roughly 1-3 minutes of Actions time (pip install + tests + pygame previews) plus up to 15 minutes polling only when Netlify is slow. Netlify serves static files (no function calls for players); functions run only for admin use.
