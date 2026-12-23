#!/usr/bin/env bash
# Compile the dbt project before and after a pull request, and write what that breaks.
# Usage: compare.sh <folder for the results>, in a clone, with BASE and HEAD. DBT, COMPILE, CONFIG and
# AUDIENCE are the inputs of action.yml.
set -euo pipefail
out=$1
repo=$(git rev-parse --show-toplevel)
collector=$(cd "$(dirname "$0")/../collector" && pwd)
rm -rf "$out" && mkdir -p "$out"

if [ "$(git rev-parse --is-shallow-repository)" = true ]; then git fetch -q --unshallow origin; fi
git cat-file -e "$BASE" 2>/dev/null || git fetch -q origin "$BASE"
git cat-file -e "$HEAD" 2>/dev/null || git fetch -q origin "$HEAD"
start=$(git merge-base "$BASE" "$HEAD")

trap 'git worktree remove --force "$out/before" 2>/dev/null; git worktree remove --force "$out/after" 2>/dev/null' EXIT
git worktree add -q --detach "$out/before" "$start"
git worktree add -q --detach "$out/after" "$HEAD"
for needed in "${DBT:-.}/dbt_project.yml" ${CONFIG:+"$CONFIG"}; do
  if [ ! -f "$out/before/$needed" ]; then
    echo "$needed is not on the base branch yet, so there is nothing to compare."
    exit 0
  fi
done

compile() (
  cd "$out/$1/${DBT:-.}"
  if [ -f packages.yml ] || [ -f dependencies.yml ]; then dbt --quiet deps; fi
  DBT_TARGET_PATH=target bash -c "${COMPILE:-dbt compile}"
)
compile before >"$out/before.log" 2>&1 & first=$!
compile after >"$out/after.log" 2>&1 & second=$!
for side in "$first before" "$second after"; do
  if ! wait "${side% *}"; then
    echo "::error::The dbt project does not compile ${side#* } the change"
    cat "$out/${side#* }.log"
    exit 1
  fi
done

uv run --project "$collector" --no-dev --locked --quiet pipeops breaks \
  --before "$out/before/${DBT:-.}/target" --after "$out/after/${DBT:-.}/target" \
  --base "$start" --head "$HEAD" --repo "$repo" ${CONFIG:+--config "$out/before/$CONFIG"} \
  --audience "${AUDIENCE:-public}" --out "$out/comment.md" | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
