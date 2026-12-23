"""PipeOPS inside Airflow 3.1 or later: a tab on every pipeline, run and task, and a link on every task.

Put this file in Airflow's plugins folder and set PIPEOPS_URL, where Airflow runs, to the address people open.
A browser may refuse the tab when PipeOPS has a sign-in on another domain. The link still works then.
"""

import os
from urllib.parse import urlencode

from airflow.plugins_manager import AirflowPlugin
from airflow.sdk import BaseOperatorLink

MAP = os.environ.get("PIPEOPS_URL", "http://localhost:8000").rstrip("/")
# With a ?, because signing in on the way loses what comes after a #.
RUN = f"{MAP}/?dag={{DAG_ID}}&dag_run={{RUN_ID}}"


class Link(BaseOperatorLink):
    """Opens a page of its own, which a tab can't."""

    name = "PipeOPS"

    def get_link(self, operator, *, ti_key):
        return f"{MAP}/?{urlencode({'dag': ti_key.dag_id, 'dag_run': ti_key.run_id})}"


class PipeOPS(AirflowPlugin):
    name = "pipeops"
    global_operator_extra_links = [Link()]
    # Airflow shows a tab only with a url_route, and takes the first with that route wherever it belongs.
    external_views = [
        {"name": "PipeOPS", "destination": to, "url_route": f"pipeops-{to}", "href": href}
        for to, href in (("dag", f"{MAP}/?dag={{DAG_ID}}"), ("dag_run", RUN), ("task_instance", RUN))
    ]
