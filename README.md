# PipeOPS

One map of a data platform: source systems, tables, dbt models, dashboards and files.

## Try it

With [uv](https://docs.astral.sh/uv/) and Node 22, see your dbt project at http://localhost:8000:

```sh
(cd web && npm ci && npm run build)
cd collector
uv run pipeops live --serve 8000 --dbt ~/your/dbt/project
```

`dbt parse` gives a map, `dbt build` adds runs and columns.
The [canvas](web/README.md) follows; `collect` once.
[Share it](docs/sharing.md) or get messages.
Running pplk8s: [one command](examples/pplk8s/README.md).
Folders (`staging/payments`) name layers and domains.

`../examples/corner_shop` is invented: `dbt`, `--events`, `--powerbi`, `--config`.

## Follow one number

```sh
uv run pipeops value --dbt … ds:marts.daily_sales web --row sale_date=2026-12-21 --warehouse postgresql://…
```

Finds rows, loads, commits (`--repo`), no personal values.
`live --warehouse …` asks on the canvas.
`bigquery://project?gib=1` limits what one question bills.

## What it reads

| Source | What it adds |
| --- | --- |
| dbt files | models, tests, columns, results, owners, exposures |
| dbt's log (`--log-format-file json`) | results while dbt runs |
| OpenLineage events | loads from sources, file deliveries |
| Airflow's API (`--airflow`) | tries, waits, schedules: its address |
| GitHub Actions (`--actions`) | dbt builds: `pipeops actions owner/name` |
| OpenTelemetry (`--otel`) | requests, queries, dbt's steps |
| Kubernetes (`--pods`) | why pods wait or die: `kubectl get pods -w -o json`, then `events` |
| Query logs (`--queries`) | who read which columns, exports: Postgres's jsonlog or `pipeops bigquery` |
| Lists of files (`--files`) | arrived deliveries: JSON from `gcloud`, `aws` or `rclone` |
| [DataHub](https://docs.datahub.com/integrations) (`--datahub`) | Superset, Tableau, Fivetran: `datahub ingest` with a `file` sink |
| Power BI (`--powerbi`) | pages and measures: `.pbix`, `.pbit`, `.pbip` folders |
| Git, GitHub | what changed a table: `--repo`, `--github` |
| `pipeops.yml` | what no tool reports |

## [pipeops.yml](examples/pplk8s/pipeops.yml)

```yaml
stages: {incoming: raw, reporting: mart} # folders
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

In dbt: `meta: {sensitivity: secret}`, or `public`, `internal` or `confidential`.
Without one, a table takes the strictest level it is built from.
`collect` names tables that show more.

`--audience internal` writes for people without clearance:

- Confidential tables keep name, owner and state, not contents.
- Secret tables disappear, also from text. Paths through them stay, `restricted`.

Without it, files hold everything: don't publish.
`pipeops log` shows what was made for whom.
