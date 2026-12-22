# pplk8s's own dbt image, with dbt started through keep_results.py.
ARG DBT_IMAGE
FROM ${DBT_IMAGE}
COPY keep_results.py /usr/local/lib/keep_results.py
ENTRYPOINT ["python", "/usr/local/lib/keep_results.py"]
