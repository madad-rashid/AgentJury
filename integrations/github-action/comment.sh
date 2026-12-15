#!/usr/bin/env bash
# Post the verdict as one pull request comment, updating the previous one.
set -uo pipefail

marker='<!-- agentjury-verdict -->'
existing=$(gh api "repos/$REPO/issues/$PR_NUMBER/comments?per_page=100" \
  --jq "[.[] | select(.user.type == \"Bot\" and (.body | startswith(\"$marker\")))] | last | .id // empty" 2>/dev/null)

if [ -n "$existing" ]; then
  gh api -X PATCH "repos/$REPO/issues/comments/$existing" -F body=@"$COMMENT_FILE" --silent \
    || echo "::warning::Could not update the AgentJury comment."
else
  gh api -X POST "repos/$REPO/issues/$PR_NUMBER/comments" -F body=@"$COMMENT_FILE" --silent \
    || echo "::warning::Could not post the AgentJury comment. The job needs pull-requests: write."
fi
