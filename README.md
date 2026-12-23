# PipeOPS

One map of a data platform: source systems, tables, dbt models, dashboards and files.
It shows what broke, whom that reaches and where a number comes from. It only reads.

## Start

You need [uv](https://docs.astral.sh/uv/), Node 22 and a dbt project.

1. In your dbt project, run `dbt build`. Without a warehouse, `dbt parse` gives the map without columns and results.
2. In this folder, build the page once:

   ```sh
   (cd web && npm ci && npm run build)
   ```

3. Start it, and open http://localhost:8000:

   ```sh
   cd collector
   uv run pipeops live --serve 8000 --dbt ~/your/dbt/project
   ```

The map follows every later dbt run. No project at hand? Use `--dbt ../examples/corner_shop/dbt`, an invented shop.

For pplk8s there is [one command](examples/pplk8s/README.md).

## Add more

Put what you have behind the same command:

| You have | Add | You see |
| --- | --- | --- |
| Airflow 2 or 3 | `--airflow http://localhost:8080` | tasks, retries, waiting, schedules |
| OpenLineage | `--events events.ndjson` | loads, files sent out |
| Power BI | `--powerbi reports/` | pages and measures |
| Git | `--repo ~/your/dbt/project` | which change touched a table |
| Postgres's query log | `--queries postgres.json` | who reads which columns |

[More sources](docs/sources.md): GitHub Actions, BigQuery, Kubernetes, OpenTelemetry, Superset.

## Say what no tool knows

Write it in a `pipeops.yml` and add `--config pipeops.yml`:

```yaml
stages: {incoming: raw, reporting: mart} # which folder is which layer
domains: {models/silver/shop: sales}     # which folder is about what
late_after_hours: 26                     # for tables without a schedule

systems:   # where data comes from
  - {id: till, name: Shop till, feeds: [ds:raw.till_export]}
consumers: # who gets it
  - {id: agency, name: Mailing agency, reads: [exposure.corner_shop.file_mailing_list]}
```

[A complete one](examples/pplk8s/pipeops.yml).

## Follow one number

Add `--warehouse postgresql://…` and type a number from a dashboard into the search, also one that a chart adds up over many days.
PipeOPS shows the rows it was made from, step by step, and hides personal values.
**Day before** says where on the way two days part.
`uv run pipeops value --help` does it without the map.

## Hide confidential and secret tables

Label them in dbt with `meta: {sensitivity: secret}`, or `confidential`, `internal` or `public`.
Without a label, a table is as strict as the strictest one it is built from.

Then `--audience internal` leaves out what such a reader may not see:

- A confidential table keeps its name, owner and state, not its contents.
- A secret table disappears, also from texts.

**Without `--audience`, the files hold everything. Don't publish them.**

To show the map to others, or get a message when something breaks: [share it](docs/sharing.md).

Working on it: [the canvas](web/README.md), [its design](DESIGN.md).
