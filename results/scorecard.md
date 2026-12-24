# Scorecard (all 9 workflows)

Counts only. The 4 workflows that aren't public are included here but not in `results/*.jsonl`.

## Tuned set: 24 cases × 3 runs per version

| | v1 | v2 | v3 | v4 |
|---|---|---|---|---|
| Runs | 72 | 72 | 72 | 72 |
| Correct (lint clean, same behaviour) | 59 of 72 | 66 of 72 | 69 of 72 | 72 of 72 |
| Lint clean, cosmetic rewrites only | 12 of 72 | 0 of 72 | 0 of 72 | 0 of 72 |
| Lint clean, behaviour changed | 1 of 72 | 0 of 72 | 3 of 72 | 0 of 72 |
| Still broken | 0 of 72 | 6 of 72 | 0 of 72 | 0 of 72 |
| Median input tokens | 5,893 | 3,382 | 2,866 | 3,220 |
| Median output tokens | 5,604 | 120 | 114 | 135 |
| Total tokens | 709,400 | 357,342 | 452,691 | 295,719 |
| Median seconds | 40.8 | 2.1 | 1.9 | 2.8 |
| Max seconds | 57.5 | 10.1 | 60.1 | 16.4 |
| Model calls (median) | 1 | 5 | 4 | 4 |
| Failed tool calls (total) | 0 | 63 | 7 | 10 |
| Identical failed call repeated | 0 | 0 | 4 | 0 |

By break type (correct / runs):
  v1: expr 21/27, rename 23/27, typo 15/18
  v2: expr 21/27, rename 27/27, typo 18/18
  v3: expr 27/27, rename 27/27, typo 15/18
  v4: expr 27/27, rename 27/27, typo 18/18


## Held-out set: 30 unseen cases × 3 runs

| | v1 | v4 |
|---|---|---|
| Runs | 90 | 90 |
| Correct (lint clean, same behaviour) | 72 of 90 | 71 of 90 |
| Lint clean, cosmetic rewrites only | 11 of 90 | 0 of 90 |
| Lint clean, behaviour changed | 1 of 90 | 1 of 90 |
| Still broken | 6 of 90 | 18 of 90 |
| Median input tokens | 5,284 | 3,470 |
| Median output tokens | 5,258 | 149 |
| Total tokens | 843,603 | 513,046 |
| Median seconds | 38.0 | 2.8 |
| Max seconds | 56.6 | 20.7 |
| Model calls (median) | 1 | 6 |
| Failed tool calls (total) | 0 | 67 |
| Identical failed call repeated | 0 | 7 |

By break type (correct / runs):
  v1: conn 21/27, expr 21/27, rename 21/27, typo 9/9
  v4: conn 17/27, expr 27/27, rename 18/27, typo 9/9

