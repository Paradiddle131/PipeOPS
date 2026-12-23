#!/usr/bin/env bash
# Opens the live canvas of a running pplk8s. It only reads: nothing in the checkout, cluster or warehouse changes.
# Usage: live.sh [pplk8s checkout] [more for `pipeops live`, such as --tell https://...]. PORT=8000 by default.
set -euo pipefail
here=$(cd "$(dirname "$0")/../.." && pwd)
stop() { echo "✗ $*" >&2 && exit 1; }
has() { echo "✓ $*"; }
lacks() { echo "✗ $1" && echo "  $2"; }

if [ $# -gt 0 ] && [[ $1 != -* ]]; then
  lab=$1 && shift
else
  for lab in "$here/../pplk8s" ~/pplk8s; do [ -d "$lab/dbt" ] && break; done
fi
[ -f "$lab/dbt/dbt_project.yml" ] || stop "No pplk8s in $lab. Say where it is: $0 <checkout>"
lab=$(cd "$lab" && pwd)
port=${PORT:-8000}
missing=()
for tool in uv node npm curl jq kubectl git; do
  # WSL also finds what is installed in Windows, and that can't work in the folders of WSL.
  case $(command -v $tool) in "" | /mnt/?/*) missing+=("$tool") ;; esac
done
[ ${#missing[@]} = 0 ] || stop "Not installed${WSL_DISTRO_NAME:+ in WSL}: ${missing[*]}"
node -e 'process.exit(parseInt(process.versions.node) < 22 ? 1 : 0)' || stop "The canvas needs Node 22, and this is $(node -v)"
open() { (exec 3<>"/dev/tcp/localhost/$1") 2>/dev/null; }
! open "$port" || stop "Something else runs on port $port. Take another: PORT=8001 $0"

kept=$here/.pipeops/pplk8s
results=$kept/results
rm -rf "$kept"/version.* # What a stop left half done.
mkdir -p "$results" "$kept/target" "$kept/versions"
end() { for child in $(pgrep -P "$1"); do end "$child"; done; kill "$1" 2>/dev/null || true; }
tidy() { for job in $(jobs -p); do end "$job"; done; }
trap tidy EXIT
# Starts it again when the cluster comes back.
keep() { while true; do "$@" </dev/null 2>/dev/null || true; sleep 5; done; }
k() { kubectl --context kind-pplk8s "$@"; }

if [ ! -f "$here/web/dist/index.html" ] || [ -n "$(find "$here/web/src" "$here/web/package-lock.json" -newer "$here/web/dist/index.html" -print -quit)" ]; then
  echo "… Building the canvas, once"
  (cd "$here/web" && npm ci --silent && npm run build) >"$kept/web.log" 2>&1 || stop "It did not build: $kept/web.log"
fi

more=() warehouse= url=postgresql://warehouse:warehouse@localhost:5433/warehouse
if open 5433; then
  warehouse=1
  has "Warehouse"
  more+=(--warehouse "$url")
else
  lacks "Warehouse: nothing on localhost:5433" "For columns and looking up numbers: \`make services-up\` in pplk8s, then this again."
fi

echo "… Reading the dbt project"
export DBT_HOST=localhost DBT_PORT=5433 DBT_PROFILES_DIR=. DBT_SEND_ANONYMOUS_USAGE_STATS=False
export PGOPTIONS="-c default_transaction_read_only=on"
: >"$kept/dbt.log"
dbt() { uvx --with-requirements "$lab/dbt/requirements-postgres.txt" --from dbt-core dbt "$@" >>"$kept/dbt.log" 2>&1; }
# In a copy, and the canvas gets the files only when all are there.
project() (
  : >"$kept/dbt.log"
  rm -rf "$kept/dbt" && cp -R "$lab/dbt" "$kept/dbt" && cd "$kept/dbt" && rm -rf target && dbt deps && dbt parse || exit 1
  if open 5433; then
    dbt source freshness || true # It fails when a source is late.
    "$here/collector/.venv/bin/pipeops" grants "$url" --out "$kept/grants.json" >>"$kept/dbt.log" 2>&1 || true
    dbt docs generate || lacks "dbt could not describe every table" "The canvas may miss columns: $kept/dbt.log"
  fi
  for file in sources catalog manifest; do [ ! -f target/$file.json ] || mv target/$file.json "$kept/target/"; done
)
# What the project looks like: its files, the columns in the warehouse, and the hour, because sources get late.
looks() {
  (cd "$lab/dbt" && find . \( -name target -o -name dbt_packages -o -name logs \) -prune -o -type f -exec cksum {} + | sort)
  ! open 5433 || "$here/collector/.venv/bin/python" - 2>/dev/null <<'SQL' || return 1
import psycopg
with psycopg.connect("postgresql://warehouse:warehouse@localhost:5433/warehouse", connect_timeout=5) as ask:
    print(ask.execute("""select md5(string_agg(concat_ws('.', table_schema, table_name, column_name, data_type), ',' order by
        table_schema, table_name, ordinal_position)) from information_schema.columns where table_name not like '%\\_\\_dbt\\_%'""").fetchone())
SQL
  date +%H
}
again() {
  local now
  [ -z "$warehouse" ] || open 5433 || return 0
  now=$(looks) && [ "$now" != "$seen" ] || return 0
  seen=$now
  project || lacks "dbt cannot read the project as it is now" "The canvas keeps the last one: $kept/dbt.log"
}
# With the newest versions compiled, a change says which columns it takes away and who reads them.
versions() {
  local refs version commit folder work
  refs=$(git -C "$lab" show-ref)
  [ "$refs" != "${had:-}" ] && open 5433 || return 0
  had=$refs
  "$here/collector/.venv/bin/pipeops" versions --dbt "$kept/target" --repo "$lab" | sed -n '1,10p' |
    while read -r version commit folder; do
      [ ! -d "$kept/versions/$version" ] || continue
      work=$(mktemp -d "$kept/version.XXXX")
      git -C "$lab" archive "$commit" "$folder" | tar -x -C "$work"
      (cd "$work/$folder" && dbt deps && dbt compile) || true
      mkdir "$work/done" && mv "$work/$folder/target/manifest.json" "$work/done/" 2>/dev/null || true
      mv "$work/done" "$kept/versions/$version" && rm -rf "$work"
    done
  # shellcheck disable=SC2012 # The names are hashes.
  ls -t "$kept/versions" | tail -n +51 | while read -r version; do rm -rf "$kept/versions/$version"; done
}
uv sync --quiet --project "$here/collector" --extra postgres
seen=$(looks)
project || stop "dbt cannot read it: $kept/dbt.log"
[ ! -s "$kept/grants.json" ] || more+=(--grants "$kept/grants.json")

airflow=http://localhost:8080
answers() { curl -sf -m 5 -o /dev/null "$airflow/api/v2/monitor/health"; }
if ! answers; then
  airflow=http://localhost:18080
  keep k -n airflow port-forward svc/airflow-api-server 18080:8080 >/dev/null &
  for _ in 1 2 3 4 5 6 7 8 9 10; do answers && break; sleep 1; done
fi
if answers; then has "Airflow"; else lacks "Airflow does not answer" "\`make airflow-up\` in pplk8s starts it. The canvas picks it up by itself."; fi

if k get nodes --request-timeout 5s >/dev/null 2>&1; then
  has "Kubernetes"
else
  lacks "Kubernetes: no cluster kind-pplk8s" "\`make cluster-up\` in pplk8s starts it."
fi
# One line for each, with what the canvas needs. Whole they are megabytes a night, and hold settings.
slim='.object | if .kind == "Pod" then
  {kind, metadata: (.metadata | {name, namespace, labels, creationTimestamp, deletionTimestamp}),
   spec: (.spec | {nodeName, containers: [.containers[] | {name, image}]}), status}
  else {kind, metadata: {creationTimestamp: .metadata.creationTimestamp}, involvedObject, reason, message, eventTime, firstTimestamp, lastTimestamp} end'
watch() { k get "$1" -A -w --output-watch-events -o json | jq -c --unbuffered "$slim"; }
for what in pods events; do keep watch $what >>"$kept/$what.jsonl" & done

# pplk8s keeps these only when it runs with tracing.
fetch() {
  local from=http://localhost:4480/storage/v1/b/dbt-results/o name to
  curl -sf -m 20 "$from?maxResults=100000" 2>/dev/null | jq -r '.items[]?.name | select(endswith("run_results.json"))' |
    while read -r name; do
      to=$results/${name//\//.}
      [ -f "$to" ] || { curl -sfR -o "$to.part" "$from/${name//\//%2F}?alt=media" && mv "$to.part" "$to"; }
    done
}
fetch || true
keep fetch &
spans=$lab/platform/tracing/spans/spans.jsonl
if [ -s "$spans" ] || [ -n "$(ls "$results")" ]; then
  has "Traces and dbt's results"
else
  lacks "No traces, and no results of dbt" "\`make tracing-up\` in pplk8s keeps them, for tests, rows, requests and queries. Airflow says the rest."
fi

if why=$(git -C "$lab" rev-parse HEAD 2>&1 >/dev/null); then
  more+=(--repo "$lab" --versions "$kept/versions")
  while true; do versions && sleep 15; done &
else
  lacks "No history of changes" "$why"
fi
while sleep 15; do again; done &

export AIRFLOW_USERNAME=${AIRFLOW_USERNAME:-admin} AIRFLOW_PASSWORD=${AIRFLOW_PASSWORD:-admin}
export PIPEOPS_LOG=${PIPEOPS_LOG:-$kept/log.jsonl}
echo "… Reading the runs. Ctrl+C stops it."
cd "$here/collector"
uv run --quiet --extra postgres pipeops live --platform pplk8s --serve "$port" --dbt "$kept/target" --runs "$results/*.json" \
  --airflow "$airflow" --otel "$spans" --pods "$kept/pods.json*" "$kept/events.json*" \
  --config "$here/examples/pplk8s/pipeops.yml" --state "$kept/state" --out "$kept/pplk8s.json" "${more[@]}" "$@"
