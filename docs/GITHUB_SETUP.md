# GitHub setup

## Repository

**Push with Git, not with the web "Add files via upload"**: the uploader silently drops dotfiles and dot-folders, so `.github/workflows`, `.gitignore`, `.env.example` and `.gitkeep` files never arrive and no workflow exists on GitHub. After pushing, check that `.github/workflows` is visible in the repository.

Private or public, free plan is enough. Push the contents of this folder (the folder itself is the repository root). Default branch `main`.

## Actions permissions

Settings -> Actions -> General -> *Workflow permissions*: **Read and write permissions** (the publish workflow commits generated files and the reports branch). If `main` is protected, allow `github-actions[bot]` to bypass the "pull request required" rule, otherwise the commit step fails (the run then shows red; nothing is deployed).

## Variables and secrets (Settings -> Secrets and variables -> Actions)

| Name | Kind | Purpose |
|---|---|---|
| `SITE_URL` | variable | live URL for deployment verification; if absent the *Verify deployment* step fails and the release is recorded as `unverified` |
| `CONTENT_SIGNING_KEY` | secret | Ed25519 private key PEM, only if signing is enabled |

## Token for the dashboard (stored in **Netlify**, not here)

Settings -> Developer settings -> Fine-grained tokens -> *Generate*: Resource owner = you/org, **Only select repositories** = this repo, expiry <= 1 year. Repository permissions: **Actions: Read and write**, **Contents: Read-only**, **Metadata: Read-only**. Nothing else. The token can start workflows and read files but cannot push code or change settings. Put it in Netlify as `GITHUB_TOKEN`.

## Branches

`main`: source + generated output. `reports`: orphan branch rewritten by the workflows (JSON + previews for the dashboard); do not edit it. Optional: protect `main` and require the `CI` check.

## Free-tier notes

Public repositories have free Actions minutes; private ones have a monthly allowance. Runs are triggered by explicit dispatch, content pushes (validate only) and CI on pushes/PRs.
