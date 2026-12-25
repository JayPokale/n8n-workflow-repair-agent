"""Show exactly what changed in every run that isn't plainly correct: python explain.py out/final.jsonl"""
import difflib
import json
import sys

from cases import all_cases, walk


def jsonl_open(p):
    """Plain or gzipped JSONL (the published results are .jsonl.gz)."""
    import gzip
    return gzip.open(p, "rt") if str(p).endswith(".gz") else open(p)


orig = {c["id"]: c["original"] for c in all_cases()}
seen = set()
for line in jsonl_open(sys.argv[1]):
    r = json.loads(line)
    if r["outcome"] in ("correct", "still_broken"):
        continue
    o, f = orig[r["case"]], r["fixed"]
    by_id = {n.get("id"): n for n in f.get("nodes", [])}
    print(f"=== {r['version']} {r['case']} run {r['run']} [{r['outcome']}]")
    for n in o["nodes"]:
        m = by_id.get(n.get("id"))
        if m is None:
            print(f"  node {n['name']!r} deleted")
            continue
        for k in ("type", "typeVersion", "credentials", "disabled"):
            if n.get(k) != m.get(k):
                print(f"  {n['name']}.{k}: {n.get(k)!r} -> {m.get(k)!r}")
        a, b = dict(walk(n.get("parameters", {}))), dict(walk(m.get("parameters", {})))
        for path in sorted(set(a) | set(b), key=str):
            if a.get(path) != b.get(path):
                key = (r["case"], n["name"], path, b.get(path))
                tag = " (same as an earlier run)" if key in seen else ""
                seen.add(key)
                print(f"  {n['name']} {'.'.join(map(str, path))}{tag}")
                if tag:
                    continue
                if path not in a or path not in b:
                    print(f"    {'added' if path not in a else 'removed'}: {str(b.get(path, a.get(path)))[:200]!r}")
                    continue
                for d in difflib.unified_diff(a[path].splitlines(), b[path].splitlines(), lineterm="", n=0):
                    if not d.startswith(("---", "+++", "@@")):
                        print(f"    {d[:200]}")
