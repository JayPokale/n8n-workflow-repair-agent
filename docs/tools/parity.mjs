// Checks that referee.js (the browser referee) agrees exactly with referee.py.
//
// usage: node docs/tools/parity.mjs [file.jsonl]        (Node 20 or later, no packages needed)
//
// Each line of the file is one recorded repair, judged by referee.py:
//   {"case": ..., "version": ..., "original": {...}, "fixed": {...},
//    "expected": {"outcome": ..., "lint_errors_left": ..., "changes": [...]}}
// A line may instead expect an error ("expected": {"error": "..."}) when referee.py raised one.
// Prints every mismatch and a final "N/N identical" line; exits with 1 on any mismatch.
import { readFileSync } from "node:fs";
import { judge } from "../referee.js";

const file = process.argv[2] || "/tmp/claude-1000/parity.jsonl";
let text;
try {
  text = readFileSync(file, "utf8");
} catch (e) {
  console.error(`Can't read ${file}: ${e.message}`);
  process.exit(2);
}
const lines = text.split("\n").filter((line) => line.trim());

let same = 0;
for (const [i, line] of lines.entries()) {
  const row = JSON.parse(line);
  const want = row.expected;
  let got;
  try {
    got = judge(row.original, row.fixed);
  } catch (e) {
    got = { error: e.message };
  }
  const label = `line ${i + 1} (${row.case ?? "?"}, ${row.version ?? "?"})`;
  if (want.error !== undefined || got.error !== undefined) {
    if (want.error !== undefined && got.error !== undefined) {
      same++;
    } else {
      console.log(`MISMATCH ${label}: expected ${want.error !== undefined ? `an error (${want.error})` : want.outcome}, ` +
        `got ${got.error !== undefined ? `an error (${got.error})` : got.outcome}`);
    }
    continue;
  }
  const problems = [];
  if (got.outcome !== want.outcome) problems.push(`outcome ${got.outcome}, expected ${want.outcome}`);
  if (got.lintErrorsLeft !== want.lint_errors_left) {
    problems.push(`lint errors left ${got.lintErrorsLeft}, expected ${want.lint_errors_left}`);
  }
  if (JSON.stringify(got.changes) !== JSON.stringify(want.changes)) {
    problems.push(`changes differ (${got.changes.length} lines, expected ${want.changes.length})`);
    const n = Math.max(got.changes.length, want.changes.length);
    for (let k = 0; k < n; k++) {
      if (got.changes[k] !== want.changes[k]) {
        problems.push(`  [${k}] expected: ${JSON.stringify(want.changes[k])}`);
        problems.push(`  [${k}] got:      ${JSON.stringify(got.changes[k])}`);
      }
    }
  }
  if (problems.length) console.log(`MISMATCH ${label}:\n  ${problems.join("\n  ")}`);
  else same++;
}

console.log(`${same}/${lines.length} identical`);
process.exit(same === lines.length ? 0 : 1);
