# pplk8s on the canvas

pplk8s is a data platform lab: Airflow, dbt and an extraction service on a local Kubernetes cluster.

## Live

With your pplk8s running, and uv, Node 22, `kubectl`, `jq`, `git` and `curl`:

    ./live.sh ~/pplk8s

Then open http://localhost:8000. It says what it could not reach and how to start that.
It only reads. Type a number from a table into the search to follow it to its source.
Add `--tell <webhook>` for messages about problems.

`make tracing-up` in pplk8s adds tests, row counts, requests and queries, from the next runs on.

Untried on WSL. There, install the tools and keep both checkouts in Linux, not in Windows.

## A snapshot

For a cluster without Airflow. It runs the DAGs for three days of data and collects them:

    ./run.sh ~/pplk8s /tmp/pplk8s-run
    ./collect.sh /tmp/pplk8s-run ../../web/public/graphs/pplk8s.json

`collect.sh` also uses these when they are in the results folder:

- `spans.jsonl`, from `make tracing-up`.
- `pods.json` and `events.json`, from `kubectl get pods -A -w --output-watch-events -o json` and the same for `events`.
- `versions/`, from `./versions.sh ~/pplk8s /tmp/pplk8s-run`: which columns a change touched.

The runs, tests and files are real, the companies behind them are not: see `stand_ins` in `pipeops.yml`.
