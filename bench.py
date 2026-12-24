"""Run every case with each agent version, N times, in parallel. Results go to out/<label>.jsonl.

usage: python bench.py <label> [--versions v1,v2] [--runs 3] [--only substring] [--workers 6]
"""
import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import sentry_sdk
from sentry_sdk.integrations.httpx2 import Httpx2Integration
from sentry_sdk.integrations.openai import OpenAIIntegration
from sentry_sdk.integrations.stdlib import StdlibIntegration


p = argparse.ArgumentParser()
p.add_argument("label")
p.add_argument("--versions", default="v1,v2")
p.add_argument("--runs", type=int, default=3)
p.add_argument("--only", default="")
p.add_argument("--workers", type=int, default=6)
p.add_argument("--heldout", action="store_true")
a = p.parse_args()
sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], traces_sample_rate=1.0, environment=a.label,
                integrations=[OpenAIIntegration()],
                disabled_integrations=[Httpx2Integration(), StdlibIntegration()])  # its spans would carry the model server's address

import agent  # noqa: E402
from cases import cases  # noqa: E402

jobs = [(c, v, r) for r in range(1, a.runs + 1) for v in a.versions.split(",") for c in cases(a.heldout) if a.only in c["id"]]
out = Path(__file__).parent / "out" / f"{a.label}.jsonl"
out.parent.mkdir(exist_ok=True)
with out.open("a") as f, ThreadPoolExecutor(a.workers) as ex:
    futs = [ex.submit(agent.run, *j) for j in jobs]
    for fut in as_completed(futs):
        try:
            r = fut.result()
        except Exception as e:  # keep going; the error is in Sentry
            print("ERROR", repr(e)[:200])
            continue
        f.write(json.dumps(r) + "\n")
        f.flush()
        print(f'{r["version"]} {r["case"]:<36} run {r["run"]} {r["outcome"]:<18} '
              f'in={r["tokens_in"]:>6} out={r["tokens_out"]:>6} {r["seconds"]:>6}s changes={len(r["changes"])}')
sentry_sdk.flush()
