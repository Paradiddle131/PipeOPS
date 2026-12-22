# PipeOPS

One map of an entire data platform: source systems, raw tables, dbt models, dashboards and files
sent to others.

It joins what your tools report into one graph for the [canvas](web/README.md).

## Try it

With [uv](https://docs.astral.sh/uv/), build the graph of a made-up shop:

```sh
cd collector
uv run pipeops collect --dbt ../examples/corner_shop/dbt \
  --events ../examples/corner_shop/openlineage.ndjson.gz \
  --config ../examples/corner_shop/pipeops.yml --out ../graph.json
```

Beside it are what each column is made of and every run: why it failed, what took long, what will be
late. `collector/src/pipeops/*.schema.json` describe the files.

For your project, point `--dbt` at its `target` folder. Only `manifest.json` is required.

## Follow one number

```sh
pipeops value ds:marts.daily_sales web --row sale_date=2026-12-21 --warehouse postgresql://…
```

With the options of `collect`, this finds the source rows of a number, their loads and, with `--repo`, the
commits behind it. Only this command reads data, and never writes personal values.

## What it reads

| Source | What it adds |
| --- | --- |
| dbt files | models, tests, columns, results, owners, dashboards declared as exposures |
| OpenLineage events | what runs outside dbt: loads from source systems, file deliveries |
| Airflow's API | every task and try, and how long it waited: `pipeops airflow <url>`, then `--airflow` |
| OpenTelemetry (`--otel`) | requests, queries and dbt's steps, from the collector's file exporter |
| Kubernetes (`--pods`) | why a pod waited or died: `kubectl get pods -w -o json`, then `events` |
| Query logs (`--queries`) | who read which columns: Postgres's jsonlog, BigQuery's `JOBS` |
| `pipeops.yml` | what no tool reports, such as where a file goes after delivery |

## pipeops.yml

All optional. [pplk8s](examples/pplk8s/pipeops.yml) also uses `jobs` and `stand_ins`.

```yaml
stages: {landing: raw, reporting: mart} # your folder names, mapped to a stage
domains: {models/silver/sales: sales}   # by folder
unlabelled: confidential                # tables nobody labelled
late_after_hours: 26                    # without a schedule
accounts: [loader]                      # pipelines, not readers

systems:
  - {id: crm, name: CRM, kind: saas, owner: Sales, address: "postgres://crm:5432"} # joins OpenLineage events
  - {id: till, name: Shop till, feeds: [ds:raw.till_export]}
consumers:
  - {id: agency, name: Mailing agency, reads: [exposure.corner_shop.file_mailing_list]}
```

## Confidential and secret tables

Label a model with `meta: {sensitivity: secret}` in dbt. The levels are `public`, `internal`,
`confidential` and `secret`. Without a label, a table takes the strictest level it is built from.
`collect` names what shows stricter values than its label admits.

`--audience internal` writes a graph for people without clearance:

- Confidential tables keep their name, owner and state, not their contents.
- Secret tables disappear, and so do their names in other text. A path through them stays, marked
  `restricted`.

Without it, the files hold everything, also who read what. Never publish that.

Apache 2.0 licensed.
