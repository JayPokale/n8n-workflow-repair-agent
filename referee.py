"""Second referee: compare a repaired workflow with the original it was broken from.

The linter only says whether the workflow is valid. This says whether it still does the same thing.
Node names are mapped through node ids, so renaming a node back and updating every reference to the
new name both count as correct. Whitespace inside expressions and node positions are ignored.
"""
import json
import re

from cases import NODE_REF, errors

IGNORED_NODE_KEYS = {"name", "position", "id"}


JS_ESCAPE = re.compile(r"(?:\\u[0-9a-fA-F]{4})+")


def js_unescape(s):
    """Decode \\uXXXX runs (surrogate pairs included), as JavaScript does inside a string literal."""
    return JS_ESCAPE.sub(lambda m: m.group(0).encode().decode("unicode_escape").encode("utf-16", "surrogatepass")
                         .decode("utf-16"), s)


def canon_strings(obj, names, loose=False):
    """Replace node names inside expression references with stable ids. loose: also decode JavaScript
    escapes inside expressions, which evaluate to the same text at run time."""
    if isinstance(obj, dict):
        return {k: canon_strings(v, names, loose) for k, v in obj.items()}
    if isinstance(obj, list):
        return [canon_strings(v, names, loose) for v in obj]
    if isinstance(obj, str):
        s = NODE_REF.sub(lambda m: m.group(0).replace(m.group(2), "#" + names.get(m.group(2), "?" + m.group(2))), obj)
        if s.startswith("="):
            s = re.sub(r"\s+", "", js_unescape(s) if loose else s)
        return s
    return obj


def canon(wf, loose=False):
    """loose: ignore sticky notes (comments on the canvas) and escape-only rewrites."""
    id_of = {n["name"]: n.get("id", n["name"]) for n in wf.get("nodes", [])}
    nodes = {id_of[n["name"]]: canon_strings({k: v for k, v in n.items() if k not in IGNORED_NODE_KEYS}, id_of, loose)
             for n in wf.get("nodes", []) if not (loose and n.get("type") == "n8n-nodes-base.stickyNote")}
    conns = {}
    for src, by_type in (wf.get("connections") or {}).items():
        conns[id_of.get(src, "?" + src)] = {
            t: [[{**c, "node": id_of.get(c.get("node"), "?" + str(c.get("node")))} for c in (b or [])] for b in (outs or [])]
            for t, outs in (by_type or {}).items()}
    rest = {k: v for k, v in wf.items() if k not in ("nodes", "connections", "pinData", "meta", "id", "versionId")}
    return nodes, conns, rest


def diff(a, b, path="", out=None, limit=20):
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a:
                out.append(f"{path}.{k}: added")
            elif k not in b:
                out.append(f"{path}.{k}: removed")
            else:
                diff(a[k], b[k], f"{path}.{k}", out, limit)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{i}]", out, limit)
    elif a != b:
        short = lambda v: (json.dumps(v)[:60] + "…") if len(json.dumps(v)) > 60 else json.dumps(v)
        out.append(f"{path}: {short(a)} -> {short(b)}")
    return out


def match_ids(original, fixed):
    """A node whose id changed but whose name (or renamed name) and type match is the same node.
    Returns a copy of fixed with original ids restored, and how many ids were restored."""
    fixed = json.loads(json.dumps(fixed))
    orig_ids = {n.get("id") for n in original["nodes"]}
    fixed_ids = {n.get("id") for n in fixed.get("nodes", [])}
    restored = 0
    for n in original["nodes"]:
        if n.get("id") in fixed_ids:
            continue
        for m in fixed.get("nodes", []):
            if m.get("id") not in orig_ids and m.get("type") == n.get("type") and m.get("name") in (n["name"], n["name"] + " v2"):
                m["id"] = n.get("id")
                restored += 1
                break
    return fixed, restored


def judge(original, fixed):
    """Return (outcome, lint_errors_left, silent_changes)."""
    left = len(errors(fixed))
    fixed, ids_changed = match_ids(original, fixed)
    names = {n.get("id"): n["name"] for n in original["nodes"]}
    (n1, c1, r1), (n2, c2, r2) = canon(original), canon(fixed)
    changes = [c.replace("." + i, "." + names.get(i, i), 1) if (i := c.split(".")[1] if c.count(".") else "") else c
               for c in diff(n1, n2, "nodes")] + diff(c1, c2, "connections") + diff(r1, r2, "workflow")
    if left:
        return "still_broken", left, changes
    if not changes:
        return ("correct" if not ids_changed else "cosmetic_only"), 0, (["node id changed"] * ids_changed)
    (n1, c1, r1), (n2, c2, r2) = canon(original, True), canon(fixed, True)
    real = diff(n1, n2, "nodes") + diff(c1, c2, "connections") + diff(r1, r2, "workflow")
    return ("cosmetic_only" if not real else "changed_behaviour"), 0, changes


if __name__ == "__main__":
    import copy
    from cases import cases

    for c in cases():
        o, b = c["original"], c["broken"]
        assert judge(o, o) == ("correct", 0, []), c["id"]
        assert judge(o, b)[0] == "still_broken", c["id"]
        if c["kind"] == "rename":  # renaming back must count as correct
            fixed = copy.deepcopy(b)
            for n in fixed["nodes"]:
                if n["name"].endswith(" v2"):
                    n["name"] = n["name"][:-3]
            assert judge(o, fixed) == ("correct", 0, []), (c["id"], judge(o, fixed))
    print("referee self-test ok")
