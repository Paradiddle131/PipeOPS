#!/usr/bin/env bash
# Run pplk8s's own DAGs, with their lineage and dbt results kept for PipeOPS.
# Needs pplk8s up first, from its checkout: make cluster-up services-up workloads-up
# Usage: run.sh <pplk8s checkout> <folder for the results>
#
# pplk8s's Airflow image runs as one container beside the cluster, not through its Helm chart, so it fits 4 CPUs.
# DAGs, extraction service, dbt pods and file events are pplk8s's own, and its checkout is not changed.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$1" && pwd)
mkdir -p "$2" && out=$(cd "$2" && pwd)
chmod 777 "$out" # Airflow writes here as another user
gcs=http://localhost:4480
cd "$repo"
image() { make -s "print-$1"; }

echo "dbt image that keeps its results"
dbt=localhost:5001/dbt-kept:pipeops
docker build -q --build-arg DBT_IMAGE="$(image DBT_IMAGE)" -t "$dbt" -f "$here/dbt.Dockerfile" "$here" && docker push -q "$dbt"
curl -s -o /dev/null -H 'Content-Type: application/json' -d '{"name":"dbt-results"}' "$gcs/storage/v1/b?project=pplk8s"

echo "Airflow"
k() { kubectl --context kind-pplk8s "$@"; }
kind get kubeconfig --internal --name pplk8s >"$out/kubeconfig" && chmod 644 "$out/kubeconfig"
k create namespace airflow --dry-run=client -o yaml | k apply -f - >/dev/null
k -n airflow create service externalname airflow-api-server --external-name pplk8s-airflow --dry-run=client -o yaml | k apply -f - >/dev/null
k -n workloads get service el-factory-outside >/dev/null 2>&1 || k -n workloads expose deployment el-factory \
  --name el-factory-outside --type NodePort --port 8080 --overrides '{"spec":{"ports":[{"port":8080,"nodePort":30090}]}}' >/dev/null
docker rm -f pplk8s-airflow >/dev/null 2>&1 || true
docker run -d --name pplk8s-airflow --network pplk8s -p 127.0.0.1:8080:8080 \
  -v "$repo/airflow/dags:/opt/airflow/dags:ro" -v "$out:/lineage" -v "$out/kubeconfig:/home/airflow/.kube/config:ro" \
  -e AIRFLOW__DATABASE__SQL_ALCHEMY_CONN=postgresql+psycopg2://airflow:airflow@metadata-db:5432/airflow \
  -e AIRFLOW__CORE__AUTH_MANAGER=airflow.providers.fab.auth_manager.fab_auth_manager.FabAuthManager \
  -e AIRFLOW__CORE__EXECUTOR=LocalExecutor -e AIRFLOW__CORE__PARALLELISM=8 -e AIRFLOW__CORE__LOAD_EXAMPLES=False \
  -e AIRFLOW__CORE__EXECUTION_API_SERVER_URL=http://localhost:8080/execution/ \
  -e AIRFLOW__CORE__FERNET_KEY="$(openssl rand -base64 32 | tr '+/' '-_')" \
  -e AIRFLOW__API_AUTH__JWT_SECRET="$(openssl rand -hex 32)" -e AIRFLOW__API__SECRET_KEY="$(openssl rand -hex 32)" \
  -e AIRFLOW__OPENLINEAGE__NAMESPACE=pplk8s \
  -e AIRFLOW__OPENLINEAGE__TRANSPORT='{"type":"file","log_file_path":"/lineage/openlineage.ndjson","append":true}' \
  -e AIRFLOW_VAR_DBT_IMAGE="$dbt" -e PUBSUB_EMULATOR_HOST=pubsub:8085 -e STORAGE_EMULATOR_HOST=http://gcs:4443 \
  -e AIRFLOW_CONN_EL_FACTORY=http://pplk8s-worker:30090 \
  -e AIRFLOW_CONN_WAREHOUSE=postgresql://warehouse:warehouse@warehouse:5432/warehouse \
  -e AIRFLOW_CONN_PUBSUB_EMULATOR='{"conn_type":"google_cloud_platform","extra":{"project":"pplk8s","is_anonymous":true}}' \
  -e AIRFLOW_CONN_GCS_LOGS='{"conn_type":"google_cloud_platform","extra":{"project":"pplk8s","is_anonymous":true}}' \
  -e ADAPTER_PASSWORD="$(platform/helm/airflow/api-identity.sh)" "$(image AIRFLOW_IMAGE)" bash -c '
    airflow db migrate
    user() { airflow users create --username "$1" --password "$2" --role "$3" --email "$1@example.com" --firstname "$1" --lastname lab; }
    user admin admin Admin
    user event-adapter "$ADAPTER_PASSWORD" User
    airflow pools set el_factory 7 "EL Factory concurrency"
    airflow scheduler & airflow dag-processor & airflow triggerer & exec airflow api-server' >/dev/null
until curl -sf -o /dev/null localhost:8080/api/v2/monitor/health; do sleep 3; done

echo "today and the two days before"
airflow() { docker exec pplk8s-airflow airflow "$@" 2>/dev/null; }
until airflow dags details finance_daily >/dev/null; do sleep 3; done
day() { date -u -d "$1 days ago" +%F; }
airflow dags unpause returns_file_arrival >/dev/null
airflow dags unpause finance_daily >/dev/null
for pipeline in sales marketing customer_actions partner_outreach recruitment call_transcripts; do
  airflow backfill create --dag-id "${pipeline}_elt" --from-date "$(day 2)" --to-date "$(day 1)" --max-active-runs 1 >/dev/null
  airflow dags unpause "${pipeline}_elt" >/dev/null
done

echo "one partner file for each day whose orders have landed"
sql() { docker compose -f platform/compose/compose.yaml exec -T warehouse psql -U warehouse -d warehouse -At -c "$1"; }
for ago in 1 2 3; do
  date=$(day "$ago")
  until [ "$(sql "select count(*) from ds_source.synthetic_orders where order_ts::date = '$date'" 2>/dev/null || echo 0)" -gt 0 ]; do sleep 10; done
  sql "select json_build_object('return_id', 'R-' || order_id, 'order_id', order_id, 'returned_at', order_ts,
         'amount', amount::text, 'reason', 'damaged')
       from (select distinct on (order_id) * from ds_source.synthetic_orders
             where order_ts::date = '$date' and status <> 'cancelled' order by order_id) o
       where hashtext(order_id) % 6 = 0" |
    curl -sf -o /dev/null --data-binary @- -H 'Content-Type: application/x-ndjson' \
      "$gcs/upload/storage/v1/b/landing/o?uploadType=media&name=returns%2F$date.jsonl"
done
echo "running; follow it on http://localhost:8080 (admin/admin), then run collect.sh"
