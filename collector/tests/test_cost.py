import json

from pipeops.dbt import Runs


def test_a_table_costs_all_its_runs_and_tests(tmp_path):
    def result(key, seconds, billed=None):
        response = {"bytes_billed": billed} if billed else {}
        return {
            "unique_id": key, "status": "success", "execution_time": seconds, "timing": [],
            "adapter_response": response,
        }  # fmt: skip

    for day in (1, 2):
        doc = {"metadata": {"invocation_id": day, "generated_at": f"2026-12-0{day}T00:00:00Z"}}
        doc["results"] = [result("model", 2, 10), result("test", 0.5, 5)]
        (tmp_path / f"{day}.json").write_text(json.dumps(doc))
    runs = Runs(sorted(tmp_path.glob("*.json")))
    assert runs.spent("model", ["test", "never ran"]) == {"runs": 2, "seconds": 5, "bytes": 30}
    assert runs.spent("other", []) is None
