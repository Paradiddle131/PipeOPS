#!/usr/bin/env bash
# Put the file on the pull request, always in the same comment. Without the file nothing breaks: a comment
# that is there says so, and none is made.
# Usage: comment.sh <file>, with GH_TOKEN, GITHUB_REPOSITORY, NUMBER and HEAD.
set -euo pipefail
mark='<!-- pipeops breaks -->'
api=repos/$GITHUB_REPOSITORY/issues

known=$(gh api --paginate "$api/$NUMBER/comments?per_page=100" --jq \
  ".[] | select(.user.type == \"Bot\" and (.body | startswith(\"$mark\"))) | .id" | head -n 1)
if [ -f "$1" ]; then
  text=$(cat "$1")
elif [ -n "$known" ]; then
  text='Nothing breaks any more that is known.'
else
  exit 0
fi
body="$mark
$text

<sub>As of ${HEAD:0:7}, by PipeOPS</sub>"

if [ -n "$known" ]; then
  gh api -X PATCH "$api/comments/$known" -f body="$body" --silent
elif ! gh api -X POST "$api/$NUMBER/comments" -f body="$body" --silent; then
  # GitHub lets no workflow write for a pull request from a fork.
  echo "::warning::Could not comment. What breaks is in the summary of this run. Does the job have 'pull-requests: write'?"
fi
