#!/usr/bin/env bash
# Non-interactive push: set GITHUB_TOKEN or GH_TOKEN to a PAT with "repo" scope.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
TOKEN="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
if [[ -z "$TOKEN" ]]; then
  echo "Set GITHUB_TOKEN or GH_TOKEN (fine-scoped or classic PAT with repo access), then run again." >&2
  exit 1
fi
REMOTE_URL="$(git remote get-url origin)"
# PAT in URL (GitHub): x-access-token as user. Do not echo TOKEN.
case "$REMOTE_URL" in
  https://github.com/*/*.git)
    path="${REMOTE_URL#https://github.com/}"
    git push "https://x-access-token:${TOKEN}@github.com/${path}" HEAD:main
    ;;
  *)
    echo "Remote origin must be https://github.com/OWNER/REPO.git (got: $REMOTE_URL)" >&2
    exit 1
    ;;
esac
echo "Push OK."
