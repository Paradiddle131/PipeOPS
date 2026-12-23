# pplk8s on the canvas

pplk8s is a data platform lab: Airflow, dbt and an extraction service on a local Kubernetes cluster.
With its cluster up, this runs its DAGs for three days of data and collects them:

    ./run.sh ~/pplk8s /tmp/pplk8s-run
    ./collect.sh /tmp/pplk8s-run ../../web/public/graphs/pplk8s.json

The runs on the canvas also show requests, queries and pods, because more was kept while they ran:

- `spans.jsonl`: pplk8s's traces, from its `make tracing-up`.
- `pods.json` and `events.json`: `kubectl get pods -A -w --output-watch-events -o json`, and the same for `events`.

- `versions/`: what dbt made of each version of the code, from `./versions.sh ~/pplk8s /tmp/pplk8s-run`. It says which columns a change touched.

`collect.sh` uses them when they are in the results folder.
If your pplk8s has no `net_sales_delivery` DAG, take the accountant and the file it reads out of `pipeops.yml`.

Real: the DAG runs, dbt results, tests, freshness, file events and load times.
Not real: the companies behind the data. `stand_ins` and `stand_in` in `pipeops.yml` say so for each one.

The canvas's example also has secret and confidential labels and a Power BI report. `made_up/add.py` makes them up, and they say so.
`pplk8s-colleague` is the same platform collected with `--audience internal`.
