// The second referee, ported line by line from referee.py.
//
// The linter (lib/lint.mjs) says whether a workflow is valid. This compares a repaired workflow with
// the original it was broken from and says whether it still does the same thing. Node names are
// mapped through node ids, so renaming a node back and updating every reference to the new name both
// count as correct. Whitespace in expression code and node positions are ignored; text outside {{ }} is
// literal in n8n, so it is compared exactly.
//
// judge(original, fixed) gives the same outcome and the same change strings as judge() in
// referee.py; tools/parity.mjs checks that on recorded runs. To get identical strings this file
// copies a few Python behaviours by hand: json.dumps formatting (ASCII escapes, ", " and ": "
// separators), dict keys sorted by code point, Python equality (1 == 1.0 == true), Python's \s and
// str(), and the places where Python would raise an error (we throw).
//
// Known limits. None of these occur in workflows n8n exports, and none occurs in any recorded run.
// - JSON.parse keeps less than Python's json.loads: a whole-number float prints as an integer (1.0 as
//   1, 1e16 as 10000000000000000); integers beyond 2^53 lose precision; integer-like keys such as
//   "1" come first when a whole object is printed, and are read first, so if two connection sources
//   map to the same node id, a source named "1" can win where Python keeps the last one; NaN and
//   Infinity literals are rejected (json.loads accepts them).
// - JavaScript strings are UTF-16: two lone surrogates that end up side by side (say, after
//   whitespace is removed) form one character here and stay two in Python.
// - Node ids that aren't strings: nodes are keyed by the printed id, so ids 1 and "1" are one node
//   here and two in Python (and 1 and true the reverse). n8n ids are always strings.
// - Nesting: referee.py stops with RecursionError at about 1,000 levels; this file goes deeper.
// - The lint error count comes from lib/lint.mjs, an unchanged copy of the published linter, which
//   differs from n8n_lint.py on unusual input: its node-reference pattern uses JavaScript's \s (no
//   U+001C-U+001F or U+0085, but U+FEFF) and "." (no CR, U+2028 or U+2029 after a backslash); it
//   compares connection targets as strings; and on fields of the wrong type (a null node type,
//   settings that aren't an object, a non-string node name) one side raises and the other doesn't.

import { lint } from "./lib/lint.mjs";

const IGNORED_NODE_KEYS = new Set(["name", "position", "id"]);
const SKIPPED_WORKFLOW_KEYS = new Set(["nodes", "connections", "pinData", "meta", "id", "versionId"]);

// Python's \s for str patterns. JavaScript's \s differs: it lacks \x1c-\x1f and \x85, and adds ﻿.
const WS = String.raw`[\t\n\v\f\r\x1c-\x20\x85\xa0  -     　]`;

// NODE_REF from n8n_lint.py: the dollar-paren, $items and $node forms with the name in quotes.
// Python's "." (anything but \n) and \s are spelled out. (lint.mjs has the same pattern written with
// JavaScript's own \s and ".", which differ on a few rare characters; see the limits above.)
export const NODE_REF = new RegExp(
  String.raw`\$(?:\(${WS}*|items\(${WS}*|node\[${WS}*)(['"])((?:\\[^\n]|(?!\1)[^\\])*)\1`, "g");
const JS_ESCAPE = /(?:\\u[0-9a-fA-F]{4})+/g;
// These two are global regexes: only use them with replace(), never test() or exec().

const isDict = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const pyType = (v) => (v === null || v === undefined ? "NoneType" : Array.isArray(v) ? "list"
  : typeof v === "object" ? "dict" : typeof v === "string" ? "str" : typeof v === "boolean" ? "bool" : "number");

// ---------------------------------------------------------------- small Python helpers

/** d.get(k, default): d must be a dict. */
function get(d, k, dflt = undefined) {
  if (!isDict(d)) throw new TypeError(`'${pyType(d)}' object has no attribute 'get'`);
  return Object.hasOwn(d, k) ? d[k] : dflt;
}

/** d[k]: d must be a dict that has k. */
function item(d, k) {
  if (!isDict(d)) throw new TypeError(`'${pyType(d)}' object is not subscriptable by "${k}"`);
  if (!Object.hasOwn(d, k)) throw new TypeError(`KeyError: '${k}'`);
  return d[k];
}

/** d.items(): d must be a dict. */
function items(d) {
  if (!isDict(d)) throw new TypeError(`'${pyType(d)}' object has no attribute 'items'`);
  return Object.entries(d);
}

/** Iterate like Python: a list gives its items, a dict its keys, a string its characters. */
function iter(v) {
  if (Array.isArray(v)) return v;
  if (isDict(v)) return Object.keys(v);
  if (typeof v === "string") return Array.from(v);
  throw new TypeError(`'${pyType(v)}' object is not iterable`);
}

/** Python truthiness of a JSON value, for "x or default". */
function truthy(v) {
  if (v === null || v === undefined || v === false || v === 0 || v === "") return false;
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "object") return Object.keys(v).length > 0;
  return true;
}
const or = (v, dflt) => (truthy(v) ? v : dflt);

/** A Map key with Python's dict-key equality: 1, 1.0 and True are one key; None is one key. */
function key(v) {
  if (typeof v === "string") return "s" + v;
  if (typeof v === "number" || typeof v === "boolean") return "n" + String(Number(v));
  if (v === null || v === undefined) return "z";
  throw new TypeError(`unhashable type: '${pyType(v)}'`);
}

/** "text" + v, which only works in Python when v is a string. */
function str(v) {
  if (typeof v !== "string") throw new TypeError(`can only concatenate str (not "${pyType(v)}") to str`);
  return v;
}

/** Python str() of a JSON scalar, as an f-string or str() call prints it. */
function pyStr(v) {
  if (typeof v === "string") return v;
  if (v === null || v === undefined) return "None";
  if (v === true) return "True";
  if (v === false) return "False";
  if (typeof v === "number") return pyNumber(v);
  throw new TypeError(`unhashable type: '${pyType(v)}'`);
}

/** Python == on JSON values: numbers and booleans compare by value, dicts ignore key order. */
function pyEq(a, b) {
  const numA = typeof a === "number" || typeof a === "boolean";
  const numB = typeof b === "number" || typeof b === "boolean";
  if (numA || numB) return numA && numB && Number(a) === Number(b);
  if (a === null || a === undefined || b === null || b === undefined) return (a ?? null) === (b ?? null);
  if (typeof a === "string" || typeof b === "string") return a === b;
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => pyEq(x, b[i]));
  }
  const ka = Object.keys(a);
  return ka.length === Object.keys(b).length && ka.every((k) => Object.hasOwn(b, k) && pyEq(a[k], b[k]));
}

/** Sort order of Python strings: by code point. Plain JS comparison goes by UTF-16 code unit, which
 * puts characters above U+FFFF (stored as surrogate pairs) before U+E000..U+FFFF. A lone surrogate
 * is one code point of its own, as in Python. */
function cmpCodePoints(a, b) {
  for (let i = 0; i < a.length && i < b.length;) {
    const x = a.codePointAt(i), y = b.codePointAt(i);
    if (x !== y) return x - y;
    i += x > 0xffff ? 2 : 1; // equal so far, so both strings move on by the same amount
  }
  return a.length - b.length;
}

// ---------------------------------------------------------------- json.dumps, Python style

/** repr() of a Python number. JSON.parse can't tell 1.0 from 1, so whole numbers print as ints.
 * String() writes them the way JSON.stringify (and so n8n) does, which is what Python reads back:
 * exact digits up to 2^53, the shortest digits padded with zeros above that, and from 1e21 on the
 * exponent form, "1e+21", which is also how Python prints a float that large. */
function pyNumber(x) {
  if (!Number.isFinite(x)) return Number.isNaN(x) ? "NaN" : x > 0 ? "Infinity" : "-Infinity";
  if (Number.isInteger(x)) return String(x);
  // Shortest round-trip digits (the same digits Python picks), laid out the way float.__repr__ does:
  // plain notation from 1e-4 up to 1e16, otherwise d.ddde-XX with at least two exponent digits.
  const [mantissa, e] = x.toExponential().split("e");
  const sign = mantissa.startsWith("-") ? "-" : "";
  const digits = mantissa.replace("-", "").replace(".", "");
  const exp = Number(e);
  const point = exp + 1; // digits before the decimal point
  if (point > -4 && point <= 16) {
    if (point <= 0) return `${sign}0.${"0".repeat(-point)}${digits}`;
    if (point >= digits.length) return `${sign}${digits}${"0".repeat(point - digits.length)}.0`;
    return `${sign}${digits.slice(0, point)}.${digits.slice(point)}`;
  }
  const rest = digits.length > 1 ? "." + digits.slice(1) : "";
  return `${sign}${digits[0]}${rest}e${exp < 0 ? "-" : "+"}${String(Math.abs(exp)).padStart(2, "0")}`;
}

/** json.dumps of a string with ensure_ascii: everything outside space..tilde becomes \uXXXX, per
 * UTF-16 code unit, so characters above U+FFFF come out as a surrogate pair, as in Python. */
function pyJsonString(s) {
  let out = '"';
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (c === 0x22) out += '\\"';
    else if (c === 0x5c) out += "\\\\";
    else if (c >= 0x20 && c <= 0x7e) out += s[i];
    else if (c === 0x08) out += "\\b";
    else if (c === 0x0c) out += "\\f";
    else if (c === 0x0a) out += "\\n";
    else if (c === 0x0d) out += "\\r";
    else if (c === 0x09) out += "\\t";
    else out += "\\u" + c.toString(16).padStart(4, "0");
  }
  return out + '"';
}

/** json.dumps(v) with Python's defaults. */
export function pyDumps(v) {
  if (v === null || v === undefined) return "null";
  if (v === true) return "true";
  if (v === false) return "false";
  if (typeof v === "number") return pyNumber(v);
  if (typeof v === "string") return pyJsonString(v);
  if (Array.isArray(v)) return "[" + v.map(pyDumps).join(", ") + "]";
  return "{" + Object.entries(v).map(([k, x]) => pyJsonString(k) + ": " + pyDumps(x)).join(", ") + "}";
}

// ---------------------------------------------------------------- the referee

/** Decode \uXXXX runs (surrogate pairs included), as JavaScript does inside a string literal. Python
 * decodes each run as UTF-16 and raises on a lone surrogate, so this throws there too. */
export function jsUnescape(s) {
  return s.replace(JS_ESCAPE, (run) => {
    const units = [];
    for (let i = 0; i < run.length; i += 6) units.push(parseInt(run.slice(i + 2, i + 6), 16));
    for (let i = 0; i < units.length; i++) {
      const u = units[i];
      if (u >= 0xdc00 && u <= 0xdfff) throw new Error("referee: a lone low surrogate in a \\u escape");
      if (u >= 0xd800 && u <= 0xdbff) {
        const next = units[i + 1];
        if (next === undefined || next < 0xdc00 || next > 0xdfff) {
          throw new Error("referee: a lone high surrogate in a \\u escape");
        }
        i++;
      }
    }
    // In chunks: spreading a very long run into one call would overflow the call stack.
    let text = "";
    for (let i = 0; i < units.length; i += 4096) text += String.fromCharCode(...units.slice(i, i + 4096));
    return text;
  });
}

/** Replace node names inside expression references with stable ids. loose: also decode JavaScript
 * escapes inside expressions, which evaluate to the same text at run time. */
const PAIRS = { "(": ")", "[": "]", "{": "}" };
const IS_WS = new RegExp(`^${WS}$`);

/** Split an n8n expression ("=...") into literal text and the code inside each {{ }}, the way n8n reads it:
 * a {{ ends at the first }} outside quotes and brackets. Returns [[isCode, text], ...], or null when a {{ is
 * never closed. Same as expr_segments() in referee.py. */
export function exprSegments(s) {
  const out = [];
  let i = 1, lit = 1;
  const n = s.length;
  while (i < n) {
    if (!s.startsWith("{{", i)) { i += 1; continue; }
    let j = i + 2, quote = null;
    const stack = [];
    while (j < n) {
      const c = s[j];
      if (quote) {
        if (c === "\\") { j += 2; continue; }
        if (c === quote) quote = null;
      } else if (c === "'" || c === '"' || c === "`") {
        quote = c;
      } else if (stack.length === 0 && s.startsWith("}}", j)) {
        break;
      } else if (c in PAIRS) {
        stack.push(c);
      } else if ((c === ")" || c === "]" || c === "}") && stack.length) {
        stack.pop();
      }
      j += 1;
    }
    if (j >= n) return null;
    out.push([false, s.slice(lit, i)], [true, s.slice(i + 2, j)]);
    i = lit = j + 2;
  }
  out.push([false, s.slice(lit)]);
  return out;
}

/** Drop whitespace in expression code, except inside string literals. Same as strip_code_space(). */
export function stripCodeSpace(code) {
  let out = "", quote = null;
  for (let i = 0; i < code.length; i += 1) {
    const c = code[i];
    if (quote) {
      out += c;
      if (c === "\\" && i + 1 < code.length) { out += code[i + 1]; i += 1; }
      else if (c === quote) quote = null;
    } else if (c === "'" || c === '"' || c === "`") {
      quote = c;
      out += c;
    } else if (!IS_WS.test(c)) {
      out += c;
    }
  }
  return out;
}

export function canonStrings(obj, names, loose = false) {
  if (isDict(obj)) return Object.fromEntries(Object.entries(obj).map(([k, v]) => [k, canonStrings(v, names, loose)]));
  if (Array.isArray(obj)) return obj.map((v) => canonStrings(v, names, loose));
  if (typeof obj === "string") {
    let s = obj.replace(NODE_REF, (whole, quote, name) => {
      const id = names.has(key(name)) ? names.get(key(name)) : "?" + name;
      const replacement = "#" + str(id);
      // Python's str.replace swaps every occurrence of the name inside the match, not just the first.
      return whole.replaceAll(name, () => replacement);
    });
    if (s.startsWith("=")) {
      const segs = exprSegments(s);
      if (segs !== null) {
        s = "=" + segs.map(([code, t]) => (code ? "{{" + stripCodeSpace(loose ? jsUnescape(t) : t) + "}}" : t)).join("");
      }
    }
    return s;
  }
  return obj;
}

/** loose: ignore sticky notes (comments on the canvas) and escape-only rewrites.
 * Returns [nodes, connections, rest], each a dict keyed the way Python prints its keys. */
export function canon(wf, loose = false) {
  const nodeList = iter(get(wf, "nodes", []));
  const idOf = new Map(); // name -> id
  for (const n of nodeList) {
    const name = item(n, "name");
    idOf.set(key(name), get(n, "id", name));
  }
  // Null-prototype dicts, so an id or name such as "__proto__" stays an ordinary key.
  const nodes = Object.create(null);
  for (const n of nodeList) {
    if (loose && get(n, "type") === "n8n-nodes-base.stickyNote") continue;
    const id = idOf.get(key(item(n, "name")));
    const body = Object.fromEntries(items(n).filter(([k]) => !IGNORED_NODE_KEYS.has(k)));
    nodes[pyStr(id)] = canonStrings(body, idOf, loose);
  }
  const target = (c) => {
    const node = get(c, "node");
    const k = key(node);
    return idOf.has(k) ? idOf.get(k) : "?" + pyStr(node);
  };
  const conns = Object.create(null);
  for (const [src, byType] of items(or(get(wf, "connections"), {}))) {
    const id = idOf.has(key(src)) ? idOf.get(key(src)) : "?" + src;
    conns[pyStr(id)] = Object.fromEntries(items(or(byType, {})).map(([t, outs]) => [t,
      iter(or(outs, [])).map((branch) => iter(or(branch, [])).map((c) => {
        if (!isDict(c)) throw new TypeError(`'${pyType(c)}' object is not a mapping`);
        return { ...c, node: target(c) };
      }))]));
  }
  const rest = Object.fromEntries(items(wf).filter(([k]) => !SKIPPED_WORKFLOW_KEYS.has(k)));
  return [nodes, conns, rest];
}

/** json.dumps(v), cut to 60 characters plus "…" (the dump is pure ASCII, so slicing is safe). */
function short(v) {
  const s = pyDumps(v);
  return s.length > 60 ? s.slice(0, 60) + "…" : s;
}

/** Paths that differ between a and b. Like the Python version, the limit is only checked when the
 * function is entered, so "added" and "removed" lines inside one dict can go past it. */
export function diff(a, b, path = "", out = [], limit = 20) {
  if (out.length >= limit) return out;
  if (isDict(a) && isDict(b)) {
    const keys = [...new Set([...Object.keys(a), ...Object.keys(b)])].sort(cmpCodePoints);
    for (const k of keys) {
      if (!Object.hasOwn(a, k)) out.push(`${path}.${k}: added`);
      else if (!Object.hasOwn(b, k)) out.push(`${path}.${k}: removed`);
      else diff(a[k], b[k], `${path}.${k}`, out, limit);
    }
  } else if (Array.isArray(a) && Array.isArray(b) && a.length === b.length) {
    a.forEach((x, i) => diff(x, b[i], `${path}[${i}]`, out, limit));
  } else if (!pyEq(a, b)) {
    out.push(`${path}: ${short(a)} -> ${short(b)}`);
  }
  return out;
}

/** A node whose id changed but whose name (or renamed name) and type match is the same node.
 * Returns [a copy of fixed with original ids restored, how many ids were restored]. */
export function matchIds(original, fixed) {
  fixed = structuredClone(fixed); // a deep copy that keeps Infinity (1e400), which a JSON round trip makes null
  const origNodes = iter(item(original, "nodes"));
  const origIds = new Set(origNodes.map((n) => key(get(n, "id"))));
  const fixedNodes = iter(get(fixed, "nodes", []));
  const fixedIds = new Set(fixedNodes.map((m) => key(get(m, "id"))));
  let restored = 0;
  for (const n of origNodes) {
    if (fixedIds.has(key(get(n, "id")))) continue;
    for (const m of fixedNodes) {
      if (origIds.has(key(get(m, "id"))) || !pyEq(get(m, "type"), get(n, "type"))) continue;
      const name = item(n, "name");
      const candidates = [name, str(name) + " v2"];
      if (candidates.some((c) => pyEq(get(m, "name"), c))) {
        m.id = get(n, "id") ?? null;
        restored += 1;
        break;
      }
    }
  }
  return [fixed, restored];
}

/** Judge a repair. Returns {outcome, lintErrorsLeft, changes}; outcome is one of correct,
 * cosmetic_only, changed_behaviour or still_broken. Throws where referee.py would raise. */
export function judge(original, fixed) {
  const left = lint(fixed).filter((f) => f.severity === "error").length;
  const [matched, idsChanged] = matchIds(original, fixed);
  const names = new Map(iter(item(original, "nodes")).map((n) => [key(get(n, "id")), item(n, "name")]));
  let [n1, c1, r1] = canon(original);
  let [n2, c2, r2] = canon(matched);
  // Node changes are found by id; put the node's name back into the path for people to read.
  const changes = diff(n1, n2, "nodes").map((c) => {
    const i = c.includes(".") ? c.split(".")[1] : "";
    if (!i) return c;
    const name = names.has(key(i)) ? names.get(key(i)) : i;
    return c.replace("." + i, () => "." + str(name)); // a function, so "$&" in a name stays literal
  }).concat(diff(c1, c2, "connections"), diff(r1, r2, "workflow"));
  if (left) return { outcome: "still_broken", lintErrorsLeft: left, changes };
  if (!changes.length) {
    return { outcome: idsChanged ? "cosmetic_only" : "correct", lintErrorsLeft: 0,
      changes: Array(idsChanged).fill("node id changed") };
  }
  [n1, c1, r1] = canon(original, true);
  [n2, c2, r2] = canon(matched, true);
  const real = diff(n1, n2, "nodes").length + diff(c1, c2, "connections").length + diff(r1, r2, "workflow").length;
  return { outcome: real ? "changed_behaviour" : "cosmetic_only", lintErrorsLeft: 0, changes };
}
