"""n8n workflow repair agent, traced with Sentry.

v1  the way most people do it: paste the whole workflow and the errors, get the whole workflow back.
v2  small tools (list, read one node, replace text, rename) and a submit that the linter can refuse.

The model server (vLLM) has no tool-call parser, so the model answers with JSON held to a schema and
the agent runs the tool itself. Each tool run is an execute_tool span; a refused or invalid call is a
failed span.
"""
import copy
import json
import os
import re
import time
import uuid

import sentry_sdk
import sentry_sdk.ai
from openai import OpenAI

from cases import NODE_REF, errors
from referee import judge

# Any OpenAI-compatible chat endpoint that supports response_format json_schema (vLLM, llama.cpp, OpenAI, ...).
MODEL = os.environ["MODEL_NAME"]
client = OpenAI(base_url=os.environ["MODEL_BASE_URL"], api_key=os.environ.get("MODEL_API_KEY", "none"), timeout=600,
                max_retries=5)
NO_THINK = {"chat_template_kwargs": {"enable_thinking": False}}  # Qwen chat template: answer without a thinking block


def findings_text(wf):
    errs = errors(wf)
    return "\n".join(f"- [{f.code}] {f.node}: {f.message}" for f in errs) or "No errors."


THINK = {"chat_template_kwargs": {"enable_thinking": True}}    # "...t" versions: let the model think first


def chat(messages, schema, max_tokens, usage):
    think = usage.get("think", False)
    t0 = time.time()
    r = client.chat.completions.create(
        model=MODEL, messages=messages, max_tokens=max_tokens * (4 if think else 1), temperature=0.2,
        response_format={"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}},
        extra_body=THINK if think else NO_THINK)
    usage["in"] += r.usage.prompt_tokens
    usage["out"] += r.usage.completion_tokens
    usage["calls"] += 1
    usage.setdefault("per_call", []).append({"in": r.usage.prompt_tokens, "out": r.usage.completion_tokens,
                                             "ms": round((time.time() - t0) * 1000)})
    return r.choices[0].message.content, r.choices[0].finish_reason


def step_log(usage, tool, args, ok, result, repeat=False):
    """One replayable step: what the model asked for, what the tool answered, and what the call cost."""
    pc = usage["per_call"][-1]
    return {"tool": tool, "args": args, "ok": ok, "repeat": repeat, "result": (result or "")[:1500],
            "in": pc["in"], "out_tok": pc["out"], "ms": pc["ms"]}


def tool_span(name, args):
    return sentry_sdk.start_span(name=f"execute_tool {name}", attributes={
        "sentry.op": "gen_ai.execute_tool", "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": name, "gen_ai.tool.input": json.dumps(args)[:4000]})


# ---------------------------------------------------------------- v1: whole workflow in, whole workflow out

V1_SYSTEM = "You are an n8n expert. Fix the user's workflow so it runs. Return the complete fixed workflow JSON."
V1_SCHEMA = {"type": "object", "properties": {"summary": {"type": "string"}, "workflow": {"type": "object"}},
             "required": ["summary", "workflow"]}


def run_v1(case, usage, log):
    msgs = [{"role": "system", "content": V1_SYSTEM},
            {"role": "user", "content": f"My n8n workflow is broken. The checker says:\n{findings_text(case['broken'])}\n\n"
                                        f"Workflow JSON:\n{json.dumps(case['broken'], indent=2)}"}]
    content, finish = chat(msgs, V1_SCHEMA, 32000, usage)
    with tool_span("apply_workflow", {"chars": len(content or "")}) as s:
        try:
            wf = json.loads(content)["workflow"]
            out = f"{len(wf.get('nodes', []))} nodes, {len(content):,} characters of JSON"
            s.set_attribute("gen_ai.tool.output", out)
            log.append({**step_log(usage, "apply_workflow", {"chars": len(content or "")}, True, out), "finish": finish})
            return wf
        except Exception as e:  # truncated or invalid JSON
            s.status = "error"
            s.set_attribute("gen_ai.tool.output", f"invalid JSON: {e}"[:500])
            log.append({**step_log(usage, "apply_workflow", {"chars": len(content or "")}, False,
                                   f"invalid JSON ({finish}): {e}"), "finish": finish})
            return case["broken"]


# ---------------------------------------------------------------- v2: small tools, refusable submit

V2_TOOLS = """Tools (answer with JSON {"tool": ..., "arguments": {...}}):
- lint {}                                  -> current errors
- list_nodes {}                            -> name and type of every node
- get_node {"name": str}                   -> one node's JSON
- replace_text {"node": str, "old": str, "new": str}
      replace an exact substring inside one node's parameters (must occur exactly once)
- rename_node {"name": str, "new_name": str, "update_references": bool}
      rename a node; update_references also rewrites expressions and connections that use the old name
- submit {"summary": str}                  -> finish; refused while errors remain"""
V2_SYSTEM = ("You repair broken n8n workflows with the smallest possible change. Never change anything the "
             "errors don't require.\n" + V2_TOOLS)
V2_SCHEMA = {"type": "object", "properties": {
    "tool": {"type": "string", "enum": ["lint", "list_nodes", "get_node", "replace_text", "rename_node", "submit"]},
    "arguments": {"type": "object"}}, "required": ["tool", "arguments"]}


def rename_refs(wf, old, new):
    from cases import NODE_REF, set_at, walk
    for n in wf["nodes"]:
        for path, s in list(walk(n.get("parameters", {}))):
            t = NODE_REF.sub(lambda m: m.group(0).replace(m.group(2), new) if m.group(2) == old else m.group(0), s)
            if t != s:
                set_at(n["parameters"], path, t)
    conns = wf.get("connections", {})
    if old in conns:
        conns[new] = conns.pop(old)
    for by_type in conns.values():
        for outs in by_type.values():
            for b in outs or []:
                for c in b or []:
                    if c.get("node") == old:
                        c["node"] = new


def run_tool(wf, tool, a):
    """Run one tool on the working copy. Returns (output, ok, done)."""
    node = lambda name: next((n for n in wf["nodes"] if n["name"] == name), None)
    if tool == "lint":
        return findings_text(wf), True, False
    if tool == "list_nodes":
        return json.dumps([{"name": n["name"], "type": n["type"]} for n in wf["nodes"]]), True, False
    if tool == "get_node":
        n = node(a.get("name"))
        return (json.dumps(n), True, False) if n else (f'No node named {a.get("name")!r}.', False, False)
    if tool == "replace_text":
        n = node(a.get("node"))
        if not n or not isinstance(a.get("old"), str) or not isinstance(a.get("new"), str):
            return "Need an existing node and strings old/new.", False, False
        s = json.dumps(n["parameters"])
        old, new = json.dumps(a["old"])[1:-1], json.dumps(a["new"])[1:-1]
        if s.count(old) != 1:
            return f"'old' occurs {s.count(old)} times in {n['name']}; it must occur exactly once.", False, False
        n["parameters"] = json.loads(s.replace(old, new))
        return "Done.", True, False
    if tool == "rename_node":
        n = node(a.get("name"))
        new = a.get("new_name")
        if not n or not isinstance(new, str) or not new or node(new):
            return "Need an existing node and a new, unused name.", False, False
        old = n["name"]
        n["name"] = new
        if a.get("update_references"):
            rename_refs(wf, old, new)
        return "Done.", True, False
    if tool == "submit":
        if errors(wf):
            return "Refused: the workflow still has errors:\n" + findings_text(wf), False, False
        return "Accepted.", True, True
    return f"Unknown tool {tool!r}.", False, False


def run_v2(case, usage, log, max_steps=12):
    wf = copy.deepcopy(case["broken"])
    msgs = [{"role": "system", "content": V2_SYSTEM},
            {"role": "user", "content": f"This n8n workflow is broken. The checker says:\n{findings_text(wf)}"}]
    for _ in range(max_steps):
        content, _ = chat(msgs, V2_SCHEMA, 2000, usage)
        msgs.append({"role": "assistant", "content": content})
        try:
            step = json.loads(content)
            tool, args = step["tool"], step.get("arguments") or {}
        except Exception as e:
            tool, args = "invalid", {"raw": (content or "")[:200]}
        with tool_span(tool, args) as s:
            out, ok, done = run_tool(wf, tool, args) if tool != "invalid" else ("Reply with valid JSON.", False, False)
            s.set_attribute("gen_ai.tool.output", out[:4000])
            if not ok:
                s.status = "error"
        log.append(step_log(usage, tool, args, ok, out))
        msgs.append({"role": "user", "content": f"Tool result:\n{out}"})
        if done:
            break
    return wf


# ---------------------------------------------------------------- v3: edit one field by path, no repeated failures
# Fixes for what the v2 traces showed: the model copied JSON syntax from get_node into replace_text, so
# its "old" text never matched, and it sent the same failing call up to 8 times in a row.

V3_TOOLS = """Tools (answer with JSON {"tool": ..., "arguments": {...}}):
- lint {}                                  -> current errors
- list_nodes {}                            -> name and type of every node
- get_node {"name": str}                   -> every text field of one node as "path": value
                                              (long values are cut; read them with get_field)
- get_field {"node": str, "path": str}     -> the full value of one field
- set_field {"node": str, "path": str, "value": str}
      replace the whole value of one text field; give the complete new value
- rename_node {"name": str, "new_name": str, "update_references": bool}
      rename a node; update_references also rewrites expressions and connections that use the old name
- submit {"summary": str}                  -> finish; refused while errors remain"""
V3_SYSTEM = V2_SYSTEM.replace(V2_TOOLS, V3_TOOLS)
V3_SCHEMA = {"type": "object", "properties": {
    "tool": {"type": "string", "enum": ["lint", "list_nodes", "get_node", "get_field", "set_field", "rename_node",
                                        "submit"]},
    "arguments": {"type": "object"}}, "required": ["tool", "arguments"]}
PATH_PART = re.compile(r"[^.\[\]]+|\[\d+\]")


def path_str(path):
    return "".join(f"[{p}]" if isinstance(p, int) else (f".{p}" if i else p) for i, p in enumerate(path))


def parse_path(s):
    return tuple(int(p[1:-1]) if p.startswith("[") else p for p in PATH_PART.findall(s or ""))


def run_tool3(wf, tool, a):
    from cases import set_at, walk
    node = next((n for n in wf["nodes"] if n["name"] == a.get("name", a.get("node"))), None)
    if tool in ("get_node", "get_field", "set_field") and not node:
        return f'No node named {a.get("name", a.get("node"))!r}. Use list_nodes.', False, False
    if tool == "get_node":
        fields = {path_str(p): (s if len(s) <= 400 else s[:400] + f"… ({len(s)} chars, use get_field)")
                  for p, s in walk(node.get("parameters", {}))}
        return json.dumps({"type": node["type"], "fields": fields}, ensure_ascii=False, indent=1), True, False
    if tool in ("get_field", "set_field"):
        fields = dict(walk(node.get("parameters", {})))
        path = parse_path(a.get("path"))
        if path not in fields:
            return f"No text field {a.get('path')!r} in {node['name']}. Paths are listed by get_node.", False, False
        if tool == "get_field":
            return fields[path], True, False
        if not isinstance(a.get("value"), str):
            return "value must be a string.", False, False
        set_at(node["parameters"], path, a["value"])
        return "Done.", True, False
    return run_tool(wf, tool, a)


def run_v3(case, usage, log, max_steps=12):
    wf = copy.deepcopy(case["broken"])
    msgs = [{"role": "system", "content": V3_SYSTEM},
            {"role": "user", "content": f"This n8n workflow is broken. The checker says:\n{findings_text(wf)}"}]
    failed = {}
    for _ in range(max_steps):
        content, _ = chat(msgs, V3_SCHEMA, 2000, usage)
        msgs.append({"role": "assistant", "content": content})
        try:
            step = json.loads(content)
            tool, args = step["tool"], step.get("arguments") or {}
        except Exception:
            tool, args = "invalid", {"raw": (content or "")[:200]}
        key = json.dumps([tool, args], sort_keys=True)
        repeat = key in failed
        with tool_span(tool, args) as s:
            if repeat:
                out, ok, done = (f"You already made this exact call and it failed with: {failed[key][:300]}\n"
                                 "Do something different."), False, False
            elif tool == "invalid":
                out, ok, done = "Reply with valid JSON.", False, False
            else:
                out, ok, done = run_tool3(wf, tool, args)
            s.set_attribute("gen_ai.tool.output", out[:4000])
            s.set_attribute("repair.repeated_call", repeat)
            if not ok:
                s.status = "error"
                failed.setdefault(key, out)
        log.append(step_log(usage, tool, args, ok, out, repeat))
        msgs.append({"role": "user", "content": f"Tool result:\n{out}"})
        if done:
            break
    return wf


# ---------------------------------------------------------------- v4: small edits inside long fields, short history
# Fixes for what the v3 traces showed: to fix one word in a 20 KB Code node the model read the whole field,
# wrote all of it back (once changing the code), and every later call re-sent it: 98,823 input tokens.

V4_TOOLS = V3_TOOLS.replace(
    """- set_field {"node": str, "path": str, "value": str}
      replace the whole value of one text field; give the complete new value""",
    """- edit_field {"node": str, "path": str, "old": str, "new": str}
      replace text inside one field; "old" is copied exactly from the field and must occur once
- set_field {"node": str, "path": str, "value": str}
      replace the whole value of a short field (under 400 characters)""")
V4_SYSTEM = V2_SYSTEM.replace(V2_TOOLS, V4_TOOLS)
V4_SCHEMA = copy.deepcopy(V3_SCHEMA)
V4_SCHEMA["properties"]["tool"]["enum"].insert(4, "edit_field")
KEEP_FULL = 2  # tool results kept in full; older long ones are shortened


def run_tool4(wf, tool, a):
    from cases import set_at, walk
    if tool not in ("edit_field", "set_field"):
        return run_tool3(wf, tool, a)
    node = next((n for n in wf["nodes"] if n["name"] == a.get("node")), None)
    if not node:
        return f'No node named {a.get("node")!r}. Use list_nodes.', False, False
    fields = dict(walk(node.get("parameters", {})))
    path = parse_path(a.get("path"))
    if path not in fields:
        return f"No text field {a.get('path')!r} in {node['name']}. Paths are listed by get_node.", False, False
    if tool == "set_field":
        if len(fields[path]) >= 400:
            return "This field is long; change it with edit_field instead of rewriting it.", False, False
        return run_tool3(wf, tool, a)
    old, new = a.get("old"), a.get("new")
    if not isinstance(old, str) or not isinstance(new, str) or not old:
        return "old and new must be strings, old not empty.", False, False
    k = fields[path].count(old)
    if k != 1:
        return f"'old' occurs {k} times in this field; copy a longer exact piece so it occurs once.", False, False
    set_at(node["parameters"], path, fields[path].replace(old, new))
    return "Done.", True, False


def shorten_history(msgs):
    results = [i for i, m in enumerate(msgs) if m["role"] == "user" and m["content"].startswith("Tool result:")]
    for i in results[:-KEEP_FULL]:
        if len(msgs[i]["content"]) > 600:
            msgs[i] = {"role": "user", "content": msgs[i]["content"][:300] + "\n[… older result shortened]"}


def run_v4(case, usage, log, max_steps=12):
    wf = copy.deepcopy(case["broken"])
    msgs = [{"role": "system", "content": V4_SYSTEM},
            {"role": "user", "content": f"This n8n workflow is broken. The checker says:\n{findings_text(wf)}"}]
    failed = {}
    for _ in range(max_steps):
        shorten_history(msgs)
        content, _ = chat(msgs, V4_SCHEMA, 2000, usage)
        msgs.append({"role": "assistant", "content": content})
        try:
            step = json.loads(content)
            tool, args = step["tool"], step.get("arguments") or {}
        except Exception:
            tool, args = "invalid", {"raw": (content or "")[:200]}
        key = json.dumps([tool, args], sort_keys=True)
        repeat = key in failed
        with tool_span(tool, args) as s:
            if repeat:
                out, ok, done = (f"You already made this exact call and it failed with: {failed[key][:300]}\n"
                                 "Do something different."), False, False
            elif tool == "invalid":
                out, ok, done = "Reply with valid JSON.", False, False
            else:
                out, ok, done = run_tool4(wf, tool, args)
            s.set_attribute("gen_ai.tool.output", out[:4000])
            s.set_attribute("repair.repeated_call", repeat)
            if not ok:
                s.status = "error"
                failed.setdefault(key, out)
        log.append(step_log(usage, tool, args, ok, out, repeat))
        msgs.append({"role": "user", "content": f"Tool result:\n{out}"})
        if done:
            break
    return wf


# ---------------------------------------------------------------- v5: see and fix connections, guarded submit
# Fixes for what the held-out traces showed for v4: no tool could see or edit connections (17 of 27 connection
# breaks fixed); a renamed node with no expression pointing at it left only "Connects to 'Memory', which doesn't
# exist", with nothing pointing at "Memory v2"; and one fix renamed a node to the missing target's name, so the
# node fed its own output back into itself (lint-clean). v5 was frozen before held-out set 2 was generated.

V5_TOOLS = V4_TOOLS.replace(
    '- submit {"summary": str}                  -> finish; refused while errors remain',
    '''- list_connections {"node": str}           -> every connection touching one node ({} for all); missing names marked
- fix_connection {"from": str, "old_target": str, "new_target": str}
      point one node's connections at another existing node
- rename_source {"old": str, "new": str}
      move the connections filed under a missing node name to an existing node
- submit {"summary": str}                  -> finish; refused while errors remain, or if the repair deleted a node,
                                              changed a node's type or made a node connect to itself''')
V5_SYSTEM = V2_SYSTEM.replace(V2_TOOLS, V5_TOOLS)
V5_SCHEMA = copy.deepcopy(V4_SCHEMA)
V5_SCHEMA["properties"]["tool"]["enum"][-1:-1] = ["list_connections", "fix_connection", "rename_source"]
QUOTED = re.compile(r'"((?:\\.|[^"\\])*)"')


def closest(name, names):
    """Existing node names that a missing name was probably meant to be."""
    import difflib
    others = [n for n in names if n != name]
    same_case = [n for n in others if n.lower() == name.lower()]
    return same_case or difflib.get_close_matches(name, others, n=2, cutoff=0.6)


def findings_text5(wf):
    """Lint errors, each missing name followed by the closest existing node names."""
    names = [n["name"] for n in wf["nodes"]]
    lines = []
    for f in errors(wf):
        line, missing = f"- [{f.code}] {f.node}: {f.message}", None
        if f.code == "missing-node-ref" or (f.code == "dangling-connection" and f.message.startswith("Connects to")):
            m = QUOTED.search(f.message)
            missing = m and m.group(1)
        elif f.code == "dangling-connection":
            missing = f.node
        near = closest(missing, names) if missing else []
        if near:
            line += f"  (closest existing node: {', '.join(json.dumps(n, ensure_ascii=False) for n in near)})"
        lines.append(line)
    return "\n".join(lines) or "No errors."


def each_connection(wf):
    for src, by_type in (wf.get("connections") or {}).items():
        for t, outs in (by_type or {}).items():
            for oi, branch in enumerate(outs or []):
                for c in branch or []:
                    yield src, t, oi, c


def guard_problems(start, wf):
    """Checks that need no answer key: lint errors, deleted nodes, changed node types, new self-loops."""
    problems = [f"- lint: {line[2:]}" for line in findings_text5(wf).splitlines() if line.startswith("- ")]
    after = {n.get("id"): n for n in wf["nodes"]}
    for n in start["nodes"]:
        m = after.get(n.get("id"))
        if m is None:
            problems.append(f"- node {n['name']!r} was deleted")
        elif m.get("type") != n.get("type"):
            problems.append(f"- node {m['name']!r} changed type from {n.get('type')} to {m.get('type')}")
    loops_before = {src for src, _, _, c in each_connection(start) if c.get("node") == src}
    for src, _, _, c in each_connection(wf):
        if c.get("node") == src and src not in loops_before:
            problems.append(f"- node {src!r} now connects to itself (this happens when a node is renamed to a missing "
                            "target's name; point the connection at the intended node instead)")
    return problems


def run_tool5(wf, tool, a, start):
    names = {n["name"] for n in wf["nodes"]}
    if tool == "lint":
        return findings_text5(wf), True, False
    if tool == "list_connections":
        node = a.get("node")
        rows = [f"{src} -> {c.get('node')} [{t} {oi}]" + "".join(
                    [" (source missing)" if src not in names else "", " (target missing)" if c.get("node") not in names else ""])
                for src, t, oi, c in each_connection(wf) if not node or node in (src, c.get("node"))]
        return "\n".join(rows) or "No connections.", True, False
    if tool == "fix_connection":
        src, old, new = a.get("from"), a.get("old_target"), a.get("new_target")
        if new not in names:
            return f"new_target {new!r} is not an existing node.", False, False
        hits = [c for s, _, _, c in each_connection(wf) if s == src and c.get("node") == old]
        if not hits:
            return f"No connection from {src!r} to {old!r}. Use list_connections.", False, False
        for c in hits:
            c["node"] = new
        return f"Done: {len(hits)} connection(s) now point at {new!r}.", True, False
    if tool == "rename_source":
        old, new = a.get("old"), a.get("new")
        conns = wf.setdefault("connections", {})
        if old not in conns or old in names or new not in names:
            return "old must be a missing node name that has connections, new an existing node.", False, False
        moved = conns.pop(old)
        target = conns.setdefault(new, {})
        for t, outs in moved.items():
            have = target.setdefault(t, [])
            for i, branch in enumerate(outs or []):
                while len(have) <= i:
                    have.append([])
                have[i].extend(branch or [])
        return f"Done: the connections under {old!r} now start at {new!r}.", True, False
    if tool == "submit":
        problems = guard_problems(start, wf)
        if problems:
            return "Refused:\n" + "\n".join(problems), False, False
        return "Accepted.", True, True
    return run_tool4(wf, tool, a)


def run_v5(case, usage, log, max_steps=12):
    wf = copy.deepcopy(case["broken"])
    start = copy.deepcopy(case["broken"])
    msgs = [{"role": "system", "content": V5_SYSTEM},
            {"role": "user", "content": f"This n8n workflow is broken. The checker says:\n{findings_text5(wf)}"}]
    failed = {}
    for _ in range(max_steps):
        shorten_history(msgs)
        content, _ = chat(msgs, V5_SCHEMA, 2000, usage)
        msgs.append({"role": "assistant", "content": content})
        try:
            step = json.loads(content)
            tool, args = step["tool"], step.get("arguments") or {}
        except Exception:
            tool, args = "invalid", {"raw": (content or "")[:200]}
        key = json.dumps([tool, args], sort_keys=True)
        repeat = key in failed
        with tool_span(tool, args) as s:
            if repeat:
                out, ok, done = (f"You already made this exact call and it failed with: {failed[key][:300]}\n"
                                 "Do something different."), False, False
            elif tool == "invalid":
                out, ok, done = "Reply with valid JSON.", False, False
            else:
                out, ok, done = run_tool5(wf, tool, args, start)
            s.set_attribute("gen_ai.tool.output", out[:4000])
            s.set_attribute("repair.repeated_call", repeat)
            if not ok:
                s.status = "error"
                failed.setdefault(key, out)
        log.append(step_log(usage, tool, args, ok, out, repeat))
        msgs.append({"role": "user", "content": f"Tool result:\n{out}"})
        if done:
            break
    return wf


# ---------------------------------------------------------------- v6: errors that name the fix, fail safe
# Fixes for what the held-out set 2 traces showed for v5: with connection tools available, it repaired a renamed node
# by rewiring every connection one at a time instead of one rename_node call, and ran out of its 12 steps (two breaks
# at once: 14 of 27); it hunted for a broken expression with get_field after get_field although the lint message names
# the node; and a run that ended without an accepted submit could still hand back a half-rewired workflow.
# v6 adds the exact fix to each lint error (a rename back, a connection retarget or the field path), and returns the
# original input unchanged when its own submit never accepted the repair. v6 was frozen before held-out set 3 existed.

V6_SYSTEM = V5_SYSTEM + ("\nEach error may end with a suggested fix. Prefer it: one rename_node with update_references "
                         "fixes every reference to a renamed node at once.")


def referenced_names(wf):
    """Node names used anywhere: in expressions and as connection sources or targets."""
    from cases import walk
    used = set()
    for n in wf["nodes"]:
        for _, s in walk(n.get("parameters", {})):
            used.update(m.group(2) for m in NODE_REF.finditer(s))
    for src, _, _, c in each_connection(wf):
        used.update((src, c.get("node")))
    return used


def broken_field(wf, node_name):
    from cases import walk
    from n8n_lint import expression_problem
    node = next((n for n in wf["nodes"] if n["name"] == node_name), None)
    for p, s in walk((node or {}).get("parameters", {})):
        if s.startswith("=") and expression_problem(s):
            return path_str(p)
    return None


def findings_text6(wf):
    names = [n["name"] for n in wf["nodes"]]
    used = referenced_names(wf)
    lines = []
    for f in errors(wf):
        line, fix = f"- [{f.code}] {f.node}: {f.message}", None
        if f.code == "broken-expression":
            field = broken_field(wf, f.node)
            if field:
                fix = f'edit_field {{"node": {json.dumps(f.node)}, "path": {json.dumps(field)}, ...}}'
        else:
            missing = None
            if f.code == "missing-node-ref" or (f.code == "dangling-connection" and f.message.startswith("Connects to")):
                m = QUOTED.search(f.message)
                missing = m and m.group(1)
            elif f.code == "dangling-connection":
                missing = f.node
            near = closest(missing, names) if missing else []
            if near:
                cand = near[0]
                if cand not in used:      # the existing node is referenced nowhere: it was renamed
                    fix = (f'looks renamed: rename_node {{"name": {json.dumps(cand)}, "new_name": {json.dumps(missing)}, '
                           f'"update_references": true}} fixes every reference at once')
                elif f.code == "dangling-connection" and f.message.startswith("Connects to"):
                    fix = f'fix_connection {{"from": {json.dumps(f.node)}, "old_target": {json.dumps(missing)}, "new_target": {json.dumps(cand)}}}'
                elif f.code == "dangling-connection":
                    fix = f'rename_source {{"old": {json.dumps(missing)}, "new": {json.dumps(cand)}}}'
                else:
                    fix = f'closest existing node: {json.dumps(cand)} (edit the reference in {json.dumps(f.node)})'
        lines.append(line + (f"\n    suggested fix: {fix}" if fix else ""))
    return "\n".join(lines) or "No errors."


def run_tool6(wf, tool, a, start):
    if tool == "lint":
        return findings_text6(wf), True, False
    return run_tool5(wf, tool, a, start)


def run_v6(case, usage, log, max_steps=12):
    wf = copy.deepcopy(case["broken"])
    start = copy.deepcopy(case["broken"])
    msgs = [{"role": "system", "content": V6_SYSTEM},
            {"role": "user", "content": f"This n8n workflow is broken. The checker says:\n{findings_text6(wf)}"}]
    failed, accepted = {}, False
    for _ in range(max_steps):
        shorten_history(msgs)
        content, _ = chat(msgs, V5_SCHEMA, 2000, usage)
        msgs.append({"role": "assistant", "content": content})
        try:
            step = json.loads(content)
            tool, args = step["tool"], step.get("arguments") or {}
        except Exception:
            tool, args = "invalid", {"raw": (content or "")[:200]}
        key = json.dumps([tool, args], sort_keys=True)
        repeat = key in failed
        with tool_span(tool, args) as s:
            if repeat:
                out, ok, done = (f"You already made this exact call and it failed with: {failed[key][:300]}\n"
                                 "Do something different."), False, False
            elif tool == "invalid":
                out, ok, done = "Reply with valid JSON.", False, False
            else:
                out, ok, done = run_tool6(wf, tool, args, start)
            s.set_attribute("gen_ai.tool.output", out[:4000])
            s.set_attribute("repair.repeated_call", repeat)
            if not ok:
                s.status = "error"
                failed.setdefault(key, out)
        log.append(step_log(usage, tool, args, ok, out, repeat))
        msgs.append({"role": "user", "content": f"Tool result:\n{out}"})
        if done:
            accepted = True
            break
    if not accepted:            # fail safe: never hand back a repair the guard did not accept
        log.append({"tool": "give_up", "args": {}, "ok": False, "repeat": False,
                    "result": "No accepted submit within 12 steps: returning the workflow unchanged.",
                    "in": 0, "out_tok": 0, "ms": 0})
        return start
    return wf


# ---------------------------------------------------------------- v7: show the exact value, guard the literal text
# Fixes for what the held-out set 3 traces showed for v6 (after the referee stopped ignoring text outside {{ }}):
# a lost "}}" leaves "={{ $json.send " with a trailing space; v6's hint pointed straight at edit_field, the model's
# "old" text dropped the invisible space, and the space was left after the new "}}" (24 of 24 silent changes).
# v7 quotes the field's current value in the hint, and its submit refuses a repair that changed the text outside
# {{ }}, or that leaves only whitespace or an unmatched closing bracket after the last "}}". Frozen before set 4.

def literal_problems(start, wf):
    from cases import walk
    from referee import expr_segments
    probs = []
    before = {n.get("id"): n for n in start["nodes"]}
    for n in wf["nodes"]:
        b = before.get(n.get("id"))
        if not b:
            continue
        old_fields = dict(walk(b.get("parameters", {})))
        for path, s in walk(n.get("parameters", {})):
            if not s.startswith("="):
                continue
            segs = expr_segments(s)
            if segs is None:
                continue
            lits = [t for code, t in segs if not code]
            old = old_fields.get(path)
            old_segs = expr_segments(old) if isinstance(old, str) and old.startswith("=") else None
            where = f"{n['name']} {path_str(path)}"
            if old_segs is not None:
                if [t for code, t in old_segs if not code] != lits:
                    probs.append(f"- {where}: the text outside {{{{ }}}} changed; only the expression should change")
                continue
            if lits[-1] and not lits[-1].strip():
                probs.append(f"- {where}: {json.dumps(lits[-1])} is left after the last }}}}; remove it")
            joined = "".join(lits)
            if sum(joined.count(c) for c in ")]}") > sum(joined.count(c) for c in "([{"):
                probs.append(f"- {where}: a closing bracket was left outside {{{{ }}}}: {json.dumps(s[-60:])}")
    return probs


def findings_text7(wf):
    out = []
    for line in findings_text6(wf).splitlines():
        out.append(line)
        m = re.match(r'\s+suggested fix: edit_field \{"node": (".*?"), "path": (".*?"), \.\.\.\}$', line)
        if m:
            node, path = json.loads(m.group(1)), json.loads(m.group(2))
            n = next((x for x in wf["nodes"] if x["name"] == node), None)
            from cases import walk
            value = dict(walk((n or {}).get("parameters", {}))).get(parse_path(path))
            if isinstance(value, str):
                tool = "set_field" if len(value) < 400 else "edit_field"
                out[-1] = (f'    suggested fix: {tool} on {json.dumps(node)} {json.dumps(path)}; its exact current value is '
                           f'{json.dumps(value[-160:] if len(value) > 160 else value, ensure_ascii=False)}'
                           + (" (the end of it)" if len(value) > 160 else ""))
    return "\n".join(out)


def run_tool7(wf, tool, a, start):
    if tool == "lint":
        return findings_text7(wf), True, False
    if tool == "submit":
        problems = guard_problems(start, wf) + literal_problems(start, wf)
        if problems:
            return "Refused:\n" + "\n".join(problems), False, False
        return "Accepted.", True, True
    return run_tool5(wf, tool, a, start)


def run_v7(case, usage, log, max_steps=12):
    wf = copy.deepcopy(case["broken"])
    start = copy.deepcopy(case["broken"])
    msgs = [{"role": "system", "content": V6_SYSTEM},
            {"role": "user", "content": f"This n8n workflow is broken. The checker says:\n{findings_text7(wf)}"}]
    failed, accepted = {}, False
    for _ in range(max_steps):
        shorten_history(msgs)
        content, _ = chat(msgs, V5_SCHEMA, 2000, usage)
        msgs.append({"role": "assistant", "content": content})
        try:
            step = json.loads(content)
            tool, args = step["tool"], step.get("arguments") or {}
        except Exception:
            tool, args = "invalid", {"raw": (content or "")[:200]}
        key = json.dumps([tool, args], sort_keys=True)
        repeat = key in failed
        with tool_span(tool, args) as s:
            if repeat:
                out, ok, done = (f"You already made this exact call and it failed with: {failed[key][:300]}\n"
                                 "Do something different."), False, False
            elif tool == "invalid":
                out, ok, done = "Reply with valid JSON.", False, False
            else:
                out, ok, done = run_tool7(wf, tool, args, start)
            s.set_attribute("gen_ai.tool.output", out[:4000])
            s.set_attribute("repair.repeated_call", repeat)
            if not ok:
                s.status = "error"
                failed.setdefault(key, out)
        log.append(step_log(usage, tool, args, ok, out, repeat))
        msgs.append({"role": "user", "content": f"Tool result:\n{out}"})
        if done:
            accepted = True
            break
    if not accepted:            # fail safe, as in v6
        log.append({"tool": "give_up", "args": {}, "ok": False, "repeat": False,
                    "result": "No accepted submit within 12 steps: returning the workflow unchanged.",
                    "in": 0, "out_tok": 0, "ms": 0})
        return start
    return wf


# ---------------------------------------------------------------- silent changes become Sentry issues

def change_kinds(changes):
    """Group a referee diff into kinds, so Sentry Issues collects one issue per kind of silent change."""
    kinds = set()
    for c in changes:
        if c.startswith("connections"):
            kinds.add("connections changed")
        elif re.search(r"\.type: ", c):
            kinds.add("node type changed")
        elif re.search(r"\.model\b", c):
            kinds.add("AI model changed")
        elif re.search(r"\.(jsCode|pythonCode|functionCode)\b", c):
            kinds.add("code changed")
        elif c.endswith(": added") or c.endswith(": removed"):
            kinds.add("fields added or removed")
        elif c != "node id changed":
            kinds.add("parameter changed")
    return sorted(kinds)


def report_issue(outcome, changes, version, case):
    scope = sentry_sdk.get_current_scope()
    scope.set_tag("repair.version", version)
    scope.set_tag("repair.case", case["id"])
    scope.set_tag("repair.break", case["kind"])
    if outcome == "changed_behaviour":
        for kind in change_kinds(changes) or ["unknown"]:
            scope.fingerprint = ["silent-change", kind]
            scope.set_context("referee", {"outcome": outcome, "changes": changes[:20]})
            sentry_sdk.capture_message(f"Lint-clean repair changed the workflow: {kind}", level="warning")
    elif outcome == "still_broken":
        scope.fingerprint = ["still-broken", version]
        scope.set_context("referee", {"outcome": outcome, "changes": changes[:20]})
        sentry_sdk.capture_message(f"Repair gave up with lint errors left ({version})", level="error")


# ---------------------------------------------------------------- one traced run

VERSIONS = {"v1": run_v1, "v2": run_v2, "v3": run_v3, "v4": run_v4, "v5": run_v5, "v6": run_v6, "v7": run_v7}


def run(case, version, run_no):
    """version: v1..v5, or v1t..v5t for the same agent with the model's thinking turned on."""
    think = version.endswith("t")
    usage, log = {"in": 0, "out": 0, "calls": 0, "think": think}, []
    conv = f"{version}:{case['id']}:{run_no}:{uuid.uuid4().hex[:6]}"
    t0 = time.time()
    with sentry_sdk.isolation_scope():
        sentry_sdk.new_trace()
        sentry_sdk.ai.set_conversation_id(conv)
        with sentry_sdk.start_span(name=f"invoke_agent n8n-repair-{version}", attributes={
                "sentry.op": "gen_ai.invoke_agent", "gen_ai.operation.name": "invoke_agent",
                "gen_ai.agent.name": f"n8n-repair-{version}", "gen_ai.request.model": MODEL,
                "repair.version": version, "repair.case": case["id"], "repair.break": case["kind"],
                "repair.set": case.get("set", "tuned"), "repair.thinking": think,
                "repair.run": run_no, "repair.lint_errors_before": len(errors(case["broken"]))}) as root:
            fixed = VERSIONS[version.rstrip("t")](case, usage, log)
            outcome, left, changes = judge(case["original"], fixed)
            tool_errors = sum(1 for x in log if x.get("ok") is False)
            repeats = sum(1 for x in log if x.get("repeat"))
            root.set_attributes({"repair.outcome": outcome, "repair.lint_errors_after": left,
                                 "repair.silent_changes": len(changes), "repair.tool_errors": tool_errors, "repair.repeated_calls": repeats,
                                 "repair.input_tokens": usage["in"], "repair.output_tokens": usage["out"]})
            if outcome not in ("correct", "cosmetic_only"):
                root.status = "error"
            report_issue(outcome, changes, version, case)
            trace_id = root.trace_id
    return {"version": version, "case": case["id"], "kind": case["kind"], "set": case.get("set", "tuned"),
            "run": run_no, "outcome": outcome, "thinking": think,
            "lint_errors_after": left, "changes": changes, "tokens_in": usage["in"], "tokens_out": usage["out"],
            "calls": usage["calls"], "tool_errors": tool_errors, "seconds": round(time.time() - t0, 1),
            "repeats": repeats, "log": log, "per_call": usage.get("per_call", []), "conversation": conv,
            "trace_id": trace_id, "fixed": fixed}
