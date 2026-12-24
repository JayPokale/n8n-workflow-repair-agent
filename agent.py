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

from cases import errors
from referee import judge

# Any OpenAI-compatible chat endpoint that supports response_format json_schema (vLLM, llama.cpp, OpenAI, ...).
MODEL = os.environ["MODEL_NAME"]
client = OpenAI(base_url=os.environ["MODEL_BASE_URL"], api_key=os.environ.get("MODEL_API_KEY", "none"), timeout=600)
NO_THINK = {"chat_template_kwargs": {"enable_thinking": False}}  # Qwen chat template: answer without a thinking block


def findings_text(wf):
    errs = errors(wf)
    return "\n".join(f"- [{f.code}] {f.node}: {f.message}" for f in errs) or "No errors."


def chat(messages, schema, max_tokens, usage):
    r = client.chat.completions.create(
        model=MODEL, messages=messages, max_tokens=max_tokens, temperature=0.2,
        response_format={"type": "json_schema", "json_schema": {"name": "reply", "schema": schema}},
        extra_body=NO_THINK)
    usage["in"] += r.usage.prompt_tokens
    usage["out"] += r.usage.completion_tokens
    usage["calls"] += 1
    return r.choices[0].message.content, r.choices[0].finish_reason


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
    log.append({"finish": finish, "chars": len(content or "")})
    with tool_span("apply_workflow", {"chars": len(content or "")}) as s:
        try:
            wf = json.loads(content)["workflow"]
            s.set_attribute("gen_ai.tool.output", f"{len(wf.get('nodes', []))} nodes")
            return wf
        except Exception as e:  # truncated or invalid JSON
            s.status = "error"
            s.set_attribute("gen_ai.tool.output", f"invalid JSON: {e}"[:500])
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
        log.append({"tool": tool, "ok": ok})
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
        log.append({"tool": tool, "ok": ok, "repeat": repeat})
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
        log.append({"tool": tool, "ok": ok, "repeat": repeat})
        msgs.append({"role": "user", "content": f"Tool result:\n{out}"})
        if done:
            break
    return wf


# ---------------------------------------------------------------- one traced run

def run(case, version, run_no):
    usage, log = {"in": 0, "out": 0, "calls": 0}, []
    conv = f"{version}:{case['id']}:{run_no}:{uuid.uuid4().hex[:6]}"
    t0 = time.time()
    with sentry_sdk.isolation_scope():
        sentry_sdk.new_trace()
        sentry_sdk.ai.set_conversation_id(conv)
        with sentry_sdk.start_span(name=f"invoke_agent n8n-repair-{version}", attributes={
                "sentry.op": "gen_ai.invoke_agent", "gen_ai.operation.name": "invoke_agent",
                "gen_ai.agent.name": f"n8n-repair-{version}", "gen_ai.request.model": MODEL,
                "repair.version": version, "repair.case": case["id"], "repair.break": case["kind"],
                "repair.run": run_no, "repair.lint_errors_before": len(errors(case["broken"]))}) as root:
            fixed = {"v1": run_v1, "v2": run_v2, "v3": run_v3, "v4": run_v4}[version](case, usage, log)
            outcome, left, changes = judge(case["original"], fixed)
            tool_errors = sum(1 for x in log if x.get("ok") is False)
            repeats = sum(1 for x in log if x.get("repeat"))
            root.set_attributes({"repair.outcome": outcome, "repair.lint_errors_after": left,
                                 "repair.silent_changes": len(changes), "repair.tool_errors": tool_errors, "repair.repeated_calls": repeats,
                                 "repair.input_tokens": usage["in"], "repair.output_tokens": usage["out"]})
            if outcome not in ("correct", "cosmetic_only"):
                root.status = "error"
    return {"version": version, "case": case["id"], "kind": case["kind"], "run": run_no, "outcome": outcome,
            "lint_errors_after": left, "changes": changes, "tokens_in": usage["in"], "tokens_out": usage["out"],
            "calls": usage["calls"], "tool_errors": tool_errors, "seconds": round(time.time() - t0, 1),
            "repeats": repeats, "log": log, "conversation": conv, "fixed": fixed}
