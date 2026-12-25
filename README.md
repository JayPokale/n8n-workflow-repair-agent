# n8n workflow repair agent, traced with Sentry

An agent that repairs broken n8n workflows, seven versions of it, and a benchmark that checks whether a repair really worked. Runs are traced with Sentry Agent Tracing (Sentry kept traces for 4,416 of the 5,205 runs; see Sentry setup): model calls, tool calls, tokens, conversations, and an Issue for every silent change.

**▶ [Watch the 2½-minute video](https://youtu.be/T9GXI1synKE)** · **[Replay the runs](https://jaypokale.github.io/n8n-workflow-repair-agent/)** (and check a repair of your own, in your browser) · **[Read the DEV post](https://dev.to/jaypokale/72-of-72-on-my-tests-71-of-90-on-new-ones-tracing-an-n8n-repair-agent-with-sentry-2jhm)**

A repair is judged by two referees:

1. **n8n-lint** (`n8n_lint.py`, also free online at [studio.jaypokale.me/n8n-workflow-checker](https://studio.jaypokale.me/n8n-workflow-checker)): is the workflow valid?
2. **A diff against the original** (`referee.py`, ported to the browser as `docs/referee.js`, identical on all 5,205 recorded repairs): does it still do the same thing? Nodes are matched by id, so renaming a node back and updating every reference both count. Whitespace inside expression code, node positions and escape-only rewrites are ignored; the text outside `{{ }}` is compared exactly, because n8n keeps it.

Each run ends as **correct**, **cosmetic only**, **behaviour changed** (lint-clean but different) or **still broken**.

## Results

Qwen 122B on a self-hosted vLLM server, 3 runs per case, 5,205 recorded repairs in all (35.7M tokens). Each version was changed only after reading the previous version's traces. Held-out set 1 was built after v4 was finished; sets 2 to 4 were each run only after the version they test was frozen, and sets 3 and 4 were generated after it ([`results/frozen.txt`](results/frozen.txt)). Full tables: [`results/scorecard.md`](results/scorecard.md).

**A bug in my own referee.** Until 25 Dec, `referee.py` ignored all whitespace in an expression, including the text outside `{{ }}`. A fact-check of the write-up caught it: a repair that leaves a space after the closing `}}` turns `={{ $json.output.label }}` (`"hot"`) into `"hot "`, and an IF node that checks for `"hot"` would stop matching. Judged again with the fixed referee, 153 runs that had counted as correct became *behaviour changed*, every one of them a space left after `}}`. v4 and v5 drop from 72/72 to 66/72 on the tuned set, and v6 from 193/198 to 174/198 on held-out set 3. v7 was built to stop this, frozen, and then tested on a new held-out set 4.

Held-out set 4 (51 cases generated after v7 was frozen, 153 runs per version):

| | v1 paste | v2 | v3 | v4 | v5 | v6 | v7 |
|---|---|---|---|---|---|---|---|
| Correct | 121 | 133 | 107 | 106 | 146 | 129 | **147** |
| Cosmetic only | 30 | 0 | 0 | 0 | 0 | 0 | 0 |
| Behaviour changed (lint-clean) | 1 | 1 | 10 | 1 | 1 | 24 | 3 |
| Still broken | 1 | 19 | 36 | 46 | 6 | 0 | 3 |
| Median time | 51.0 s | 11.7 s | 13.5 s | 13.4 s | 6.2 s | 3.6 s | 3.8 s |
| Median cost per repair | $0.0137 | $0.0018 | $0.0020 | $0.0021 | $0.0011 | $0.0009 | **$0.0006** |

Costs use OpenRouter's listed price for Qwen3.5-122B-A10B ($0.26 per million input tokens, $2.08 per million output); the model ran on my own server. The server was busier during this recording than the earlier ones, so every version's times are higher.

Read it carefully. v7 has the most correct repairs, but only one more than v5, and recordings of the same runs agree on 436 of 468 outcomes, so that gap is noise. Pasting the whole workflow (v1) kept the behaviour in 151 of 153 runs on this set once cosmetic rewrites are counted, though on other sets it changed something in up to 21 of 174 runs. What v7 clearly did: it cut v6's silent changes from 24 to 3 at the lowest cost of any version.

Correct runs on every set:

| | v1 paste | v2 | v3 | v4 | v5 | v6 | v7 |
|---|---|---|---|---|---|---|---|
| Tuned set (24 cases) | 57/72 | 66/72 | 69/72 | 66/72 | 66/72 | 45/72 | |
| Held-out set 1 (30 cases) | 67/90 | 86/90 | 74/90 | 73/90 | 89/90 | 63/90 | |
| Held-out set 2 (58 cases) | 124/174 | 137/174 | 146/174 | 134/174 | 142/174 | 126/174 | |
| Held-out set 3 (66 cases, after v6 was frozen) | 151/198 | 147/198 | 141/198 | 134/198 | 175/198 | 174/198 | |
| Held-out set 4 (51 cases, after v7 was frozen) | 121/153 | 133/153 | 107/153 | 106/153 | 146/153 | 129/153 | **147/153** |

(Recording 2 for the tuned set and held-out sets 1 and 2, recording 3 for set 3, recording 4 for set 4. v5 was built from v4's failures on held-out set 1, v6 from v5's on set 2, and v7 from v6's silent changes on sets 1 to 3, so those are their development sets. v7 wasn't run on the tuned set or sets 1 to 3 in a recording; its development runs on sets 2 and 3 got 124 of 124.)

- **v1** pastes the whole workflow and gets the whole workflow back. It passes the linter but changes things nobody asked for: it swapped `gpt-5-mini` for `gpt-4o-mini` in 10 runs (v3 and v4 did it 3 more times while editing fields), because a model newer than its training data looks like a typo to it.
- **v2** uses small tools and a `submit` the linter can refuse.
- **v3** edits one field by path and refuses an identical failed call.
- **v4** edits text inside a field, won't rewrite long fields whole, and shortens old tool results.
- **v5** can see and fix connections, suggests the closest node name, and its submit refuses self-loops, deleted nodes and type changes.
- **v6** adds a suggested fix to lint errors (rename back, retarget a connection, or the path of the field to edit) and never returns a repair its own submit refused. It never left a workflow broken, but for a lost `}}` the model patched the field with `edit_field`, copied the text without its trailing space, and the space ended up after the new `}}`: 24 of its 153 runs on held-out set 4.
- **v7** quotes the field's exact current value in that hint, as JSON so a trailing space shows, and suggests `set_field` for fields under 400 characters. Its submit also refuses a repair that changed the text outside `{{ }}` of an expression that was valid, and, for one that was broken, only whitespace left after the last `}}` or a stray closing bracket outside `{{ }}`. That guard never fired, in development or on held-out set 4. On a lost `}}` on its own (15 runs), the model rewrote the whole value with `set_field`, as the hint suggested; next to a second break (18 runs) it still used `edit_field`, but copied the trailing space in 15. Its three silent changes got past the guard anyway. Twice an `edit_field` matched only part of a word and left `ook_url ` after the new `}}`, which isn't only whitespace. Once the hint itself misled: for a value between 160 and 400 characters it quotes only the last 160 but still suggests `set_field`, and the model wrote back just that tail, deleting the start of a reply template.
- **Thinking:** turning on the model's thinking made v4 worse (58/90 vs 73/90, 4.6× slower) and v5 better (155/174 vs 142/174), and changed little for v6 (175/198 vs 174/198). It can't add a missing tool, but it helps pick among the right ones.

## Run it

```bash
pip install -r requirements.txt
export MODEL_BASE_URL=http://localhost:8000/v1   # any OpenAI-compatible endpoint with json_schema output
export MODEL_NAME=your-model MODEL_API_KEY=...    # key optional for local servers
export SENTRY_DSN=https://...                      # your Sentry project's DSN

python cases.py --fourth                                        # list held-out set 4 (also --heldout, --fresh, --third)
python bench.py mylabel --versions v1,v7 --sets heldout4 --runs 3   # results in out/mylabel.jsonl and in Sentry
python score.py out/mylabel.jsonl                               # scorecard (also reads results/*.jsonl.gz)
python explain.py out/mylabel.jsonl                             # what changed in every run that isn't plainly correct
python demo.py booking-agent:expr                               # one v4 repair, step by step
python export_site.py out/mylabel.jsonl --out docs/data         # data for the replay site (python3 -m http.server -d docs)
```

The model server doesn't need tool-call support: the model answers with JSON held to a schema and the agent runs the tool itself. Versions ending in `t` (`v6t`) turn the model's thinking on.

## Files

| File | What it does |
|---|---|
| `cases.py` | builds broken workflows from `workflows/`: the tuned set and four held-out sets (renames, lost `}}` / `)` / `]` / quotes, misspelt references and connections, trailing spaces, two breaks at once) |
| `referee.py` | the diff against the original |
| `agent.py` | v1 to v7, the Sentry spans, and one Sentry Issue per kind of silent change |
| `bench.py` | runs cases × versions × runs in parallel (`--fill` re-runs anything a connection error lost) |
| `score.py`, `explain.py`, `report.py` | scorecard, per-run diffs, every number the post and video quote (`report.py` also counts the silent changes that are only a space after `}}`) |
| `export_site.py`, `docs/` | the replay site (GitHub Pages) and its data, with private workflows redacted |
| `results/` | the published runs for the 5 public workflows (`.jsonl.gz`), the full scorecard, `report.json` and the freeze hashes |

## Sentry setup

- `OpenAIIntegration` creates the `gen_ai.chat` spans (tokens included) for any OpenAI-compatible endpoint.
- `invoke_agent` and `execute_tool` spans are added by hand, with one trace per run (`sentry_sdk.new_trace()`) and a conversation id per run.
- Every run carries `repair.*` attributes (`repair.version`, `repair.case`, `repair.set`, `repair.outcome`, `repair.silent_changes`, `repair.repeated_calls`, …), so Explore can group and filter by them, and a metric monitor alerts on `repair.outcome:changed_behaviour`.
- A silent change is also captured as a Sentry Issue, fingerprinted by kind (`AI model changed`, `connections changed`, `code changed`, `parameter changed`, …), so Issues groups them.
- The `httpx2` and `stdlib` integrations are turned off, because their spans would carry the model server's URL.
- Sentry has a trace for every run of recordings 1 to 3, but only for 282 of recording 4's 1,071 runs. That recording ran several repairs at once against a busy model server, and the SDK dropped spans before sending them: Sentry's usage stats for those days list 5,826 spans discarded for backpressure and 3,350 for a full send queue. For a bulk run, send fewer at once or flush between runs. Every count in this README comes from the run files, not from Sentry.
- The `repair.outcome` attributes and silent-change Issues from recordings 1 to 3 were written at run time by the old referee, so in Sentry those runs still show the pre-fix verdicts.

Four of the nine workflows the cases are built from aren't public. The scorecard counts them; their runs aren't in `results/`, and the replay site hides their contents.
