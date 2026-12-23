# More sources

Each option goes behind `pipeops live`, or `pipeops collect` for one map.

| Source | Make this first | Then add |
| --- | --- | --- |
| dbt, while it runs | `dbt --log-format-file json build` | nothing |
| GitHub Actions | `uv run pipeops actions owner/name` | `--actions actions.json` |
| Pull requests | `uv run pipeops github owner/name` | `--github github.json --repo …` |
| BigQuery's queries | `uv run pipeops bigquery --help` | `--queries queries.json` |
| Kubernetes | `kubectl get pods -w -o json > pods.json`, then `events` | `--pods pods.json events.json` |
| OpenTelemetry | a collector that writes JSON lines | `--otel spans.jsonl` |
| Delivered files | `gcloud storage ls -r --json`, `aws` or `rclone lsjson -R` | `--files list.json` |
| Superset, Tableau, Fivetran | [`datahub ingest`](https://docs.datahub.com/integrations), `file` sink | `--datahub out.json` |

`--warehouse 'bigquery://project?gib=1'` limits what a question may bill.

## More in pipeops.yml

```yaml
unlabelled: confidential # tables without a label
accounts: [loader]       # pipelines, not readers
systems:                 # an address joins it to OpenLineage
  - {id: crm, name: CRM, owner: Sales, address: "postgres://crm:5432"}
```

`pipeops log` shows what was made for whom.
