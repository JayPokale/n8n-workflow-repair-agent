#!/usr/bin/env python3
"""Static checks for an exported n8n workflow, and a sanitised copy for agents.

Reads the JSON only; it never runs the workflow or its Code nodes, so it is safe
on a client's untrusted export.

    python3 n8n_lint.py workflow.json                 # Markdown report
    python3 n8n_lint.py workflow.json --json          # machine-readable
    python3 n8n_lint.py workflow.json --sanitize out.json --replace "Acme Ltd=Client"

Exit code: 1 if any error-level finding, else 0.
"""
import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass

SEVERITY_ORDER = {"error": 0, "warn": 1, "info": 2}


@dataclass
class Finding:
    code: str
    severity: str  # error | warn | info
    node: str
    message: str


SECRET_PATTERNS = [
    ("OpenAI/Anthropic key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("Slack token", re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*")),
    ("Slack webhook URL", re.compile(r"https://hooks\.slack\.com/services/[A-Za-z0-9/]+")),
    ("Discord webhook URL", re.compile(r"https://(?:discord|discordapp)\.com/api/webhooks/\d+/[\w-]+")),
]
SECRET_FIELD = re.compile(r"(authorization|api[-_]?key|token|secret|password)", re.I)
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# node references: the dollar-paren, $items and $node forms, with the name in quotes; a name may contain
# an escaped quote (examples kept out of comments, like in n8n-lint.ts)
NODE_REF = re.compile(r"""\$(?:\(\s*|items\(\s*|node\[\s*)(['"])((?:\\.|(?!\1)[^\\])*)\1""")
UNESCAPE = re.compile(r"\\(.)")
OLD_REF = re.compile(r"""\$node\[\s*['"]""")
RISKY_CODE = {
    "require(": "loads Node modules",
    "child_process": "can run shell commands",
    "process.env": "reads environment variables (may hold n8n secrets)",
    "eval(": "evaluates strings as code",
    "new Function": "evaluates strings as code",
    "fetch(": "makes network requests",
    "XMLHttpRequest": "makes network requests",
    "subprocess": "can run shell commands",
    "__import__": "loads Python modules dynamically",
    "os.system": "can run shell commands",
}
CODE_TYPES = {"n8n-nodes-base.code", "n8n-nodes-base.function", "n8n-nodes-base.functionItem"}


def strings(obj, path=""):
    """Yield (path, key, value) for every string inside a JSON value."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(v, f"{path}.{k}" if path else str(k))
            if isinstance(v, str):
                yield f"{path}.{k}" if path else str(k), k, v
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from strings(v, f"{path}[{i}]")
            if isinstance(v, str):
                yield f"{path}[{i}]", None, v


PAIRS = {"(": ")", "[": "]", "{": "}"}


def expression_problem(value):
    """What's wrong with an n8n expression ("=..." with {{ }}), or None. Conservative: an expression
    containing "/" outside quotes (regex or division) is not judged."""
    i, n, in_expr, quote, stack = 1, len(value), False, None, []
    while i < n:
        c = value[i]
        if not in_expr:
            if value.startswith("{{", i):
                in_expr, quote, stack = True, None, []
                i += 2
            else:
                i += 1
            continue
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
            i += 1
            continue
        if c in "'\"`":
            quote = c
        elif c == "/":
            return None
        elif not stack and value.startswith("}}", i):
            in_expr = False
            i += 2
            continue
        elif c in PAIRS:
            stack.append(c)
        elif c in ")]}":
            if not stack:
                return f'an unexpected "{c}"'
            if PAIRS[stack[-1]] != c:
                return f'an unclosed "{stack[-1]}"'
            stack.pop()
        i += 1
    if in_expr:
        return "an unclosed quote" if quote else (f'an unclosed "{stack[-1]}"' if stack else "no closing }}")
    return None


def is_literal_secret(value, min_len=16):
    """A typed-in value (not an expression) long enough to be a key."""
    return (isinstance(value, str) and len(value) >= min_len and not value.startswith("=")
            and "{{" not in value and value.lower() not in {"none", "genericcredentialtype", "predefinedcredentialtype"})


def literal_secret_pairs(params):
    """Header/query style {name, value} pairs whose name looks secret and value is a literal."""
    found = []

    def walk(o):
        if isinstance(o, dict):
            name, value = o.get("name"), o.get("value")
            if isinstance(name, str) and isinstance(value, str) and SECRET_FIELD.search(name):
                if is_literal_secret(value, min_len=12):
                    found.append((name, value))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(params)
    return found


def mask(s):
    return s[:6] + "…" if len(s) > 6 else "…"


def is_trigger(node):
    t = node.get("type", "").lower()
    return "trigger" in t or t.endswith(".webhook")


def lint(wf):
    nodes = wf.get("nodes", [])
    names = {n.get("name") for n in nodes}
    conns = wf.get("connections", {}) or {}
    settings = wf.get("settings", {}) or {}
    out = []
    add = lambda code, sev, node, msg: out.append(Finding(code, sev, node, msg))

    # connections: who has incoming main / any outgoing
    incoming_main, outgoing_any, incoming_any = set(), set(), set()
    out_types = {}  # node -> connection types with at least one real target
    for src, by_type in conns.items():
        if src not in names:
            add("dangling-connection", "error", src, "Connection from a node that doesn't exist (renamed or deleted?).")
        for ctype, outputs in (by_type or {}).items():
            for branch in outputs or []:
                for c in branch or []:
                    dst = c.get("node")
                    outgoing_any.add(src)
                    out_types.setdefault(src, set()).add(ctype)
                    incoming_any.add(dst)
                    if ctype == "main":
                        incoming_main.add(dst)
                    if dst not in names:
                        add("dangling-connection", "error", src, f"Connects to \"{dst}\", which doesn't exist.")

    real = [n for n in nodes if n.get("type") != "n8n-nodes-base.stickyNote"]
    if real and not any(is_trigger(n) for n in real):
        add("no-trigger", "warn", "-", "No trigger node, so this workflow only runs by hand or as a sub-workflow without a trigger.")

    for n in real:
        name, ntype, params = n.get("name", "?"), n.get("type", ""), n.get("parameters", {}) or {}

        # references to other nodes
        old_syntax = False
        for _, _, s in strings(params):
            for m in NODE_REF.finditer(s):
                ref = UNESCAPE.sub(r"\1", m.group(2))
                if ref not in names:
                    add("missing-node-ref", "error", name, f"Expression refers to node \"{ref}\", which doesn't exist (renamed?).")
            old_syntax = old_syntax or bool(OLD_REF.search(s))
        if old_syntax:
            add("old-node-syntax", "info", name, "Uses the old $node[…] syntax; the current one is $(…) with the node's name.")

        for _, _, s in strings(params):
            if s.startswith("="):
                problem = expression_problem(s)
                if problem:
                    snippet = s[1:41] + ("…" if len(s) > 41 else "")
                    add("broken-expression", "error", name, f"Expression with {problem}: {snippet}")

        # secrets typed into the workflow
        seen = set()
        for _, _, s in strings(params):
            for label, pat in SECRET_PATTERNS:
                for m in pat.finditer(s):
                    if m.group(0) not in seen:
                        seen.add(m.group(0))
                        add("hardcoded-secret", "warn", name, f"Possible {label} typed into the node ({mask(m.group(0))}). Move it into a credential.")
        for _, key, value in strings(params):
            if key and SECRET_FIELD.search(key) and is_literal_secret(value) and value not in seen:
                seen.add(value)
                add("hardcoded-secret", "warn", name, f"\"{key}\" has a literal value ({mask(value)}). Move it into a credential.")
        for field, value in literal_secret_pairs(params):
            if value not in seen:
                seen.add(value)
                add("hardcoded-secret", "warn", name, f"\"{field}\" has a literal value ({mask(value)}). Move it into a credential.")

        # risky code
        if ntype in CODE_TYPES:
            code = " ".join(v for k, v in params.items() if isinstance(v, str))
            hits = [f"`{k}` ({why})" for k, why in RISKY_CODE.items() if k in code]
            if hits:
                add("code-review", "warn", name, "Read this code before running the workflow anywhere: " + "; ".join(hits) + ".")

        if ntype == "n8n-nodes-base.webhook" and params.get("authentication", "none") == "none":
            add("webhook-no-auth", "warn", name, "Webhook accepts calls from anyone who knows the URL. Add header auth or check a shared secret.")

        if ntype == "n8n-nodes-base.httpRequest" and not n.get("retryOnFail") and not n.get("onError"):
            add("http-no-retry", "info", name, "One timeout or 5xx stops the run. Consider Retry On Fail, or an error output.")

        if n.get("disabled"):
            add("disabled-node", "info", name, "Disabled node left in the workflow.")

        types = out_types.get(name, set())
        is_subnode = bool(types) and "main" not in types  # e.g. an AI model feeding an agent
        if is_trigger(n):
            if name not in outgoing_any:
                add("orphan-node", "warn", name, "Trigger isn't connected to anything, so its runs do nothing.")
        elif is_subnode:
            pass
        elif name not in incoming_any and name not in outgoing_any:
            add("orphan-node", "warn", name, "Not connected to anything, so it never runs.")
        elif name not in incoming_main:
            add("orphan-node", "warn", name, "Nothing leads into this node, so it never runs.")

    if wf.get("pinData"):
        add("pinned-data", "info", ", ".join(wf["pinData"]), "Pinned test data: manual runs use it instead of live data.")
    has_error_trigger = any(n.get("type") == "n8n-nodes-base.errorTrigger" for n in nodes)
    if not has_error_trigger and not settings.get("errorWorkflow"):
        add("no-error-workflow", "warn", "-", "No error workflow set, so failures are silent. Set one in Settings → Error workflow, so a failed run alerts you.")
    if any(n.get("type") == "n8n-nodes-base.scheduleTrigger" for n in nodes) and not settings.get("timezone"):
        add("no-timezone", "info", "-", "Schedule uses the instance's default time zone. Set Settings → Timezone to the client's.")

    return sorted(out, key=lambda f: (SEVERITY_ORDER[f.severity], f.node, f.code))


def sanitize(wf, replacements):
    """Copy for agents or for sharing: secrets, emails, webhook ids, credential ids, pinned data and
    instance ids removed; optional extra text replacements (e.g. the client's name)."""
    wf = json.loads(json.dumps(wf))
    for k in ("pinData", "meta", "id", "shared", "versionId", "tags", "owner"):
        wf.pop(k, None)
    secrets = set()
    for n in wf.get("nodes", []):
        params = n.get("parameters", {}) or {}
        secrets |= {v for _, v in literal_secret_pairs(params)}
        secrets |= {v for _, key, v in strings(params) if key and SECRET_FIELD.search(key) and is_literal_secret(v)}
        if "webhookId" in n:
            n["webhookId"] = "redacted-" + re.sub(r"[^A-Za-z0-9_]", "", n.get("name") or "hook").lower()[:20]
        for cred in (n.get("credentials") or {}).values():
            if isinstance(cred, dict):
                cred["id"] = ""
    ordered = sorted(secrets, key=lambda v: (-len(v), v))  # longest first, so a secret inside another goes too

    def clean(s):
        for v in ordered:
            s = s.replace(v, "REDACTED")
        for _, pat in SECRET_PATTERNS:
            s = pat.sub("REDACTED", s)
        s = EMAIL.sub("user@example.com", s)
        for old, new in replacements:
            if old:
                s = re.sub(re.escape(old), lambda m, new=new: new, s, flags=re.I)
        return s

    def walk(o):
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(v) for v in o]
        return clean(o) if isinstance(o, str) else o

    wf = walk(wf)
    # node names are also connection keys; keep them in step with the cleaned names
    wf["connections"] = {clean(k): v for k, v in (wf.get("connections") or {}).items()}
    return wf


def report(name, findings):
    counts = {s: sum(f.severity == s for f in findings) for s in SEVERITY_ORDER}
    lines = [f"# n8n check: {name}", "",
             f"{counts['error']} errors, {counts['warn']} warnings, {counts['info']} notes.", ""]
    if findings:
        lines += ["| Severity | Node | Check | What to do |", "|---|---|---|---|"]
        lines += [f"| {f.severity} | {f.node} | {f.code} | {f.message.replace('|', '/')} |" for f in findings]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file")
    ap.add_argument("--json", action="store_true", help="print findings as JSON")
    ap.add_argument("--sanitize", metavar="OUT", help="write a sanitised copy for agents")
    ap.add_argument("--replace", action="append", default=[], metavar="OLD=NEW",
                    help="also replace this text (e.g. the client's name); repeatable")
    a = ap.parse_args(argv)

    data = json.load(open(a.file, encoding="utf-8"))
    workflows = data if isinstance(data, list) else [data]  # `n8n export:workflow --all` gives a list
    all_findings = []
    for wf in workflows:
        f = lint(wf)
        all_findings += f
        if a.json:
            print(json.dumps({"workflow": wf.get("name"), "findings": [asdict(x) for x in f]}, ensure_ascii=False))
        else:
            print(report(wf.get("name") or a.file, f) + "\n")
    if a.sanitize:
        reps = [tuple(r.split("=", 1)) for r in a.replace]
        clean = [sanitize(wf, reps) for wf in workflows]
        json.dump(clean if isinstance(data, list) else clean[0], open(a.sanitize, "w", encoding="utf-8"),
                  indent=2, ensure_ascii=False)
        print(f"Sanitised copy: {a.sanitize}", file=sys.stderr)
    return 1 if any(f.severity == "error" for f in all_findings) else 0


if __name__ == "__main__":
    sys.exit(main())
