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
p.add_argument("--sets", default="", help="comma list of tuned,heldout,heldout2,heldout3,heldout4 (overrides --heldout)")
p.add_argument("--fill", action="store_true", help="only runs missing from out/<label>.jsonl (after connection errors)")
a = p.parse_args()
sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], traces_sample_rate=1.0, environment=a.label,
                integrations=[OpenAIIntegration()],
                disabled_integrations=[Httpx2Integration(), StdlibIntegration()])  # its spans would carry the model server's address

import agent  # noqa: E402
from cases import cases, all_cases  # noqa: E402

pool = [c for c in all_cases() if c["set"] in a.sets.split(",")] if a.sets else cases(a.heldout)
only = [o for o in a.only.split(",") if o]
jobs = [(c, v, r) for r in range(1, a.runs + 1) for v in a.versions.split(",") for c in pool
        if not only or any(o in c["id"] for o in only)]
if a.fill and (Path(__file__).parent / "out" / f"{a.label}.jsonl").exists():
    done = {(r["case"], r["version"], r["run"]) for r in map(json.loads, open(Path(__file__).parent / "out" / f"{a.label}.jsonl"))}
    jobs = [j for j in jobs if (j[0]["id"], j[1], j[2]) not in done]
print(f"{len(jobs)} runs", flush=True)

# Warm up: the server compiles each JSON schema on first use, which once stalled ten first calls for ~200 s.
with sentry_sdk.start_span(name="warmup", attributes={"sentry.op": "warmup"}):
    for v in sorted({x.rstrip("t") for x in a.versions.split(",")}):
        schema = {"v1": agent.V1_SCHEMA, "v2": agent.V2_SCHEMA, "v3": agent.V3_SCHEMA, "v4": agent.V4_SCHEMA, "v5": agent.V5_SCHEMA, "v6": agent.V5_SCHEMA, "v7": agent.V5_SCHEMA}[v]
        agent.client.chat.completions.create(
            model=agent.MODEL, messages=[{"role": "user", "content": "Reply with any valid JSON object."}], max_tokens=40,
            response_format={"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}}, extra_body=agent.NO_THINK)
print("warm", flush=True)
out = Path(__file__).parent / "out" / f"{a.label}.jsonl"
out.parent.mkdir(exist_ok=True)
with out.open("a") as f, ThreadPoolExecutor(a.workers) as ex:
    futs = [ex.submit(agent.run, *j) for j in jobs]
    for fut in as_completed(futs):
        try:
            r = fut.result()
        except Exception as e:  # keep going; the error is in Sentry; --fill re-runs it
            print("ERROR", repr(e)[:200], flush=True)
            continue
        f.write(json.dumps(r) + "\n")
        f.flush()
        print(f'{r["version"]} {r["case"]:<36} run {r["run"]} {r["outcome"]:<18} '
              f'in={r["tokens_in"]:>6} out={r["tokens_out"]:>6} {r["seconds"]:>6}s changes={len(r["changes"])}')
sentry_sdk.flush()
