#!/usr/bin/env bash
# Collect what run.sh left behind into one graph.
# Usage: collect.sh <folder for the results> <graph.json>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=$(cd "$1" && pwd)
graph=$(realpath "$2")
kept=http://localhost:4480/storage/v1/b/dbt-results/o

mkdir -p "$out/runs" "$out/dbt" && chmod 777 "$out/dbt"
curl -sf "$kept" | python3 -c 'import json, sys; [print(o["name"]) for o in json.load(sys.stdin)["items"]]' |
  grep run_results.json | while read -r name; do
  curl -sf -o "$out/runs/${name//\//.}" "$kept/${name//\//%2F}?alt=media"
done
# The catalog and the freshness of the sources, as the warehouse is now. Freshness exits 1 when a source is late.
docker run --rm --network pplk8s -v "$out/dbt:/out" --entrypoint sh localhost:5001/dbt-kept:pipeops -c '
  dbt --quiet docs generate; dbt --quiet source freshness; cp target/manifest.json target/catalog.json target/sources.json /out/'

# Kept only when pplk8s runs with its tracing on, and when somebody watched the pods.
more=()
[ -f "$out/spans.jsonl" ] && more+=(--otel "$out/spans.jsonl")
[ -f "$out/pods.json" ] && more+=(--pods "$out/pods.json" "$out/events.json")

# Kept by versions.sh, which knows the clone.
[ -f "$out/github.json" ] && more+=(--repo "${PPLK8S:-$HOME/pplk8s}" --github "$out/github.json" --versions "$out/versions")

cd "$here/../../collector"
AIRFLOW_USERNAME=${AIRFLOW_USERNAME:-admin} AIRFLOW_PASSWORD=${AIRFLOW_PASSWORD:-admin} \
  uv run pipeops airflow http://localhost:8080 --out "$out/airflow.json"
uv run pipeops collect --platform pplk8s --dbt "$out/dbt" --runs "$out"/runs/*.json \
  --events "$out/openlineage.ndjson" --airflow "$out/airflow.json" "${more[@]}" --config "$here/pipeops.yml" --out "$graph"
