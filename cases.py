"""Broken n8n workflows with a known answer: each case is one of our real workflows with one realistic break.

rename  a node renamed outside the editor; expressions and connections still use the old name
expr    an expression that lost its closing }}
typo    one reference to another node with the wrong capitalisation
"""
import copy
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import n8n_lint  # noqa: E402  (copy of factory/kit/n8n-lint/n8n_lint.py, kept in sync by its sync_copies.sh)
from n8n_lint import NODE_REF  # noqa: E402

# Real workflows the cases are built from. Missing files are skipped, so the public repo (which has only
# the public ones) builds a subset of the same cases.
WORKFLOWS = [
    "support-assistant.json",
    "lead-qualifier.json",
    "daily-health.json",
    "error-alert.json",
    "inbox-triage.json",
    "invoice-extractor.json",
    "booking-agent.json",
    "weekly-workflow-check.json",
    "ai-booking-agent.json",
]


def errors(wf):
    return [f for f in n8n_lint.lint(wf) if f.severity == "error"]


def walk(obj, path=()):
    """Yield (path, string) for every string in a JSON value."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, path + (i,))
    elif isinstance(obj, str):
        yield path, obj


def set_at(obj, path, value):
    for p in path[:-1]:
        obj = obj[p]
    obj[path[-1]] = value


def real_nodes(wf):
    return [n for n in wf["nodes"] if n["type"] != "n8n-nodes-base.stickyNote"]


def ref_counts(wf):
    counts = {n["name"]: 0 for n in wf["nodes"]}
    for n in wf["nodes"]:
        for _, s in walk(n.get("parameters", {})):
            for m in NODE_REF.finditer(s):
                if m.group(2) in counts:
                    counts[m.group(2)] += 1
    for src, by_type in wf.get("connections", {}).items():
        counts[src] = counts.get(src, 0) + 1
        for outputs in by_type.values():
            for branch in outputs or []:
                for c in branch or []:
                    counts[c["node"]] = counts.get(c["node"], 0) + 1
    return counts


def break_rename(wf, heldout=False):
    counts = ref_counts(wf)
    ranked = sorted((n["name"] for n in real_nodes(wf)), key=lambda x: (counts.get(x, 0), x), reverse=True)
    name = ranked[1] if heldout and len(ranked) > 1 else ranked[0]
    w = copy.deepcopy(wf)
    next(n for n in w["nodes"] if n["name"] == name)["name"] = name + " v2"
    return w, f'renamed "{name}" to "{name} v2"'


def break_expr(wf, heldout=False):
    cands = []
    for i, n in enumerate(wf["nodes"]):
        for path, s in walk(n.get("parameters", {})):
            if s.startswith("=") and s.rstrip().endswith("}}") and n8n_lint.expression_problem(s) is None:
                cands.append((i, path, s))
    start = len(cands) // 4 if heldout else len(cands) // 2
    if heldout and start == len(cands) // 2:
        start = max(0, start - 1)
    for i, path, s in cands[start:] + cands[:start]:
        w = copy.deepcopy(wf)
        k = s.rstrip().rfind("}}")
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 2:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed the closing }}}} from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_typo(wf, heldout=False):
    names = {n["name"] for n in wf["nodes"]}
    cands = []
    for i, n in enumerate(wf["nodes"]):
        for path, s in walk(n.get("parameters", {})):
            for m in NODE_REF.finditer(s):
                if m.group(2) in names:
                    cands.append((i, path, s, m))
    if heldout:  # a reference to some node other than the most referenced one
        top = max(names, key=lambda x: (ref_counts(wf).get(x, 0), x))
        cands = [c for c in cands if c[3].group(2) != top]
    for i, path, s, m in cands[len(cands) // 2:] + cands[: len(cands) // 2]:
        ref = m.group(2)
        bad = ref.lower() if ref != ref.lower() else ref.title()
        if bad in names or bad == ref:
            continue
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[: m.start(2)] + bad + s[m.end(2):])
        return w, f'changed a reference in "{wf["nodes"][i]["name"]}" from "{ref}" to "{bad}"'
    return None


def break_conn(wf, heldout=True):
    """Held-out only: one connection points at a node name with the wrong capitalisation."""
    names = {n["name"] for n in wf["nodes"]}
    targets = [(src, t, oi, bi, ci) for src, by_type in wf.get("connections", {}).items()
               for t, outs in by_type.items() for oi, b in enumerate(outs or []) for bi, c in enumerate(b or [])
               for ci in [c["node"]]]
    for src, t, oi, bi, dst in targets[len(targets) // 2:] + targets[: len(targets) // 2]:
        bad = dst.lower() if dst != dst.lower() else dst.title()
        if bad in names or bad == dst:
            continue
        w = copy.deepcopy(wf)
        w["connections"][src][t][oi][bi]["node"] = bad
        return w, f'changed the connection {src} -> {dst} to point at "{bad}"'
    return None


def cases(heldout=False):
    """heldout: cases built from different targets, never used while changing the agent."""
    tuned = {json.dumps(c["broken"], sort_keys=True) for c in cases()} if heldout else set()
    out = []
    kinds = (("rename", break_rename), ("expr", break_expr), ("typo", break_typo))
    if heldout:
        kinds += (("conn", break_conn),)
    for rel in WORKFLOWS:
        path = HERE / "workflows" / rel
        if not path.exists():
            continue
        wf = json.loads(path.read_text())
        assert not errors(wf), rel
        for kind, fn in kinds:
            r = fn(wf, heldout) if heldout else fn(wf)
            if r and json.dumps(r[0], sort_keys=True) not in tuned:
                broken, what = r
                out.append({"id": f"{Path(rel).stem}:{kind}" + ("*" if heldout else ""), "kind": kind, "what": what,
                            "original": wf, "broken": broken})
    return out


if __name__ == "__main__":
    for c in cases(heldout="--heldout" in sys.argv):
        print(f'{c["id"]:<40} {len(errors(c["broken"])):>2} errors  {c["what"]}')
