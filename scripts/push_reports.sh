#!/usr/bin/env bash
# Publishes the admin dashboard's data to the orphan branch "reports" (JSON + previews, nothing else).
# The reports branch is regenerated from scratch every time; it holds no secrets and is not used by the game or the public site.
set -euo pipefail
: "${GITHUB_TOKEN:?}" "${GITHUB_REPOSITORY:?}"
tmp="$(mktemp -d)"
cp reports/catalog_full.json reports/validation.json reports/history.json "$tmp"/
mkdir -p "$tmp/previews"
cp public/previews/*.png "$tmp/previews/" 2>/dev/null || true
cp reports/previews/*.png "$tmp/previews/" 2>/dev/null || true
python3 - "$tmp/meta.json" <<'PY'
import json, os, subprocess, sys, datetime
head = subprocess.run(['git', 'log', '-1', '--format=%H', '--', 'content'], capture_output=True, text=True).stdout.strip()
json.dump({'content_commit': head, 'source_sha': os.environ.get('GITHUB_SHA', ''), 'run_id': os.environ.get('GITHUB_RUN_ID', ''),
           'generated_at': datetime.datetime.now(datetime.timezone.utc).isoformat()}, open(sys.argv[1], 'w'), indent=2)
PY
cd "$tmp"
git init -q -b reports
git config user.name "content-server-bot"
git config user.email "content-server-bot@users.noreply.github.com"
git add -A
git commit -q -m "reports for ${GITHUB_SHA:-local}"
auth="$(printf 'x-access-token:%s' "$GITHUB_TOKEN" | base64 -w0)"
remote="${REPORTS_REMOTE:-https://github.com/${GITHUB_REPOSITORY}.git}"   # REPORTS_REMOTE only for local tests
git -c "http.extraheader=AUTHORIZATION: basic ${auth}" push -q -f "$remote" reports
echo "reports branch updated"
