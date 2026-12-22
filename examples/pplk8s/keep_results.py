"""Run dbt, then keep its result files in object storage. dbt's pod, and its files with it, is deleted when it ends."""

import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BUCKET = os.environ.get("DBT_RESULTS_BUCKET", "dbt-results")
STORAGE = os.environ.get("STORAGE_EMULATOR_HOST", "http://gcs:4443")

code = subprocess.run(["dbt", *sys.argv[1:]]).returncode
for name in ("run_results.json", "sources.json"):
    file = Path("target", name)
    if not file.exists():
        continue
    # The pod's name says which pipeline and stage ran, and is different for every run.
    target = urllib.parse.quote(f"{os.environ['HOSTNAME']}/{name}", safe="")
    url = f"{STORAGE}/upload/storage/v1/b/{BUCKET}/o?uploadType=media&name={target}"
    try:
        urllib.request.urlopen(urllib.request.Request(url, file.read_bytes(), method="POST"), timeout=30)
    except OSError as error:  # A lost result must not fail the pipeline.
        print(f"could not keep {name}: {error}", file=sys.stderr)
sys.exit(code)
