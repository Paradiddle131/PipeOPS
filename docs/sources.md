# More sources

Goes behind `pipeops live` or `pipeops collect`.

| Source | First | Then add |
| --- | --- | --- |
| dbt, while it runs | `dbt --log-format-file json build` | nothing |
| GitHub Actions | `uv run pipeops actions owner/name` | `--actions actions.json` |
| Pull requests | `uv run pipeops github owner/name` | `--github github.json --repo …` |
| BigQuery's queries | `uv run pipeops bigquery --help` | `--queries queries.json` |
| Kubernetes | `kubectl get pods -w -o json > pods.json`, then `events` | `--pods pods.json events.json` |
| OpenTelemetry | a collector that writes JSON lines | `--otel spans.jsonl` |
| Delivered files | `gcloud storage ls -r --json`, `aws` or `rclone lsjson -R` | `--files list.json` |
| Who may read | `uv run pipeops grants postgresql://…` | `--grants grants.json` |
| Personal columns | data contracts (ODCS) or `bq show --format=json` | `--marks contracts/*.yaml` |
| Superset, Tableau, Fivetran | [`datahub ingest`](https://docs.datahub.com/integrations), `file` sink | `--datahub out.json` |

`--warehouse 'bigquery://project?gib=1'` limits a question's bill.

## In pipeops.yml

```yaml
unlabelled: confidential # without a label
accounts: [loader]       # not readers
cleared: {analysts: internal} # strictest label for accounts, roles
systems:                 # address joins OpenLineage
  - {id: crm, name: CRM, address: "postgres://crm:5432"}
consumers:               # all metrics, or metric.shop.revenue
  - {id: agent, name: Agent, reads: [metrics]}
```

`pipeops log`: who got what.
