"""Export recorded runs to the replay site's data files (docs/data/).

usage: python export_site.py out/rec2-a.jsonl [out/rec2-b.jsonl ...] [--out docs/data]

Runs are judged again with the current referee. Four of the nine workflows aren't public yet: for those, only node
names, field paths and fixed tool messages are kept. Node contents, free text the model wrote (submit summaries, raw
invalid replies), any argument other than a name or path, the expression quoted in lint messages and the values in
referee change lines are replaced by a placeholder, and the export stops if any piece of private text is left.

Each (case, version, run) may appear only once across the input files; case files left over from an older export
are removed, so nothing stale stays published.
"""
import argparse
import json
import re
import statistics
from collections import defaultdict
from pathlib import Path

from cases import HERE, all_cases, errors, walk
from referee import canon, judge


def jsonl_open(p):
    """Plain or gzipped JSONL (the published results are .jsonl.gz)."""
    import gzip
    return gzip.open(p, "rt") if str(p).endswith(".gz") else open(p)


PUBLIC = {"support-assistant", "lead-qualifier", "inbox-triage", "invoice-extractor", "booking-agent"}
VERSIONS = {
    "v1": {"title": "v1 · paste the JSON", "what": "The usual way: the whole workflow and the errors go in, the whole workflow comes back."},
    "v2": {"title": "v2 · small tools", "what": "List nodes, read one node, replace text, rename, and a submit the linter can refuse."},
    "v3": {"title": "v3 · field paths", "what": "Edit one field by its path; an identical failed call is refused the second time."},
    "v4": {"title": "v4 · edit inside fields", "what": "Edit text inside a field; long fields can't be rewritten whole; old tool results shortened."},
    "v5": {"title": "v5 · connections + guard", "what": "Sees and fixes connections, suggests the closest node name, refuses self-loops, deleted nodes and type changes."},
    "v4t": {"title": "v4 + thinking", "what": "v4 with the model's thinking turned on."},
    "v5t": {"title": "v5 + thinking", "what": "v5 with the model's thinking turned on."},
    "v6": {"title": "v6 · errors that name the fix", "what": "Each lint error carries the exact fix (rename back, retarget a connection, the field path); never returns a repair its own submit refused."},
    "v6t": {"title": "v6 + thinking", "what": "v6 with the model's thinking turned on."},
    "v7": {"title": "v7 · exact values + literal-text guard", "what": "Hints quote the field's exact current value; submit refuses a repair that changed text outside {{ }} or left whitespace or a stray bracket after the last }}."},
}
SETS = {
    "tuned": {"title": "Tuned set", "what": "24 broken workflows. Every change from v2 to v4 was made while looking at these."},
    "heldout": {"title": "Held-out set 1", "what": "30 cases v1–v4 never saw, including a new kind of break (a connection to a misspelt node). v5 was built from v4's failures here."},
    "heldout2": {"title": "Held-out set 2", "what": "58 cases generated after v5 was frozen, including three kinds of break no version was designed for. v6 was built from v5's failures here."},
    "heldout4": {"title": "Held-out set 4", "what": "51 cases generated after v7 was frozen: two swapped letters, a lost ], a trailing space on a connection target and a new pair of breaks. No version was built while looking at it."},
    "heldout3": {"title": "Held-out set 3", "what": "66 cases generated after v6 was frozen: misspellings that drop a letter, an invisible trailing space, a lost quote and a new pair of breaks. v7 was built from v6's silent changes here and on the earlier sets."},
}
# Tool arguments shown for private workflows: node names, field paths and flags. Everything else (submit summaries,
# raw invalid replies, old/new/value text, rename_source's old/new) becomes "[N characters hidden]".
SHOW_ARGS = {"name", "node", "path", "new_name", "update_references", "from", "old_target", "new_target", "chars"}
# n8n_lint's broken-expression message ends with the expression's first 40 characters, plus "…" if it is longer.
# Tried in order: exactly 40 characters and "…" (the cut case, even when the expression itself contains "…"); a
# shorter snippet up to what follows it in a tool result; else the next 40 characters (hides a little too much).
SNIPPET = re.compile(r'(Expression with (?:no closing \}\}|an unclosed quote|an unclosed "[(\[{]"|an unexpected "[)\]}]"): )'
                     r'(?:.{40}…|.{0,40}?(?=\n- |\n    suggested fix:|\nDo something different\.|\Z)|.{0,40})', re.S)
# v7's hints quote a field's exact value, and its submit can quote the end of an expression.
V7_TEXT = re.compile(r'(its exact current value is |a closing bracket was left outside \{\{ \}\}: )"(?:[^"\\]|\\.)*"')
W = 25  # pieces of private text this long must not reach the site


def slug(case_id):
    tag = "-h4" if case_id.endswith("****") else "-h3" if case_id.endswith("***") else "-h2" if case_id.endswith("**") else "-h1" if case_id.endswith("*") else ""
    return re.sub(r"[^a-z0-9]+", "-", case_id.lower()).strip("-") + tag


def hide_snippets(text):
    if not isinstance(text, str):
        return text
    return V7_TEXT.sub(r"\1[text hidden]", SNIPPET.sub(r"\1[expression hidden]", text))


def hidden(v):
    n = len(v) if isinstance(v, str) else len(json.dumps(v, ensure_ascii=False))
    return f"[{n} character{'' if n == 1 else 's'} hidden]"


def redact_step(step, private):
    if not private:
        return step
    s = dict(step)
    if s["tool"] in ("get_node", "get_field") and s["ok"]:
        s["result"] = f"[hidden: this workflow isn't public yet; {len(step.get('result') or '')} characters]"
    else:
        s["result"] = hide_snippets(s.get("result"))
    if isinstance(s.get("args"), dict):  # allowlist: names, paths and flags only
        s["args"] = {k: v if k in SHOW_ARGS and isinstance(v, (str, bool, int, float, type(None))) else hidden(v)
                     for k, v in s["args"].items()}
    return s


def redact_change(change, private, names=()):
    """Keep where a change is, never its values. Node names can contain ": " ("Section: tools"), so a known node
    name is matched first and the path ends at the first ": " after it."""
    if not private or change == "node id changed":
        return change
    start = next((6 + len(n) for n in sorted(names, key=len, reverse=True)
                  if change.startswith((f"nodes.{n}.", f"nodes.{n}:"))), 0)
    k = change.find(": ", start)
    if k < 0:
        return "changed (values hidden)"
    return change if change[k + 2:] in ("added", "removed") else f"{change[:k]}: changed (values hidden)"


def windows(strings):
    """Every W-character piece of each string, as written and JSON-escaped (referee lines use json.dumps)."""
    out = set()
    for s in strings:
        for f in {s, json.dumps(s)[1:-1], json.dumps(s, ensure_ascii=False)[1:-1]}:
            out.update(f[i:i + W] for i in range(len(f) - W + 1))
    return out


def texts(wf):
    """Every string in a workflow, also in the form referee.py prints (canon: references by id, no whitespace)."""
    nodes, conns, rest = canon(wf)
    return {s for obj in (wf, [nodes, conns, rest]) for _, s in walk(obj)}


def private_pieces(cases):
    """Pieces of private text that may not be published: not in a public workflow (or a broken copy of one), not
    in lint.mjs (the published checker, which the weekly check's Code node is built from), not a node type or name."""
    public, private, names = set(), set(), set()
    for c in cases.values():
        is_public = c["id"].split(":")[0] in PUBLIC
        for wf in (c["original"], c["broken"]):
            strings = texts(wf)
            public |= {n["type"] for n in wf["nodes"]}
            if is_public:
                public |= strings
            else:
                private |= {s for s in strings if len(s) > W}
                names |= {n["name"] for n in wf["nodes"]} | set(wf.get("connections") or {})
    lint_mjs = HERE / "docs" / "lib" / "lint.mjs"
    if lint_mjs.exists():
        public.add(lint_mjs.read_text())
    return windows(private) - windows(public) - windows(names)


def check_private(detail, pieces):
    left = {h[i:i + W] for _, h in walk(detail) for i in range(len(h) - W + 1)} & pieces
    if left:
        raise SystemExit(f"{detail['id']}: private text would be published, e.g. {sorted(left)[:3]}; fix the redaction")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("files", nargs="+")
    p.add_argument("--out", default="docs/data")
    a = p.parse_args()
    cases = {c["id"]: c for c in all_cases()}
    runs = defaultdict(lambda: defaultdict(list))
    seen = {}
    for f in a.files:
        for line in jsonl_open(f):
            r = json.loads(line)
            key = (r["case"], r["version"], r["run"])
            if key in seen:  # e.g. dev-v5.jsonl next to rec2.jsonl: counts would double and replays pick one at random
                raise SystemExit(f"{f}: {key} is already in {seen[key]}; export each recorded run once")
            seen[key] = f
            c = cases[r["case"]]
            r["outcome"], r["lint_errors_after"], r["changes"] = judge(c["original"], r["fixed"])
            runs[r["case"]][r["version"]].append(r)
    out = Path(a.out)
    (out / "cases").mkdir(parents=True, exist_ok=True)
    index = {"model": "Qwen 122B on a self-hosted vLLM server", "versions": VERSIONS, "sets": SETS, "cases": []}
    pieces = private_pieces(cases)
    written = set()
    for cid, c in cases.items():
        if cid not in runs:
            continue
        wf_name = cid.split(":")[0]
        private = wf_name not in PUBLIC
        names = [n["name"] for n in c["original"]["nodes"]]
        lint_before = [f"[{f.code}] {f.node}: {f.message}" for f in errors(c["broken"])]
        detail = {"id": cid, "set": c["set"], "kind": c["kind"], "what": c["what"], "workflow": wf_name,
                  "private": private, "lint_before": [hide_snippets(x) for x in lint_before] if private else lint_before,
                  "runs": {}}
        summary = {}
        for v, rs in sorted(runs[cid].items()):
            rs.sort(key=lambda r: r["run"])
            detail["runs"][v] = [{
                "run": r["run"], "outcome": r["outcome"], "seconds": r["seconds"], "calls": r["calls"],
                "tokens_in": r["tokens_in"], "tokens_out": r["tokens_out"], "tool_errors": r["tool_errors"],
                "repeats": r.get("repeats", 0),
                "changes": [redact_change(x, private, names) for x in r["changes"]],
                "steps": [redact_step(s, private) for s in r["log"]],
            } for r in rs]
            summary[v] = {"outcomes": [r["outcome"] for r in rs],
                          "tokens_med": statistics.median(r["tokens_in"] + r["tokens_out"] for r in rs),
                          "seconds_med": statistics.median(r["seconds"] for r in rs)}
        if private:
            check_private(detail, pieces)
        f = f"cases/{slug(cid)}.json"
        (out / f).write_text(json.dumps(detail, ensure_ascii=False, separators=(",", ":")))
        written.add(f)
        index["cases"].append({"id": cid, "set": c["set"], "kind": c["kind"], "what": c["what"], "workflow": wf_name,
                               "private": private, "errors_before": len(lint_before), "file": f, "summary": summary})
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1))
    stale = [p for p in (out / "cases").glob("*.json") if f"cases/{p.name}" not in written]
    for p in stale:  # from an older export (maybe with other cases, or older redaction rules)
        p.unlink()
    n = sum(len(x) for v in runs.values() for x in v.values())
    print(f"{len(index['cases'])} cases, {n} runs -> {out}" + (f" ({len(stale)} old case files removed)" if stale else ""))


if __name__ == "__main__":
    main()
