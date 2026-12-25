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


# ---------------------------------------------------------------- held-out set 2 (generated after v5 was frozen)
# Other targets again, plus three kinds of break that no version was designed for: an expression that lost a
# closing ")", a connection filed under a misspelt source name, and two breaks at once.

def rotate(items, frac):
    k = int(len(items) * frac)
    return items[k:] + items[:k]


def break_rename2(wf):
    counts = ref_counts(wf)
    ranked = sorted((n["name"] for n in real_nodes(wf)), key=lambda x: (counts.get(x, 0), x), reverse=True)
    if len(ranked) < 3:
        return None
    name = ranked[2]
    w = copy.deepcopy(wf)
    next(n for n in w["nodes"] if n["name"] == name)["name"] = name + " (copy)"
    return w, f'renamed "{name}" to "{name} (copy)"'


def break_expr2(wf):
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and s.rstrip().endswith("}}") and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.75):
        w = copy.deepcopy(wf)
        k = s.rstrip().rfind("}}")
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 2:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed the closing }}}} from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_paren(wf):
    """New kind: the last ')' inside an expression is gone."""
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and ")" in s and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.5):
        k = s.rfind(")")
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 1:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed a closing ")" from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_typo2(wf):
    names = {n["name"] for n in wf["nodes"]}
    counts = ref_counts(wf)
    ranked = sorted(names, key=lambda x: (counts.get(x, 0), x), reverse=True)
    cands = [(i, path, s, m) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             for m in NODE_REF.finditer(s) if m.group(2) in names and m.group(2) not in ranked[:1]]
    for i, path, s, m in rotate(cands, 0.25):
        ref = m.group(2)
        bad = ref.upper() if ref != ref.upper() else ref.lower()
        if bad in names or bad == ref:
            continue
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[: m.start(2)] + bad + s[m.end(2):])
        return w, f'changed a reference in "{wf["nodes"][i]["name"]}" from "{ref}" to "{bad}"'
    return None


def break_conn2(wf):
    names = {n["name"] for n in wf["nodes"]}
    targets = [(src, t, oi, bi, c["node"]) for src, by_type in wf.get("connections", {}).items()
               for t, outs in by_type.items() for oi, b in enumerate(outs or []) for bi, c in enumerate(b or [])]
    for src, t, oi, bi, dst in rotate(targets, 0.25):
        bad = dst.upper() if dst != dst.upper() else dst.lower()
        if bad in names or bad == dst:
            continue
        w = copy.deepcopy(wf)
        w["connections"][src][t][oi][bi]["node"] = bad
        return w, f'changed the connection {src} -> {dst} to point at "{bad}"'
    return None


def break_src(wf):
    """New kind: one node's outgoing connections are filed under a misspelt version of its name."""
    names = {n["name"] for n in wf["nodes"]}
    for src in rotate(list(wf.get("connections", {})), 0.5):
        bad = src.lower() if src != src.lower() else src.upper()
        if bad in names or bad == src:
            continue
        w = copy.deepcopy(wf)
        w["connections"] = {(bad if k == src else k): v for k, v in w["connections"].items()}
        return w, f'filed the connections of "{src}" under "{bad}"'
    return None


def break_combo(wf):
    """New kind: two breaks at once (a renamed node and a broken expression)."""
    r1 = break_rename2(wf) or break_rename(wf)
    if not r1:
        return None
    r2 = break_expr2(r1[0])
    if not r2:
        return None
    return r2[0], r1[1] + "; " + r2[1]


# ---------------------------------------------------------------- held-out set 3 (generated after v6 was frozen)
# Other targets again, misspellings that drop a letter instead of changing case, an invisible trailing space in a
# connection's source name, an expression that lost a closing quote, and a different pair of breaks at once.

def drop_letter(name):
    """'Settings' -> 'Setings': drop the first doubled letter, else the middle letter."""
    for k in range(1, len(name)):
        if name[k] == name[k - 1] and name[k].isalpha():
            return name[:k] + name[k + 1:]
    k = len(name) // 2
    return name[:k] + name[k + 1:] if len(name) > 3 else None


def break_rename3(wf):
    counts = ref_counts(wf)
    linked = {src for src, _, _, _ in _each_conn(wf)} | {c["node"] for _, _, _, c in _each_conn(wf)}
    ranked = sorted((n["name"] for n in real_nodes(wf) if n["name"] in linked), key=lambda x: (counts.get(x, 0), x))
    if not ranked:
        return None
    name = ranked[len(ranked) // 2]
    w = copy.deepcopy(wf)
    next(n for n in w["nodes"] if n["name"] == name)["name"] = name + "1"
    return w, f'renamed "{name}" to "{name}1" (the way n8n names a duplicate)'


def _each_conn(wf):
    for src, by_type in wf.get("connections", {}).items():
        for t, outs in by_type.items():
            for oi, b in enumerate(outs or []):
                for c in b or []:
                    yield src, t, oi, c


def break_expr3(wf):
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and s.rstrip().endswith("}}") and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.1):
        w = copy.deepcopy(wf)
        k = s.rstrip().rfind("}}")
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 2:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed the closing }}}} from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_paren3(wf):
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and ")" in s and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.1):
        k = s.find(")")
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 1:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed the first closing ")" from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_quote(wf):
    """New kind: an expression lost a closing quote."""
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and "'" in s and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.5):
        k = s.rfind("'")
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 1:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed a closing quote from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_typo3(wf):
    names = {n["name"] for n in wf["nodes"]}
    counts = ref_counts(wf)
    top = max(names, key=lambda x: (counts.get(x, 0), x))
    cands = [(i, path, s, m) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             for m in NODE_REF.finditer(s) if m.group(2) in names and m.group(2) != top]
    for i, path, s, m in rotate(cands, 0.6):
        ref, bad = m.group(2), drop_letter(m.group(2))
        if not bad or bad in names:
            continue
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[: m.start(2)] + bad + s[m.end(2):])
        return w, f'misspelt a reference in "{wf["nodes"][i]["name"]}": "{bad}" instead of "{ref}"'
    return None


def break_conn3(wf):
    names = {n["name"] for n in wf["nodes"]}
    targets = [(src, t, oi, bi, c["node"]) for src, by_type in wf.get("connections", {}).items()
               for t, outs in by_type.items() for oi, b in enumerate(outs or []) for bi, c in enumerate(b or [])]
    for src, t, oi, bi, dst in rotate(targets, 0.75):
        bad = drop_letter(dst)
        if not bad or bad in names:
            continue
        w = copy.deepcopy(wf)
        w["connections"][src][t][oi][bi]["node"] = bad
        return w, f'misspelt the connection {src} -> {dst}: it points at "{bad}"'
    return None


def break_space(wf):
    """New kind: one node's connections are filed under its name plus an invisible trailing space."""
    names = {n["name"] for n in wf["nodes"]}
    for src in rotate(list(wf.get("connections", {})), 0.25):
        bad = src + " "
        if bad in names:
            continue
        w = copy.deepcopy(wf)
        w["connections"] = {(bad if k == src else k): v for k, v in w["connections"].items()}
        return w, f'filed the connections of "{src}" under "{src} " (a trailing space)'
    return None


def break_combo3(wf):
    """New pair: a misspelt connection target plus an expression that lost a ')'."""
    r1 = break_conn3(wf)
    if not r1:
        return None
    r2 = break_paren3(r1[0])
    if not r2:
        return None
    return r2[0], r1[1] + "; " + r2[1]


# ---------------------------------------------------------------- held-out set 4 (generated after v7 was frozen)
# Other targets again, two swapped letters, a lost "]", a trailing space on a connection target, and a pair of breaks
# not seen before (a misspelt reference plus a lost "}}").

def swap_letters(name):
    """'Settings' -> 'Settigns': swap two different adjacent letters near the middle."""
    for k in list(range(len(name) // 2, len(name) - 1)) + list(range(1, len(name) // 2)):
        a, b = name[k], name[k + 1]
        if a.isalpha() and b.isalpha() and a.lower() != b.lower():
            return name[:k] + b + a + name[k + 2:]
    return None


def break_rename4(wf):
    counts = ref_counts(wf)
    linked = {src for src, _, _, _ in _each_conn(wf)} | {c["node"] for _, _, _, c in _each_conn(wf)}
    ranked = sorted((n["name"] for n in real_nodes(wf) if n["name"] in linked), key=lambda x: (counts.get(x, 0), x))
    if not ranked:
        return None
    name = ranked[0]
    w = copy.deepcopy(wf)
    next(n for n in w["nodes"] if n["name"] == name)["name"] = name + " - copy"
    return w, f'renamed "{name}" to "{name} - copy"'


def break_expr4(wf):
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and s.rstrip().endswith("}}") and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.4):
        w = copy.deepcopy(wf)
        k = s.rstrip().rfind("}}")
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 2:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed the closing }}}} from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_bracket(wf):
    """New kind: an expression lost a closing ']'."""
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and "]" in s and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.5):
        k = s.rfind("]")
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 1:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed a closing "]" from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_paren4(wf):
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and ")" in s and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.9):
        k = s.rfind(")")
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 1:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed a closing ")" from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_quote4(wf):
    cands = [(i, path, s) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             if s.startswith("=") and "'" in s and n8n_lint.expression_problem(s) is None]
    for i, path, s in rotate(cands, 0.15):
        k = s.find("'", s.find("'") + 1)
        if k < 0:
            continue
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[:k] + s[k + 1:])
        if len(errors(w)) > len(errors(wf)):
            return w, f'removed a quote from an expression in "{wf["nodes"][i]["name"]}"'
    return None


def break_typo4(wf):
    names = {n["name"] for n in wf["nodes"]}
    cands = [(i, path, s, m) for i, n in enumerate(wf["nodes"]) for path, s in walk(n.get("parameters", {}))
             for m in NODE_REF.finditer(s) if m.group(2) in names]
    for i, path, s, m in rotate(cands, 0.35):
        ref, bad = m.group(2), swap_letters(m.group(2))
        if not bad or bad in names:
            continue
        w = copy.deepcopy(wf)
        set_at(w["nodes"][i]["parameters"], path, s[: m.start(2)] + bad + s[m.end(2):])
        return w, f'misspelt a reference in "{wf["nodes"][i]["name"]}": "{bad}" instead of "{ref}"'
    return None


def break_conn4(wf):
    names = {n["name"] for n in wf["nodes"]}
    targets = [(src, t, oi, bi, c["node"]) for src, by_type in wf.get("connections", {}).items()
               for t, outs in by_type.items() for oi, b in enumerate(outs or []) for bi, c in enumerate(b or [])]
    for src, t, oi, bi, dst in rotate(targets, 0.6):
        bad = dst + " "
        if bad in names:
            continue
        w = copy.deepcopy(wf)
        w["connections"][src][t][oi][bi]["node"] = bad
        return w, f'the connection {src} -> {dst} points at "{dst} " (a trailing space)'
    return None


def break_combo4(wf):
    r1 = break_typo4(wf)
    if not r1:
        return None
    r2 = break_expr4(r1[0])
    if not r2:
        return None
    return r2[0], r1[1] + "; " + r2[1]


def cases(heldout=False, fresh=False, third=False, fourth=False):
    if fourth:
        seen = {json.dumps(c["broken"], sort_keys=True)
                for c in cases() + cases(heldout=True) + cases(fresh=True) + cases(third=True)}
        kinds = (("rename", break_rename4), ("expr", break_expr4), ("bracket", break_bracket), ("paren", break_paren4),
                 ("quote", break_quote4), ("typo", break_typo4), ("conn", break_conn4), ("combo", break_combo4))
        out = []
        for rel in WORKFLOWS:
            path = HERE / "workflows" / rel
            if not path.exists():
                continue
            wf = json.loads(path.read_text())
            for kind, fn in kinds:
                r = fn(wf)
                if r and json.dumps(r[0], sort_keys=True) not in seen:
                    seen.add(json.dumps(r[0], sort_keys=True))
                    out.append({"id": f"{Path(rel).stem}:{kind}****", "kind": kind, "what": r[1], "set": "heldout4",
                                "original": wf, "broken": r[0]})
        return out
    return _cases(heldout, fresh, third)


def _cases(heldout=False, fresh=False, third=False):
    """heldout: cases built from different targets, never used while changing v1-v4.
    fresh: held-out set 2, generated after v5 was frozen; never used while changing v1-v5.
    third: held-out set 3, generated after v6 was frozen; never used while changing any version."""
    if third:
        seen = {json.dumps(c["broken"], sort_keys=True) for c in cases() + cases(heldout=True) + cases(fresh=True)}
        kinds = (("rename", break_rename3), ("expr", break_expr3), ("paren", break_paren3), ("quote", break_quote),
                 ("typo", break_typo3), ("conn", break_conn3), ("space", break_space), ("combo", break_combo3))
        suffix, set_name = "***", "heldout3"
    elif fresh:
        seen = {json.dumps(c["broken"], sort_keys=True) for c in cases() + cases(heldout=True)}
        kinds = (("rename", break_rename2), ("expr", break_expr2), ("typo", break_typo2), ("conn", break_conn2),
                 ("paren", break_paren), ("src", break_src), ("combo", break_combo))
        suffix, set_name = "**", "heldout2"
    elif heldout:
        seen = {json.dumps(c["broken"], sort_keys=True) for c in cases()}
        kinds = (("rename", break_rename), ("expr", break_expr), ("typo", break_typo), ("conn", break_conn))
        suffix, set_name = "*", "heldout"
    else:
        seen, suffix, set_name = set(), "", "tuned"
        kinds = (("rename", break_rename), ("expr", break_expr), ("typo", break_typo))
    out = []
    for rel in WORKFLOWS:
        path = HERE / "workflows" / rel
        if not path.exists():
            continue
        wf = json.loads(path.read_text())
        assert not errors(wf), rel
        for kind, fn in kinds:
            r = fn(wf) if (fresh or third) else (fn(wf, heldout) if heldout else fn(wf))
            if r and json.dumps(r[0], sort_keys=True) not in seen:
                broken, what = r
                seen.add(json.dumps(broken, sort_keys=True))
                out.append({"id": f"{Path(rel).stem}:{kind}{suffix}", "kind": kind, "what": what, "set": set_name,
                            "original": wf, "broken": broken})
    return out


def all_cases():
    return cases() + cases(heldout=True) + cases(fresh=True) + cases(third=True) + cases(fourth=True)


if __name__ == "__main__":
    for c in cases(heldout="--heldout" in sys.argv, fresh="--fresh" in sys.argv, third="--third" in sys.argv, fourth="--fourth" in sys.argv):
        print(f'{c["id"]:<40} {len(errors(c["broken"])):>2} errors  {c["what"]}')
