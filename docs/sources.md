# More sources

| Source | First, with `uv run` | Then add |
| --- | --- | --- |
| dbt, live | `dbt --log-format-file json build` | |
| GitHub Actions | `pipeops actions owner/name` | `--actions actions.json` |
| Pull requests | `pipeops github owner/name` | `--github github.json --repo …` |
| BigQuery's queries | `pipeops bigquery --help` | `--queries queries.json` |
| Kubernetes | `kubectl get pods -w -o json`, `events` | `--pods pods.json events.json` |
| OpenTelemetry | JSON lines | `--otel spans.jsonl` |
| Delivered files | `gcloud storage ls -r --json`, `rclone lsjson -R` | `--files list.json` |
| Who may read | `pipeops grants postgresql://…` | `--grants grants.json` |
| Agent answers | JSON lines | `--answers answers.jsonl` |
| Personal columns | ODCS contracts, `bq show --format=json` | `--marks contracts/*.yaml` |
| Superset, Tableau, Fivetran | [`datahub ingest`](https://docs.datahub.com/integrations) | `--datahub out.json` |

`--warehouse 'bigquery://project?gib=1'` limits bills.

## In pipeops.yml

```yaml
unlabelled: confidential
accounts: [loader]       # not readers
cleared: {analysts: internal} # or an account
systems:                 # OpenLineage's
  - {id: crm, name: CRM, address: "postgres://crm:5432"}
consumers:               # or metric.shop.revenue
  - {id: agent, name: Agent, reads: [metrics]}
```
