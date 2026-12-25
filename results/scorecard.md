# Scorecard (all 9 workflows, every recording)

Counts only. 4 of the 9 workflows aren't public: they are counted here, but their runs are not in `results/*.jsonl.gz`. Every run is judged again with the current referee. Freeze times: [`frozen.txt`](frozen.txt).

## Recording 1 (24 Dec), tuned set

```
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

```

## Recording 1 (24 Dec), held-out set 1

```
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

```

## Recording 2 (25 Dec), tuned + held-out 1 + held-out 2, v1 to v6

```
| | v1 | v2 | v3 | v4 | v5 | v6 |
|---|---|---|---|---|---|---|
| Runs | 336 | 336 | 336 | 336 | 336 | 336 |
| Correct (lint clean, same behaviour) | 248 of 336 | 289 of 336 | 289 of 336 | 279 of 336 | 303 of 336 | 329 of 336 |
| Lint clean, cosmetic rewrites only | 46 of 336 | 0 of 336 | 0 of 336 | 0 of 336 | 0 of 336 | 0 of 336 |
| Lint clean, behaviour changed | 27 of 336 | 3 of 336 | 8 of 336 | 5 of 336 | 6 of 336 | 7 of 336 |
| Still broken | 15 of 336 | 44 of 336 | 39 of 336 | 52 of 336 | 27 of 336 | 0 of 336 |
| Median input tokens | 5,306 | 3,602 | 3,496 | 3,585 | 3,715 | 2,178 |
| Median output tokens | 5,268 | 138 | 135 | 156 | 151 | 129 |
| Total tokens | 3,246,040 | 2,706,720 | 2,289,793 | 2,057,316 | 1,798,032 | 882,657 |
| Median seconds | 46.0 | 2.4 | 2.5 | 2.9 | 2.8 | 2.2 |
| Max seconds | 275.6 | 45.7 | 96.3 | 54.5 | 9.5 | 7.4 |
| Model calls (median) | 1 | 5 | 5 | 5 | 5 | 4 |
| Failed tool calls (total) | 2 | 225 | 192 | 200 | 282 | 81 |
| Identical failed call repeated | 0 | 0 | 35 | 34 | 56 | 1 |

By break type (correct / runs):
  v1: combo 20/27, conn 42/54, expr 66/81, paren 21/27, rename 56/81, src 16/27, typo 27/39
  v2: combo 21/27, conn 51/54, expr 69/81, paren 24/27, rename 80/81, src 5/27, typo 39/39
  v3: combo 27/27, conn 45/54, expr 80/81, paren 26/27, rename 73/81, src 5/27, typo 33/39
  v4: combo 26/27, conn 39/54, expr 78/81, paren 23/27, rename 70/81, src 4/27, typo 39/39
  v5: combo 14/27, conn 54/54, expr 74/81, paren 21/27, rename 74/81, src 27/27, typo 39/39
  v6: combo 21/27, conn 54/54, expr 80/81, paren 27/27, rename 81/81, src 27/27, typo 39/39

```

## Recording 2, thinking turned on

```
| | v4t | v5t |
|---|---|---|
| Runs | 90 | 174 |
| Correct (lint clean, same behaviour) | 58 of 90 | 155 of 174 |
| Lint clean, cosmetic rewrites only | 0 of 90 | 0 of 174 |
| Lint clean, behaviour changed | 2 of 90 | 4 of 174 |
| Still broken | 30 of 90 | 15 of 174 |
| Median input tokens | 5,114 | 4,024 |
| Median output tokens | 1,153 | 696 |
| Total tokens | 855,820 | 1,370,615 |
| Median seconds | 12.7 | 7.4 |
| Max seconds | 86.9 | 217.8 |
| Model calls (median) | 7 | 5 |
| Failed tool calls (total) | 168 | 65 |
| Identical failed call repeated | 92 | 9 |

By break type (correct / runs):
  v4t: conn 10/27, expr 27/27, rename 12/27, typo 9/9
  v5t: combo 20/27, conn 27/27, expr 22/27, paren 23/27, rename 24/27, src 27/27, typo 12/12

```

## Recording 3 (25 Dec), held-out set 3

```
| | v1 | v2 | v3 | v4 | v5 | v6 | v6t |
|---|---|---|---|---|---|---|---|
| Runs | 198 | 198 | 198 | 198 | 198 | 198 | 198 |
| Correct (lint clean, same behaviour) | 151 of 198 | 147 of 198 | 141 of 198 | 134 of 198 | 175 of 198 | 193 of 198 | 196 of 198 |
| Lint clean, cosmetic rewrites only | 26 of 198 | 0 of 198 | 0 of 198 | 0 of 198 | 0 of 198 | 0 of 198 | 0 of 198 |
| Lint clean, behaviour changed | 14 of 198 | 2 of 198 | 7 of 198 | 4 of 198 | 2 of 198 | 5 of 198 | 2 of 198 |
| Still broken | 7 of 198 | 49 of 198 | 50 of 198 | 60 of 198 | 21 of 198 | 0 of 198 | 0 of 198 |
| Median input tokens | 5,258 | 3,544 | 4,172 | 4,930 | 4,144 | 2,201 | 2,201 |
| Median output tokens | 5,266 | 148 | 155 | 174 | 163 | 136 | 484 |
| Total tokens | 1,843,266 | 2,121,361 | 1,934,725 | 1,497,990 | 1,053,074 | 445,697 | 720,749 |
| Median seconds | 45.5 | 2.6 | 3.0 | 3.5 | 3.1 | 2.2 | 5.0 |
| Max seconds | 70.6 | 51.2 | 173.9 | 56.7 | 31.1 | 7.3 | 144.4 |
| Model calls (median) | 1 | 6 | 6 | 6 | 6 | 4 | 4 |
| Failed tool calls (total) | 0 | 100 | 194 | 225 | 187 | 21 | 18 |
| Identical failed call repeated | 0 | 0 | 29 | 46 | 41 | 0 | 1 |

By break type (correct / runs):
  v1: combo 22/27, conn 22/27, expr 17/24, paren 19/27, quote 21/27, rename 18/27, space 21/27, typo 11/12
  v2: combo 18/27, conn 18/27, expr 21/24, paren 27/27, quote 27/27, rename 24/27, space 0/27, typo 12/12
  v3: combo 13/27, conn 17/27, expr 24/24, paren 26/27, quote 24/27, rename 26/27, space 0/27, typo 11/12
  v4: combo 10/27, conn 11/27, expr 24/24, paren 27/27, quote 25/27, rename 25/27, space 0/27, typo 12/12
  v5: combo 27/27, conn 27/27, expr 24/24, paren 25/27, quote 24/27, rename 27/27, space 9/27, typo 12/12
  v6: combo 27/27, conn 27/27, expr 19/24, paren 27/27, quote 27/27, rename 27/27, space 27/27, typo 12/12
  v6t: combo 26/27, conn 27/27, expr 24/24, paren 26/27, quote 27/27, rename 27/27, space 27/27, typo 12/12

```
