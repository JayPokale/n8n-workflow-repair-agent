# n8n workflow repair agent, traced with Sentry

An agent that repairs broken n8n workflows, and a benchmark that checks whether a repair really worked. Every run is traced with Sentry Agent Tracing (model calls, tool calls, tokens, conversations).

A repair is judged by two referees:

1. **n8n-lint** (`n8n_lint.py`, also free online at [studio.jaypokale.me/n8n-workflow-checker](https://studio.jaypokale.me/n8n-workflow-checker)): is the workflow valid?
2. **A diff against the original** (`referee.py`): does it still do the same thing? Nodes are matched by id, so renaming a node back and updating every reference both count; whitespace inside expressions, node positions and escape-only rewrites are ignored.

Each run ends as **correct**, **cosmetic only**, **behaviour changed** (lint-clean but different) or **still broken**.

![One v4 repair](docs/img/demo.gif)

## Results

Qwen 122B on a self-hosted vLLM server, 3 runs per case. Full tables: [`results/scorecard.md`](results/scorecard.md).

| Result | v1 | v2 | v3 | v4 | v1 held-out | v4 held-out |
|---|---|---|---|---|---|---|
| Correct | 59/72 | 66/72 | 69/72 | **72/72** | 72/90 | 71/90 |
| Behaviour changed | 1 | 0 | 3 | 0 | 1 | 1 |
| Median output tokens | 5,604 | 120 | 114 | 135 | 5,258 | 149 |
| Median time | 40.8 s | 2.1 s | 1.9 s | 2.8 s | 38.0 s | 2.8 s |

- **v1** pastes the whole workflow and gets the whole workflow back. It passes the linter but sometimes changes things nobody asked for (it swapped `gpt-5-mini` for `gpt-4o-mini`).
- **v2** uses small tools and a `submit` the linter can refuse.
- **v3** edits one field by path and refuses an identical failed call.
- **v4** edits text inside a field, won't rewrite long fields whole, and shortens old tool results.
- **Held-out:** 30 cases built from different nodes, plus one break type no version was designed for (a connection to a misspelt node). v2–v4 were never tuned on them.

## Run it

```bash
pip install -r requirements.txt
export MODEL_BASE_URL=http://localhost:8000/v1   # any OpenAI-compatible endpoint with json_schema output
export MODEL_NAME=your-model MODEL_API_KEY=...    # key optional for local servers
export SENTRY_DSN=https://...                      # your Sentry project's DSN

python cases.py                                   # list the broken cases (--heldout for the unseen set)
python bench.py mylabel --versions v1,v4 --runs 3 # results go to out/mylabel.jsonl and to Sentry
python score.py out/mylabel.jsonl                 # scorecard
python explain.py out/mylabel.jsonl               # what changed in every run that isn't plainly correct
python demo.py booking-agent:expr                 # one v4 repair, step by step
```

The server doesn't need tool-call support: the model answers with JSON held to a schema and the agent runs the tool itself.

## Files

| File | What it does |
|---|---|
| `cases.py` | builds broken workflows from `workflows/` (rename, missing `}}`, wrong-case reference; held-out adds a broken connection) |
| `referee.py` | the diff against the original |
| `agent.py` | the four agent versions and the Sentry spans |
| `bench.py` | runs cases × versions × runs in parallel |
| `score.py`, `explain.py` | scorecard and per-run diffs |
| `n8n_lint.py` | the workflow checker |
| `results/` | the published runs for the 5 public workflows (4 more were used in the scorecard but aren't public) |

## Sentry setup

- `OpenAIIntegration` creates the `gen_ai.chat` spans (tokens included) for any OpenAI-compatible endpoint.
- `invoke_agent` and `execute_tool` spans are added by hand, with one trace per run (`sentry_sdk.new_trace()`) and a conversation id per run.
- Every run carries `repair.*` attributes (`repair.version`, `repair.case`, `repair.outcome`, `repair.lint_errors_after`, `repair.silent_changes`, `repair.repeated_calls`, …), so Explore can group and filter by them.
- The `httpx2` and `stdlib` integrations are turned off, because their spans would carry the model server's URL.
