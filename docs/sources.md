# More for `live` or `collect`

| Source | First | Then add |
| --- | --- | --- |
| dbt, running | `dbt --log-format-file json build` | nothing |
| GitHub Actions | `uv run pipeops actions owner/name` | `--actions actions.json` |
| Pull requests | `uv run pipeops github owner/name` | `--github github.json --repo …` |
| BigQuery's queries | `uv run pipeops bigquery --help` | `--queries queries.json` |
| Kubernetes | `kubectl get pods -w -o json`, `events` | `--pods pods.json events.json` |
| OpenTelemetry | JSON lines | `--otel spans.jsonl` |
| Delivered files | `gcloud storage ls -r --json`, `rclone lsjson -R` | `--files list.json` |
| Who may read | `uv run pipeops grants postgresql://…` | `--grants grants.json` |
| Personal columns | ODCS contracts, `bq show --format=json` | `--marks contracts/*.yaml` |
| Superset, Tableau, Fivetran | [`datahub ingest`](https://docs.datahub.com/integrations) | `--datahub out.json` |

`--warehouse 'bigquery://project?gib=1'` limits bills.

## In pipeops.yml

```yaml
unlabelled: confidential
accounts: [loader]       # not readers
cleared: {analysts: internal} # or an account
systems:                 # as in OpenLineage
  - {id: crm, name: CRM, address: "postgres://crm:5432"}
consumers:               # or metric.shop.revenue
  - {id: agent, name: Agent, reads: [metrics]}
```
