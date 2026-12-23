# More sources

| Source | First | Then add |
| --- | --- | --- |
| dbt, live | `dbt --log-format-file json build` | |
| GitHub Actions | `uv run pipeops actions owner/name` | `--actions actions.json` |
| Pull requests | `uv run pipeops github owner/name` | `--github github.json --repo …` |
| BigQuery's queries | `uv run pipeops bigquery --help` | `--queries queries.json` |
| Kubernetes | `kubectl get pods -w -o json`, also `events` | `--pods pods.json events.json` |
| OpenTelemetry | JSON lines | `--otel spans.jsonl` |
| Delivered files | `gcloud storage ls -r --json` or `rclone lsjson -R` | `--files list.json` |
| Agent answers | `uv run pipeops collect --help` | `--answers answers.jsonl` |
| Personal columns | data contracts (ODCS) or `bq show --format=json` | `--marks contracts/*.yaml` |
| Superset, Tableau, Fivetran | [`datahub ingest`](https://docs.datahub.com/integrations), `file` sink | `--datahub out.json` |

`--warehouse 'bigquery://project?gib=1'` limits bills.

## In pipeops.yml

```yaml
unlabelled: confidential # without a label
accounts: [loader]       # not readers
systems:                 # address joins OpenLineage
  - {id: crm, name: CRM, address: "postgres://crm:5432"}
consumers:               # metrics, or metric.shop.revenue
  - {id: agent, name: Agent, reads: [metrics]}
```
