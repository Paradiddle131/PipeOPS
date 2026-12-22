# PipeOPS

One map of an entire data platform: source systems, raw tables, dbt models, dashboards and files
sent to others.

It joins what your tools already report into one graph, which the [canvas](web/README.md)
draws.

## Try the collector

With [uv](https://docs.astral.sh/uv/), build the graph of a made-up shop:

```sh
cd collector
uv run pipeops collect --dbt ../examples/corner_shop/dbt \
  --events ../examples/corner_shop/openlineage.ndjson.gz \
  --config ../examples/corner_shop/pipeops.yml --out ../graph.json
```

Beside it, `graph/columns.json` says what each column is made of, `graph/traces.json` lists the runs and
`graph/traces/` holds their steps.

For your own project, point `--dbt` at its `target` folder. Only `manifest.json` is required.

## Follow one number

```sh
pipeops value ds:marts.daily_sales web --row sale_date=2026-12-21 --warehouse postgresql://…
```

With the options of `collect`, this goes back to the source rows of one number, the loads that brought them
and, with `--repo`, the commits behind it. Only this command reads data, and never writes personal values.

## What it reads

| Source | What it adds |
| --- | --- |
| dbt files | models, tests, columns, results, owners, dashboards declared as exposures |
| OpenLineage events | what runs outside dbt: loads from source systems, file deliveries |
| Airflow's API | every task and try, and how long it waited: `pipeops airflow <url>`, then `--airflow` |
| OpenTelemetry (`--otel`) | requests, queries and the steps of dbt, from the collector's file exporter |
| Kubernetes (`--pods`) | what a pod waited for and why it died: `kubectl get pods,events -w -o json` |
| `pipeops.yml` | what no tool reports, such as where a file goes after delivery |

Tables are matched on their address, `database.schema.table`.

## pipeops.yml

All optional. [pplk8s](examples/pplk8s/pipeops.yml) also uses `jobs`, for tasks that report no tables, and `stand_ins`.

```yaml
stages: {landing: raw, reporting: mart} # your folder names, mapped to a stage
domains: {models/silver/sales: sales}   # domain for every model in a folder
unlabelled: confidential                # how to treat a table nobody labelled
late_after_hours: 26                    # for tables without a schedule

systems:
  - {id: crm, name: CRM, kind: saas, owner: Sales, address: "postgres://crm:5432"} # joins OpenLineage events
  - {id: till, name: Shop till, feeds: [ds:raw.till_export]}
consumers:
  - {id: agency, name: Mailing agency, reads: [exposure.corner_shop.file_mailing_list]}
```

## Confidential and secret tables

Label a model with `meta: {sensitivity: secret}` in dbt. The levels are `public`, `internal`,
`confidential` and `secret`. Without a label, a table takes the strictest level it is built from.

`--audience internal` writes a graph for people without clearance:

- Confidential tables keep their name, owner and state, and lose their contents.
- Secret tables disappear, and so do their names in other text. A path through them stays as a link marked
  `restricted`, without saying how many steps it hides.

Without it, the file contains everything. Do not publish that.

`collector/src/pipeops/*.schema.json` describe the files it writes.

Apache 2.0 licensed.
