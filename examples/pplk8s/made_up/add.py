"""Add labels nobody gave and a report nobody made to pplk8s, which has neither, to show what they look like.
answers.jsonl has calls of its metrics agent, for `--answers`: the real answers to questions nobody asked.

Writes a copy of the dbt files and of pipeops.yml. pplk8s itself stays as it is.
Usage: uv run python add.py <dbt files> <pipeops.yml> <folder for the copies>
"""

import json
import shutil
import sys
from pathlib import Path

import yaml

LABELS = {
    "secret": [  # Who applied for a job, and how far they got.
        "source.pplk8s.ds_source.synthetic_applications",
        "model.pplk8s.brz_synthetic_applications",
        "snapshot.pplk8s.snp_candidate_stages",
        "model.pplk8s.slv_applications",
        "model.pplk8s.slv_candidate_stages",
        "model.pplk8s.slv_candidate_days",
    ],
    "confidential": [  # Customers by name.
        "source.pplk8s.ds_source.synthetic_customers",
        "model.pplk8s.brz_synthetic_customers",
        "model.pplk8s.slv_customers",
        "model.pplk8s.gld_customer_lifetime",
    ],
    "internal": [  # Only totals of the tables above.
        "model.pplk8s.gld_recruitment_daily",
        "model.pplk8s.gld_candidates_in_stage_daily",
        "model.pplk8s.exp_sales_by_country_daily",
    ],
}
SAID = "Nobody asked these questions. The agent's own tool answered them, from this data."
PERSONAL = {"secret": ["candidate_id"], "confidential": ["name", "email"], "internal": []}
AGENT = "consumer:metrics_agent"
REPORT = "dashboard:powerbi:Customer value"


def main(dbt: Path, config: Path, out: Path) -> None:
    shutil.copytree(dbt, out / "dbt", dirs_exist_ok=True)
    manifest = json.loads((dbt / "manifest.json").read_text())
    settings = yaml.safe_load(config.read_text())
    marks = settings.setdefault("stand_ins", {})
    for label, tables in LABELS.items():
        for table in tables:
            item = manifest["sources" if table.startswith("source.") else "nodes"][table]
            item["config"]["meta"] = {**(item["config"].get("meta") or {}), "sensitivity": label}
            for column in PERSONAL[label]:
                item["columns"].setdefault(column, {"name": column})["meta"] = {"pii": True}
            marks[table] = f"The table is real. Its label, {label}, is made up."
    marks[REPORT] = "Made up. pplk8s has no Power BI."
    marks[AGENT] = SAID
    (out / "dbt" / "manifest.json").write_text(json.dumps(manifest))
    (out / "pipeops.yml").write_text(yaml.safe_dump(settings, sort_keys=False, allow_unicode=True))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]))
