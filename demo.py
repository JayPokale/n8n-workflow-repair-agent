"""Repair one case with v4 and print each step; --gif out.gif also renders the session as an animated GIF.

usage: python demo.py booking-agent:expr [--gif docs/img/demo.gif]
"""
import json
import os
import sys
import textwrap
import time

import sentry_sdk
from sentry_sdk.integrations.httpx2 import Httpx2Integration
from sentry_sdk.integrations.openai import OpenAIIntegration
from sentry_sdk.integrations.stdlib import StdlibIntegration

sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], traces_sample_rate=1.0, environment="demo",
                integrations=[OpenAIIntegration()], disabled_integrations=[Httpx2Integration(), StdlibIntegration()])

import agent  # noqa: E402
from cases import cases, errors  # noqa: E402
from referee import judge  # noqa: E402

case_id = sys.argv[1]
gif = sys.argv[sys.argv.index("--gif") + 1] if "--gif" in sys.argv else None
case = next(c for c in cases() + cases(heldout=True) if c["id"] == case_id)
lines = []


def say(s=""):
    for part in textwrap.wrap(s, 96, subsequent_indent="      ") or [""]:
        print(part)
        lines.append(part)


say(f"$ python demo.py {case_id}")
say(f"Broken: {case['what']}")
errs = errors(case["broken"])
say(f"Checker: {len(errs)} error{'s' * (len(errs) != 1)}")
for f in errs[:3]:
    say(f"  [{f.code}] {f.node}: {f.message}")
say()

step = {"n": 0}
real_tool = agent.run_tool4


def traced_tool(wf, tool, a):
    out, ok, done = real_tool(wf, tool, a)
    step["n"] += 1
    args = json.dumps(a, ensure_ascii=False)
    say(f"step {step['n']}  {tool} {args if len(args) < 150 else args[:147] + '…'}")
    first = out.splitlines()[0] if out else ""
    if tool == "get_node":
        first = f"{len(json.loads(out)['fields'])} fields"
    elif tool == "list_nodes":
        first = f"{len(json.loads(out))} nodes"
    say(f"   -> {'' if ok else 'FAILED: '}{first[:110]}")
    return out, ok, done


agent.run_tool4 = traced_tool
t0 = time.time()
r = agent.run(case, "v4", 0)
outcome, left, changes = judge(case["original"], r["fixed"])
say()
say(f"Referee: {outcome}" + (" (lint clean, same behaviour as the original)" if outcome == "correct" else ""))
say(f"{time.time() - t0:.1f} s · {r['calls']} model calls · {r['tokens_in']:,} input / {r['tokens_out']:,} output tokens"
    " · traced in Sentry")
sentry_sdk.flush()

if gif:
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype("/usr/share/fonts/TTF/DejaVuSansMono.ttf", 15)
    W, H, pad, lh = 960, 40 + 21 * max(len(lines), 14), 18, 21
    colours = {"$": "#7ee787", "step": "#79c0ff", "   ->": "#d2a8ff", "Referee": "#7ee787", "Checker": "#ffa657",
               "  [": "#ffa657", "Broken": "#ffa657"}
    frames = []
    for k in range(1, len(lines) + 1):
        im = Image.new("RGB", (W, H), "#0d1117")
        d = ImageDraw.Draw(im)
        for i, ln in enumerate(lines[:k]):
            c = next((v for p, v in colours.items() if ln.startswith(p)), "#e6edf3")
            if "FAILED" in ln:
                c = "#ff7b72"
            d.text((pad, pad + i * lh), ln, font=font, fill=c)
        frames.append(im)
    durations = [900] * (len(frames) - 1) + [5000]
    frames[0].save(gif, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=True)
    print("wrote", gif)
