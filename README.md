# PipeOPS

One map of an entire data platform: source systems, raw tables, dbt models, dashboards and the files
you send to others.

PipeOPS runs nothing. Airflow, dbt and your BI tool keep their jobs. It reads what they already
report and joins it into one lineage graph. The [canvas](web/README.md) draws it.

## Try the collector

You need [uv](https://docs.astral.sh/uv/). This builds the graph of the made-up shop in `examples/`:

```sh
cd collector
uv run pipeops collect --dbt ../examples/corner_shop/dbt \
  --events ../examples/corner_shop/openlineage.ndjson.gz \
  --config ../examples/corner_shop/pipeops.yml --out ../graph.json
```

Beside the graph it writes what ran: `graph/traces.json` lists the runs, `graph/traces/` holds each one step
by step. `--runs` takes the dbt results of any number of days.

For your own project, point `--dbt` at its `target` folder. Only `manifest.json` is required.
`catalog.json`, `sources.json` and `run_results.json` add column types, freshness and results.

## What it reads

| Source | What it adds |
| --- | --- |
| dbt files | models, tests, columns, results, owners, dashboards declared as exposures |
| OpenLineage events | what runs outside dbt: loads from source systems, file deliveries, links between columns |
| Airflow's API | every task and try, and how long it waited: `pipeops airflow <url>`, then `--airflow` |
| `pipeops.yml` | what no tool reports, such as where a file goes after delivery |

Tables are matched on their address, `database.schema.table`. `seen_by` records who reported each one.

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

`--audience internal` writes a graph that people without clearance may have:

- Confidential tables keep their name, owner and state, and lose their contents.
- Secret tables disappear, and their names are removed from other tables' text. A path through them stays
  as a link marked `restricted`, which does not say how many steps it hides.

Without `--audience`, the file contains everything. Do not publish that one.

## Layout

- `collector/` is the Python package. `src/pipeops/*.schema.json` describe the files it writes.
- `examples/` holds a made-up shop and a lab with real runs.

Apache 2.0 licensed.
