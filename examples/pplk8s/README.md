# pplk8s on the canvas

pplk8s is a data platform lab: Airflow, dbt and an extraction service on a local Kubernetes cluster.
With its cluster up, this runs its DAGs for three days of data and collects them:

    ./run.sh ~/pplk8s /tmp/pplk8s-run
    ./collect.sh /tmp/pplk8s-run ../../web/public/graphs/pplk8s.json

Real: the DAG runs, dbt results, tests, freshness, file events and load times.
Not real: the companies behind the data. `stand_ins` and `stand_in` in `pipeops.yml` say so for each one.
