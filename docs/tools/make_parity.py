"""Write the file that tools/parity.mjs checks: recorded repairs, each judged by referee.py.

usage (from the project folder):
    python3 docs/tools/make_parity.py out/rec2.jsonl [more.jsonl or .jsonl.gz ...] > /tmp/parity.jsonl

The output holds every original workflow in full, private ones included, so keep it out of the repo.
"""
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cases import all_cases  # noqa: E402
from referee import judge  # noqa: E402

cases = {c["id"]: c for c in all_cases()}
for name in sys.argv[1:]:
    for line in (gzip.open(name, "rt") if name.endswith(".gz") else open(name)):
        r = json.loads(line)
        c = cases.get(r.get("case"))
        if c is None or not isinstance(r.get("fixed"), dict):
            continue
        outcome, left, changes = judge(c["original"], r["fixed"])
        print(json.dumps({"case": r["case"], "version": r["version"], "original": c["original"], "fixed": r["fixed"],
                          "expected": {"outcome": outcome, "lint_errors_left": left, "changes": changes}}))
