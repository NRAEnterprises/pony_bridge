#!/usr/bin/env bash
set -Eeuo pipefail

# Create a GitHub pull request for the current feature branch.
#
# Optional environment variables:
#   BASE_BRANCH     Target branch. Defaults to main.
#   PR_TITLE        Pull request title.
#   PR_BODY_FILE    Markdown body file. Defaults to PR_DESCRIPTION_TEMPLATE.md.
#   REMOTE          Git remote. Defaults to origin.

BASE_BRANCH="${BASE_BRANCH:-main}"
PR_TITLE="${PR_TITLE:-Expand OpenSSL frontend coverage and resolve Pyright errors}"
PR_BODY_FILE="${PR_BODY_FILE:-PR_DESCRIPTION_TEMPLATE.md}"
REMOTE="${REMOTE:-origin}"

repo_root="$(git rev-parse --show-toplevel)"
cd "$repo_root"

if ! command -v gh >/dev/null 2>&1; then
    echo "error: GitHub CLI (gh) is not installed or not on PATH" >&2
    exit 1
fi

if ! git diff --quiet || ! git diff --cached --quiet; then
    echo "error: working tree or index has uncommitted changes" >&2
    git status --short >&2
    exit 1
fi

branch="$(git branch --show-current)"
if [[ -z "$branch" ]]; then
    echo "error: HEAD is detached; check out the feature branch first" >&2
    exit 1
fi
if [[ "$branch" == "$BASE_BRANCH" || "$branch" == "main" || "$branch" == "master" ]]; then
    echo "error: refusing to create a pull request from protected branch '$branch'" >&2
    exit 1
fi

if [[ ! -f "$PR_BODY_FILE" ]]; then
    echo "error: pull request body file not found: $PR_BODY_FILE" >&2
    exit 1
fi

if ! git remote get-url "$REMOTE" >/dev/null 2>&1; then
    echo "error: git remote not found: $REMOTE" >&2
    exit 1
fi

if ! gh auth status >/dev/null 2>&1; then
    echo "error: GitHub CLI is not authenticated" >&2
    echo "run 'gh auth login' interactively, then rerun this script" >&2
    exit 1
fi

existing_prs="$(gh pr list --head "$branch" --base "$BASE_BRANCH" --state open --json number --jq 'length')"
if [[ "$existing_prs" != "0" ]]; then
    echo "error: an open pull request already exists for '$branch' -> '$BASE_BRANCH'" >&2
    gh pr list --head "$branch" --base "$BASE_BRANCH" --state open --json number,title,url \
        --template '{{range .}}#{{.number}} {{.title}} {{.url}}{{"\\n"}}{{end}}'
    exit 1
fi

echo "Pushing '$branch' to '$REMOTE'..."
git push --set-upstream "$REMOTE" "$branch"

echo "Creating pull request '$branch' -> '$BASE_BRANCH'..."
gh pr create \
    --base "$BASE_BRANCH" \
    --head "$branch" \
    --title "$PR_TITLE" \
    --body-file "$PR_BODY_FILE"
