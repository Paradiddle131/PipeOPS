# More sources

Each option goes behind `pipeops live` or `pipeops collect`, which makes the map once. Run commands in `collector/`.

| Source | First | Then | What it adds |
| --- | --- | --- | --- |
| dbt, while it runs | `dbt --log-format-file json build` | nothing | live results |
| GitHub Actions | `uv run pipeops actions owner/name` | `--actions actions.json` | builds and loads |
| Pull requests | `uv run pipeops github owner/name` | `--github github.json --repo …` | what an open one would change |
| BigQuery | `uv run pipeops bigquery --help` | `--queries queries.json` | who reads what |
| Kubernetes | `kubectl get pods -w -o json > pods.json`, the same for `events` | `--pods pods.json events.json` | why a pod waits or died |
| OpenTelemetry | a collector that writes JSON lines | `--otel spans.jsonl` | requests, queries |
| Delivered files | `gcloud storage ls -r --json`, `aws` or `rclone lsjson -R` | `--files list.json` | whether they arrived |
| Superset, Tableau, Fivetran | [`datahub ingest`](https://docs.datahub.com/integrations) with a `file` sink | `--datahub out.json` | dashboards, syncs |

In a question about a number, `--warehouse 'bigquery://project?gib=1'` limits what it may bill.

## More in pipeops.yml

```yaml
unlabelled: confidential # tables without a label
accounts: [loader]       # pipelines, not readers
systems:
  - {id: crm, name: CRM, owner: Sales, address: "postgres://crm:5432"} # joins it to OpenLineage
```

`pipeops log` shows what was made for whom.
