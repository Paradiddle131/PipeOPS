#!/usr/bin/env bash
# Compile every version of pplk8s's dbt project that a change needs, so changes can be told apart by column.
# Usage: versions.sh <pplk8s clone> <folder for the results>, after collect.sh and with the warehouse up.
# dbt and its Postgres adapter must be installed, and DBT_HOST, DBT_PORT and PGPASSWORD set.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
export repo=$(cd "$1" && pwd) out=$(cd "$2" && pwd) DBT_PROFILES_DIR=.
mkdir -p "$out/versions"
cd "$here/../../collector"
uv run pipeops github "$(git -C "$repo" remote get-url origin | sed -E 's#.*github.com[:/]##; s#\.git$##')" --out "$out/github.json"
# The heads of open pull requests are not in a normal clone.
git -C "$repo" fetch -q origin '+refs/pull/*/head:refs/pull/*/head'

compile() {
  work=$(mktemp -d)
  git -C "$repo" archive "$2" "$3" | tar -x -C "$work"
  (cd "$work/$3" && dbt --quiet deps && dbt --quiet compile) >"$out/versions/$1.log" &&
    mkdir -p "$out/versions/$1" && mv "$work/$3/target/manifest.json" "$out/versions/$1/" || echo "$2 does not compile"
  rm -rf "$work"
}
export -f compile
uv run pipeops versions --dbt "$out/dbt" --repo "$repo" --github "$out/github.json" --versions "$out/versions" |
  xargs -P 4 -L 1 bash -c 'compile "$@"' _
