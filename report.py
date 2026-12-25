"""Every number the post, the video and the site quote, from the recorded runs: python report.py > out/report.json

Recording 1 (24 Dec): out/final.jsonl (v1-v4, tuned) + out/heldout.jsonl (v1, v4, held-out set 1).
Recording 2 (25 Dec): out/rec2.jsonl (v1-v5 on tuned, held-out 1, held-out 2) + out/rec2-think.jsonl (v4t, v5t)
                      + out/rec2-v6.jsonl (v6 on its development sets, if present).
Recording 3 (25 Dec): out/rec3.jsonl (v1-v6 and v6t on held-out set 3).
Recording 4 (25 Dec): out/rec4.jsonl (v1-v7 on held-out set 4; v7 was frozen before the set was written).
Every run is judged again with the current referee.
"""
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from cases import all_cases
from referee import judge


def jsonl_open(p):
    """Plain or gzipped JSONL (the published results are .jsonl.gz)."""
    import gzip
    return gzip.open(p, "rt") if str(p).endswith(".gz") else open(p)


OUT = Path(__file__).parent / "out"
PRICE_IN, PRICE_OUT = 0.26, 2.08          # $ per million tokens, OpenRouter's listed price for Qwen3.5-122B-A10B
ORIG = {c["id"]: c["original"] for c in all_cases()}


def load(*names):
    rows = []
    for n in names:
        p = OUT / n
        if p.exists():
            for line in jsonl_open(p):
                r = json.loads(line)
                r["outcome"], r["lint_errors_after"], r["changes"] = judge(ORIG[r["case"]], r["fixed"])
                r["set"] = r.get("set") or ("heldout" if r["case"].endswith("*") else "tuned")
                rows.append(r)
    return rows


def rstrip_exprs(obj):
    """Drop whitespace after the last }} of every expression: the slip behind most silent changes in v4-v6."""
    if isinstance(obj, dict):
        return {k: rstrip_exprs(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [rstrip_exprs(v) for v in obj]
    if isinstance(obj, str) and obj.startswith("=") and obj.rstrip().endswith("}}"):
        return obj.rstrip()
    return obj


def space_only(r):
    """A silent change that is nothing but whitespace left after the closing }} of an expression."""
    return r["outcome"] == "changed_behaviour" and judge(ORIG[r["case"]], rstrip_exprs(r["fixed"]))[0] in ("correct", "cosmetic_only")


def cost(r):
    return r["tokens_in"] / 1e6 * PRICE_IN + r["tokens_out"] / 1e6 * PRICE_OUT


def card(rs):
    n = len(rs)
    if not n:
        return None
    o = Counter(r["outcome"] for r in rs)
    med = lambda k: round(statistics.median(r[k] for r in rs), 2)
    return {
        "runs": n, "correct": o["correct"], "cosmetic_only": o["cosmetic_only"],
        "changed_behaviour": o["changed_behaviour"], "still_broken": o["still_broken"],
        "changed_only_space_after_braces": sum(space_only(r) for r in rs),
        "lint_clean": n - o["still_broken"],
        "median_tokens_in": med("tokens_in"), "median_tokens_out": med("tokens_out"),
        "total_tokens": sum(r["tokens_in"] + r["tokens_out"] for r in rs),
        "median_seconds": med("seconds"), "max_seconds": max(r["seconds"] for r in rs),
        "median_calls": med("calls"), "failed_tool_calls": sum(r["tool_errors"] for r in rs),
        "repeated_failed_calls": sum(r.get("repeats", 0) for r in rs),
        "median_cost_usd": round(statistics.median(cost(r) for r in rs), 5),
        "total_cost_usd": round(sum(cost(r) for r in rs), 3),
        "by_kind": {k: f"{sum(r['outcome'] == 'correct' for r in rs if r['kind'] == k)}/{sum(1 for r in rs if r['kind'] == k)}"
                    for k in sorted({r["kind"] for r in rs})},
        "worst_run": max(({"case": r["case"], "tokens_in": r["tokens_in"], "tokens_out": r["tokens_out"], "seconds": r["seconds"]}
                          for r in rs), key=lambda x: x["tokens_in"] + x["tokens_out"]),
    }


def table(rows):
    out = defaultdict(dict)
    for (s, v), rs in sorted(group(rows).items()):
        out[s][v] = card(rs)
    return out


def group(rows):
    g = defaultdict(list)
    for r in rows:
        g[(r["set"], r["version"])].append(r)
    return g


def agreement(a, b):
    """How often the same (case, version, run) got the same outcome in two recordings."""
    ka = {(r["case"], r["version"], r["run"]): r["outcome"] for r in a}
    kb = {(r["case"], r["version"], r["run"]): r["outcome"] for r in b}
    common = sorted(set(ka) & set(kb))
    same = sum(ka[k] == kb[k] for k in common)
    per_case_a = defaultdict(set)
    for (c, v, _), o in ka.items():
        per_case_a[(c, v)].add(o)
    within = sum(len(x) == 1 for x in per_case_a.values())
    return {"compared": len(common), "same_outcome": same,
            "cases_identical_across_3_runs_rec1": f"{within}/{len(per_case_a)}"}


def main():
    rec1 = load("final.jsonl", "heldout.jsonl")
    rec2 = load("rec2.jsonl")
    think = load("rec2-think.jsonl")
    v6dev = load("rec2-v6.jsonl")
    rec3 = load("rec3.jsonl")
    rec4 = load("rec4.jsonl")
    allrows = rec1 + rec2 + think + v6dev + rec3 + rec4
    rep = {
        "price_per_million": {"input": PRICE_IN, "output": PRICE_OUT},
        "runs": {"recording1": len(rec1), "recording2": len(rec2) + len(think) + len(v6dev), "recording3": len(rec3),
                 "recording4": len(rec4), "total": len(allrows)},
        "tokens_total": sum(r["tokens_in"] + r["tokens_out"] for r in allrows),
        "recording1": table(rec1),
        "recording2": table(rec2 + v6dev),
        "thinking": table(think),
        "recording3": table(rec3),
        "recording4": table(rec4),
        "reproducibility_rec1_vs_rec2": agreement(rec1, [r for r in rec2 if r["version"] in ("v1", "v2", "v3", "v4")
                                                         and r["set"] in ("tuned", "heldout")]),
    }
    model_swaps = [r for r in allrows if any(".model" in c and "->" in c for c in r["changes"])]
    rep["model_swaps"] = [{"case": r["case"], "version": r["version"], "run": r["run"],
                           "change": next(c for c in r["changes"] if ".model" in c)} for r in model_swaps]
    json.dump(rep, sys.stdout, indent=1, default=str)


if __name__ == "__main__":
    main()
