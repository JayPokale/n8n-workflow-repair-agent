# The replay site

A static site, served by GitHub Pages from this `docs/` folder, that replays every recorded repair run:

- **Overview**: what the agent does, the two referees, and correct runs per version and test set (computed from the data).
- **Scoreboard** (`#set=tuned`, `#set=heldout`, `#set=heldout2`, `#set=heldout3`, `#set=heldout4`): every case,
  every version, one mark per run.
- **Replay** (`#case=<id>&v=v1,v4,v5&run=1&step=3`): versions side by side, stepping in sync, with each tool call,
  its result, its tokens and time, the verdict, and a chart of input tokens per model call.
- **Check a repair** (`#check`, `#check&example=2`): paste an original and a repaired workflow; n8n-lint and the diff
  run in the browser. Nothing is uploaded.
- **Method** (`#method`): the model, the referees, the test sets, the versions, redaction, Sentry screenshots.

Plain HTML, CSS and ES modules. No build step, no packages, no requests outside this folder, so it also works
offline from any static host. All links between files are relative.

| File | What it is |
|---|---|
| `index.html`, `style.css`, `app.js` | the page, its styles, and the views (hash routing) |
| `referee.js` | the diff referee, ported line by line from `../referee.py` |
| `lib/lint.mjs` | n8n-lint for the browser (the same checker as `../n8n_lint.py`, in JavaScript) |
| `data/index.json`, `data/cases/*.json` | the recorded runs, written by `../export_site.py` |
| `examples/` | worked examples for the Check page (see below) |
| `img/` | Sentry screenshots, also used by the DEV post |
| `tools/parity.mjs`, `tools/make_parity.py` | the check that `referee.js` agrees with `referee.py` |
| `.nojekyll` | turns Jekyll off, so GitHub Pages serves the files as they are (`devto-post.md` contains Liquid-like tags that would break a Jekyll build) |
| `.gitignore` | keeps `*.jsonl` (parity files with every original workflow in full) out of the repo |
| `package.json` | only `{"type": "module"}`, so Node 20 loads `referee.js` as a module |

## How the data is produced

From the project folder, v1–v5 on the tuned set and held-out sets 1 and 2, plus v4t and v5t:

```bash
python3 export_site.py out/rec2.jsonl out/rec2-think.jsonl --out docs/data
```

Add v6 and held-out set 3 (v1–v6 and v6t), then v7 and held-out set 4 (v1–v7), as the site has it now:

```bash
python3 export_site.py out/rec2.jsonl out/rec2-think.jsonl out/rec2-v6.jsonl out/rec3.jsonl out/rec4.jsonl --out docs/data
```

Don't add `out/dev-v5.jsonl` or `out/dev-v6.jsonl`: they hold the same (case, version, run) as `rec2` and
`rec2-v6`. (`out/dev-v7.jsonl`, v7's development runs on held-out sets 2 and 3, isn't on the site.) The script stops when a run appears twice, because duplicates would double the counts. It also removes
case files that an older export left in `data/cases/`.

`export_site.py` reads recorded runs, judges each one again with the current `referee.py`, and writes:

- `data/index.json`: `model`, `versions` (`{v1: {title, what}, ...}`), `sets` (`{tuned: {title, what}, ...}`) and
  `cases`, one entry per case: `id`, `set`, `kind`, `what`, `workflow`, `private`, `errors_before`, `file`, and
  `summary` (per version: `outcomes` (one per run), `tokens_med`, `seconds_med`).
- `data/cases/<slug>.json`, one per case, loaded only when that case is opened: `lint_before` (the lint errors of the
  broken workflow) and `runs` (per version, a list of runs: `run`, `outcome`, `seconds`, `calls`, `tokens_in`,
  `tokens_out`, `tool_errors`, `repeats`, `changes`, and `steps`: `tool`, `args`, `ok`, `repeat`, `result`, `in`,
  `out_tok`, `ms`, plus `finish` for v1).

For the workflows that aren't public yet (`private: true`), only node names, field paths, fixed tool messages,
timings, token counts and outcomes are kept. These are replaced by a placeholder such as `[58 characters hidden]`:

- results that show a node's contents (`get_node`, `get_field`);
- every tool argument except node names, field paths and flags (so `old`, `new`, `value`, submit summaries and the
  raw text of replies that weren't valid JSON);
- the expression that n8n-lint quotes in a broken-expression error (in lint results, refused submits and
  `lint_before`), and the field value v7's hints quote (`its exact current value is "…"`) or its submit quotes when it
  refuses a stray bracket;
- the values in the referee's change lines (the path stays, e.g. `nodes.Send.parameters.url: changed (values hidden)`).

Then the script cuts every string from the private workflows into 25-character pieces, leaving out pieces that also
appear in a public workflow, in `lib/lint.mjs` or in a node name. It stops with an error if any remaining piece is
found in a private case file it is about to write.

The site reads whatever versions and sets the data contains. Nothing is hard-coded: the scoreboard columns, the
headline numbers and the "Start here" links are all computed from `data/index.json` (the one exception: the "v6
changed it silently; v7 didn't" link looks for that pattern on held-out set 4), so a new export replaces the
numbers everywhere. Unknown versions are shown after v1–v7, v4t, v5t, v6t. Sets with no cases in the data get no
scoreboard tab.

## Preview locally

```bash
python3 -m http.server -d docs
```

Then open <http://localhost:8000/>. Opening `index.html` straight from disk doesn't work, because browsers block
`fetch()` for `file://` pages.

## Check that the browser referee matches the Python one

```bash
python3 docs/tools/make_parity.py out/final.jsonl out/heldout.jsonl out/rec2.jsonl out/rec2-think.jsonl \
  out/rec2-v6.jsonl out/rec3.jsonl out/rec4.jsonl > /tmp/parity.jsonl   # all 5,205 recorded repairs, judged by referee.py
node docs/tools/parity.mjs /tmp/parity.jsonl  # Node 20+

# From a public clone, the published runs (5 public workflows) work the same way:
python3 docs/tools/make_parity.py results/*.jsonl.gz > /tmp/parity.jsonl && node docs/tools/parity.mjs /tmp/parity.jsonl
```

`parity.mjs` runs `judge()` from `referee.js` on every line, prints each mismatch (outcome, lint errors left, or a
change line) and ends with `N/N identical`. It exits with 1 on any mismatch. Keep the parity file out of the repo
(`docs/.gitignore` ignores `*.jsonl`): it holds every original workflow in full, private ones included.

`referee.js` copies Python's behaviour where it shows in the output: `json.dumps` formatting (ASCII escapes, `", "`
and `": "` separators, values cut at 60 characters plus `…`), keys sorted by code point, Python equality
(`1 == 1.0 == true`), Python's `\s`, and the places where `referee.py` raises an error. It matches on every recorded
repair. The differences left need input that n8n never exports (they are listed at the top of `referee.js`):

- `JSON.parse` keeps less than `json.loads`. A whole-number float prints as an integer (`1.0` as `1`, `1e16` as
  `10000000000000000`). Integers beyond 2^53 lose precision. Integer-like keys such as `"1"` come first, both when an
  object is printed and when it is read. `NaN` and `Infinity` literals are rejected.
- JavaScript strings are UTF-16, so two lone surrogates that end up side by side become one character.
- Node ids that aren't strings are keyed by their printed form, so `1` and `"1"` are one node here.
- `referee.py` stops with `RecursionError` at about 1,000 levels of nesting; `referee.js` goes deeper.
- The lint error count comes from `lib/lint.mjs`, an unchanged copy of the published linter. It differs from
  `n8n_lint.py` on a few rare characters in node references (JavaScript's `\s` and `.`), on non-string node names or
  connection targets, and on fields of the wrong type. Those fixes belong in the linter itself, not in this copy.

## Examples for the Check page

`examples/index.json` is a list of entries:

```json
[{"title": "Pasted into a chatbot: lint-clean, but the AI model changed",
  "file": "examples/v1-lead-qualifier-typo.json", "expected": "changed_behaviour"}]
```

`file` is relative to `docs/` (a bare file name is looked up in `examples/`). Each example file holds `title`,
`note`, `case`, `version`, `what_broke`, `original`, `repaired` and, optionally, `broken` (which adds a "Check the
broken workflow instead" button). `expected` is the verdict `referee.py` gave; the page says whether the browser
agrees. `original` and `repaired` may also be inline in the index entry, or file names of their own. A missing or
broken index just shows "No examples yet".

## Things to edit by hand

- The video link: `<a id="video-link" href="…">` in `index.html`.
- The intro, referee and method text: also in `index.html`. Tool descriptions per version are in `VERSION_TOOLS`
  and `TOOL_HELP` at the top of `app.js` (taken from the tool descriptions in `agent.py`).

## Publishing

GitHub: Settings → Pages → Deploy from a branch → `main`, folder `/docs`. The site then lives at
`https://jaypokale.github.io/n8n-workflow-repair-agent/`.
