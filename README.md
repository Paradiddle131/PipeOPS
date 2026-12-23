# PipeOPS

One map of an entire data platform: source systems, raw tables, dbt models, dashboards and delivered files.

## Try it

With [uv](https://docs.astral.sh/uv/), graph a made-up shop:

```sh
cd collector
uv run pipeops collect --dbt ../examples/corner_shop/dbt \
  --events ../examples/corner_shop/openlineage.ndjson.gz \
  --powerbi ../examples/corner_shop/powerbi \
  --config ../examples/corner_shop/pipeops.yml --out ../graph.json
```

`collector/src/pipeops/*.schema.json` describe the files.

For your project, point `--dbt` at its `target` folder. `manifest.json` suffices.

## Keep it live

```sh
pipeops live --dbt target --airflow http://airflow:8080 --serve 4300
```

`collect`, every few seconds. The built [canvas](web/README.md) follows, silent sources included.

## Follow one number

```sh
pipeops value ds:marts.daily_sales web --row sale_date=2026-12-21 --warehouse postgresql://…
```

This finds its source rows, loads and, with `--repo`, commits.
Only this command reads data, never writing personal values.

## What it reads

| Source | What it adds |
| --- | --- |
| dbt files | models, tests, columns, results, owners, exposures |
| OpenLineage events | loads from source systems, file deliveries |
| Airflow's API (`--airflow`) | every try and wait: saved by `pipeops airflow <url>` |
| OpenTelemetry (`--otel`) | requests, queries, dbt's steps: exported files |
| Kubernetes (`--pods`) | why pods waited or died: `kubectl get pods -w -o json`, then `events` |
| Query logs (`--queries`) | who read which columns, exports: Postgres's jsonlog, BigQuery's `JOBS` |
| Lists of files (`--files`) | which deliveries arrived: JSON from `gcloud`, `aws` or `rclone` |
| [DataHub](https://docs.datahub.com/integrations) (`--datahub`) | Superset, Tableau, Fivetran: `datahub ingest` with a `file` sink |
| Power BI (`--powerbi`) | pages and measures: `.pbix`, `.pbit`, `.pbip` folders |
| Git, GitHub | what changed a table: `--repo`, `--github` |
| `pipeops.yml` | what no tool reports |

## pipeops.yml

More in [pplk8s](examples/pplk8s/pipeops.yml).

```yaml
stages: {landing: raw, reporting: mart} # your folders, their stage
domains: {models/silver/sales: sales}   # by folder
unlabelled: confidential                # tables nobody labelled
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
`collect` names tables showing more than their label admits.

`--audience internal` writes a graph for people without clearance:

- Confidential tables keep their name, owner and state, not their contents.
- Secret tables disappear, also from other text. Paths through them stay, `restricted`.

Without it, the files hold everything, also who read what: never publish that. `pipeops log`
shows what was made for whom.
