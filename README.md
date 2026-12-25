# n8n workflow repair agent, traced with Sentry

An agent that repairs broken n8n workflows, six versions of it, and a benchmark that checks whether a repair really worked. Every run is traced with Sentry Agent Tracing: model calls, tool calls, tokens, conversations, and an Issue for every silent change.

**▶ [Watch the 2-minute video](https://youtu.be/3ZLH16LyDdk)** · **[Replay every run](https://jaypokale.github.io/n8n-workflow-repair-agent/)** (and check a repair of your own, in your browser) · **[Read the DEV post](https://dev.to/jaypokale/72-of-72-on-my-tests-71-of-90-on-new-ones-tracing-an-n8n-repair-agent-with-sentry-2jhm)**

A repair is judged by two referees:

1. **n8n-lint** (`n8n_lint.py`, also free online at [studio.jaypokale.me/n8n-workflow-checker](https://studio.jaypokale.me/n8n-workflow-checker)): is the workflow valid?
2. **A diff against the original** (`referee.py`, ported to the browser as `docs/referee.js`, identical on every recorded repair): does it still do the same thing? Nodes are matched by id, so renaming a node back and updating every reference both count; whitespace inside expressions, node positions and escape-only rewrites are ignored.

Each run ends as **correct**, **cosmetic only**, **behaviour changed** (lint-clean but different) or **still broken**.

## Results

Qwen 122B on a self-hosted vLLM server, 3 runs per case, 4,134 traced repairs in all. Each version was changed only after reading the previous version's traces, and each held-out set was generated after the version it tests was frozen ([`results/frozen.txt`](results/frozen.txt)). Full tables: [`results/scorecard.md`](results/scorecard.md).

Correct runs (lint-clean and the same behaviour as the original):

| | v1 paste | v2 | v3 | v4 | v5 | v6 |
|---|---|---|---|---|---|---|
| Tuned set (24 cases) | 57/72 | 66/72 | 69/72 | **72/72** | 72/72 | 72/72 |
| Held-out set 1 (30 cases) | 67/90 | 86/90 | 74/90 | 73/90 | **89/90** | 89/90 |
| Held-out set 2 (58 cases) | 124/174 | 137/174 | 146/174 | 134/174 | 142/174 | 168/174 |
| Held-out set 3 (66 cases, after v6 was frozen) | 151/198 | 147/198 | 141/198 | 134/198 | 175/198 | **193/198** |
| Silent behaviour changes on held-out set 3 | 14 | 2 | 7 | 4 | 2 | 5 |
| Left broken on held-out set 3 | 7 | 49 | 50 | 60 | 21 | **0** |
| Median time on held-out set 3 | 45.5 s | 2.6 s | 3.0 s | 3.5 s | 3.1 s | **2.2 s** |

(Recording 2 for the tuned and first two held-out sets; v5 and v6 were built from the failures on held-out sets 1 and 2, so those are their development sets.)

- **v1** pastes the whole workflow and gets the whole workflow back. It passes the linter but changes things nobody asked for: it swapped `gpt-5-mini` for `gpt-4o-mini` in 10 runs (v3 and v4 did it 3 more times while editing fields), because a model newer than its training data looks like a typo to it.
- **v2** uses small tools and a `submit` the linter can refuse.
- **v3** edits one field by path and refuses an identical failed call.
- **v4** edits text inside a field, won't rewrite long fields whole, and shortens old tool results.
- **v5** can see and fix connections, suggests the closest node name, and its submit refuses self-loops, deleted nodes and type changes.
- **v6** puts the exact fix in each lint error (rename back, retarget a connection, the field path) and never returns a repair its own submit refused.
- **Thinking:** turning on the model's thinking made v4 worse (58/90 vs 73/90, 4.6× slower) and v5 better (155/174 vs 142/174). It can't add a missing tool, but it helps pick among the right ones.

## Run it

```bash
pip install -r requirements.txt
export MODEL_BASE_URL=http://localhost:8000/v1   # any OpenAI-compatible endpoint with json_schema output
export MODEL_NAME=your-model MODEL_API_KEY=...    # key optional for local servers
export SENTRY_DSN=https://...                      # your Sentry project's DSN

python cases.py --third                                         # list held-out set 3 (also --heldout, --fresh)
python bench.py mylabel --versions v1,v6 --sets heldout3 --runs 3   # results in out/mylabel.jsonl and in Sentry
python score.py out/mylabel.jsonl                               # scorecard (also reads results/*.jsonl.gz)
python explain.py out/mylabel.jsonl                             # what changed in every run that isn't plainly correct
python demo.py booking-agent:expr                               # one v4 repair, step by step
python export_site.py out/mylabel.jsonl --out docs/data         # data for the replay site (python3 -m http.server -d docs)
```

The model server doesn't need tool-call support: the model answers with JSON held to a schema and the agent runs the tool itself. Versions ending in `t` (`v6t`) turn the model's thinking on.

## Files

| File | What it does |
|---|---|
| `cases.py` | builds broken workflows from `workflows/`: the tuned set and three held-out sets (renames, lost `}}` / `)` / quotes, misspelt references and connections, trailing spaces, two breaks at once) |
| `referee.py` | the diff against the original |
| `agent.py` | v1 to v6, the Sentry spans, and one Sentry Issue per kind of silent change |
| `bench.py` | runs cases × versions × runs in parallel (`--fill` re-runs anything a connection error lost) |
| `score.py`, `explain.py`, `report.py` | scorecard, per-run diffs, every number the post and video quote |
| `export_site.py`, `docs/` | the replay site (GitHub Pages) and its data, with private workflows redacted |
| `results/` | the published runs for the 5 public workflows (`.jsonl.gz`), the full scorecard and the freeze hashes |

## Sentry setup

- `OpenAIIntegration` creates the `gen_ai.chat` spans (tokens included) for any OpenAI-compatible endpoint.
- `invoke_agent` and `execute_tool` spans are added by hand, with one trace per run (`sentry_sdk.new_trace()`) and a conversation id per run.
- Every run carries `repair.*` attributes (`repair.version`, `repair.case`, `repair.set`, `repair.outcome`, `repair.silent_changes`, `repair.repeated_calls`, …), so Explore can group and filter by them, and a metric monitor alerts on `repair.outcome:changed_behaviour`.
- A silent change is also captured as a Sentry Issue, fingerprinted by kind (`AI model changed`, `connections changed`, `code changed`, …), so Issues groups them.
- The `httpx2` and `stdlib` integrations are turned off, because their spans would carry the model server's URL.

Four of the nine workflows the cases are built from aren't public. The scorecard counts them; their runs aren't in `results/`, and the replay site hides their contents.
