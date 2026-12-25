"""Scorecard for one or more result files: python score.py out/baseline.jsonl [out/v3.jsonl ...]"""
import json
import statistics
import sys
from collections import Counter, defaultdict

from cases import all_cases
from referee import judge


def jsonl_open(p):
    """Plain or gzipped JSONL (the published results are .jsonl.gz)."""
    import gzip
    return gzip.open(p, "rt") if str(p).endswith(".gz") else open(p)


rows = [json.loads(line) for p in sys.argv[1:] for line in jsonl_open(p)]
originals = {c["id"]: c["original"] for c in all_cases()}
for r in rows:  # judge again with the current referee
    if "fixed" in r:
        r["outcome"], r["lint_errors_after"], r["changes"] = judge(originals[r["case"]], r["fixed"])
by_v = defaultdict(list)
for r in rows:
    by_v[r["version"]].append(r)

print("| | " + " | ".join(by_v) + " |")
print("|---|" + "---|" * len(by_v))
line = lambda label, f: print(f"| {label} | " + " | ".join(f(v) for v in by_v.values()) + " |")
n = lambda v: len(v)
cnt = lambda v, o: sum(r["outcome"] == o for r in v)
med = lambda v, k: statistics.median(r[k] for r in v)
line("Runs", lambda v: str(n(v)))
line("Correct (lint clean, same behaviour)", lambda v: f"{cnt(v, 'correct')} of {n(v)}")
line("Lint clean, cosmetic rewrites only", lambda v: f"{cnt(v, 'cosmetic_only')} of {n(v)}")
line("Lint clean, behaviour changed", lambda v: f"{cnt(v, 'changed_behaviour')} of {n(v)}")
line("Still broken", lambda v: f"{cnt(v, 'still_broken')} of {n(v)}")
line("Median input tokens", lambda v: f"{med(v, 'tokens_in'):,.0f}")
line("Median output tokens", lambda v: f"{med(v, 'tokens_out'):,.0f}")
line("Total tokens", lambda v: f"{sum(r['tokens_in'] + r['tokens_out'] for r in v):,}")
line("Median seconds", lambda v: f"{med(v, 'seconds'):.1f}")
line("Max seconds", lambda v: f"{max(r['seconds'] for r in v):.1f}")
line("Model calls (median)", lambda v: f"{med(v, 'calls'):.0f}")
line("Failed tool calls (total)", lambda v: str(sum(r["tool_errors"] for r in v)))
line("Identical failed call repeated", lambda v: str(sum(r.get("repeats", 0) for r in v)))

print("\nBy break type (correct / runs):")
for ver, v in by_v.items():
    k = defaultdict(lambda: [0, 0])
    for r in v:
        k[r["kind"]][1] += 1
        k[r["kind"]][0] += r["outcome"] == "correct"
    print(f"  {ver}: " + ", ".join(f"{kind} {a}/{b}" for kind, (a, b) in sorted(k.items())))

print("\nCases that are not correct in every run:")
for ver, v in by_v.items():
    per = defaultdict(list)
    for r in v:
        per[r["case"]].append(r["outcome"])
    for case, outs in sorted(per.items()):
        if any(o != "correct" for o in outs):
            print(f"  {ver} {case}: {dict(Counter(outs))}")

print("\nSilent changes (lint clean, behaviour changed):")
for r in rows:
    if r["outcome"] in ("changed_behaviour", "cosmetic_only"):
        print(f"  {r['version']} {r['case']} run {r['run']} [{r['outcome']}]:")
        for c in r["changes"][:4]:
            print(f"     {c}")

tools = Counter((r["version"], x["tool"], x["ok"]) for r in rows for x in r["log"] if "tool" in x)
if tools:
    print("\nTool calls (version, tool, ok): count")
    for k, c in sorted(tools.items()):
        print(f"  {k}: {c}")
