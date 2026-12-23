# PipeOPS

One map of an entire data platform: source systems, tables, dbt models, dashboards and files.

## Try it

With [uv](https://docs.astral.sh/uv/) and Node 22, see your dbt project at http://localhost:8000:

```sh
(cd web && npm ci && npm run build)
cd collector
uv run pipeops live --serve 8000 --dbt ~/your/dbt/project
```

`dbt parse` gives a map, `dbt build` adds runs and columns.
The [canvas](web/README.md) follows; `collect` runs once.
`--tell <webhook>` sends a message when a problem starts and ends.
Folders (`staging/payments`) name layers and domains.

`../examples/corner_shop` is an invented shop: `dbt`, `--events`, `--powerbi`, `--config`.

## Follow one number

```sh
uv run pipeops value --dbt … ds:marts.daily_sales web --row sale_date=2026-12-21 --warehouse postgresql://…
```

Finds source rows, loads, commits (`--repo`), no personal values.
`live --warehouse …` asks on the canvas.

## What it reads

| Source | What it adds |
| --- | --- |
| dbt files | models, tests, columns, results, owners, exposures |
| dbt's log (`--log-format-file json`) | results while dbt runs |
| OpenLineage events | loads from source systems, file deliveries |
| Airflow's API (`--airflow`) | every try and wait, what is due or paused: its address |
| OpenTelemetry (`--otel`) | requests, queries, dbt's steps |
| Kubernetes (`--pods`) | why pods waited or died: `kubectl get pods -w -o json`, then `events` |
| Query logs (`--queries`) | who read which columns, exports: Postgres's jsonlog, BigQuery's `JOBS` |
| Lists of files (`--files`) | which deliveries arrived: JSON from `gcloud`, `aws` or `rclone` |
| [DataHub](https://docs.datahub.com/integrations) (`--datahub`) | Superset, Tableau, Fivetran: `datahub ingest` with a `file` sink |
| Power BI (`--powerbi`) | pages and measures: `.pbix`, `.pbit`, `.pbip` folders |
| Git, GitHub | what changed a table: `--repo`, `--github` |
| `pipeops.yml` | what no tool reports |

## [pipeops.yml](examples/pplk8s/pipeops.yml)

```yaml
stages: {incoming: raw, reporting: mart} # your layer folders
domains: {models/silver/shop: sales}
unlabelled: confidential                # without a label
late_after_hours: 26                    # without a schedule
accounts: [loader]                      # pipelines, not readers

systems:
  - {id: crm, name: CRM, kind: saas, owner: Sales, address: "postgres://crm:5432"} # joins events
  - {id: till, name: Shop till, feeds: [ds:raw.till_export]}
consumers:
  - {id: agency, name: Mailing agency, reads: [exposure.corner_shop.file_mailing_list]}
```

## Confidential and secret tables

Label models in dbt: `meta: {sensitivity: secret}`, or `public`, `internal` or `confidential`.
Without a label, a table takes the strictest level it is built from.
`collect` names tables showing more than that.

`--audience internal` writes a graph for people without clearance:

- Confidential tables keep their name, owner and state, not their contents.
- Secret tables disappear, also from text. Paths through them stay, `restricted`.

Without it, files hold everything: never publish those.
Messages: `internal` (`--tell-audience`).
`pipeops log` shows what was made for whom.
