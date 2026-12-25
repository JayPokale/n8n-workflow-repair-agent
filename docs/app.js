// The replay site: overview, scoreboard, side-by-side replay, repair checker and method notes.
//
// Plain ES module, no build step, no network requests beyond this folder. Data comes from
// data/index.json (written by export_site.py) and, one case at a time, data/cases/<slug>.json.
// Every string from the data goes into the page as a text node (h() below), never as HTML.
import { lint } from "./lib/lint.mjs";
import { judge } from "./referee.js";

// ------------------------------------------------------------------ constants

const VERSION_ORDER = ["v1", "v2", "v3", "v4", "v5", "v6", "v7", "v4t", "v5t", "v6t"];
const SET_ORDER = ["tuned", "heldout", "heldout2", "heldout3", "heldout4"];
const KIND_ORDER = ["rename", "expr", "typo", "conn", "paren", "bracket", "src", "quote", "space", "combo"];
// Versions compared side by side when the link doesn't say: v1 and the two newest versions in the data
// (v1, v4, v5 without v6; v1, v5, v6 with it). Set by loadIndex().
let DEFAULT_COMPARE = ["v1", "v4", "v5"];
// Which version was built from which one's failures on a held-out set (from agent.py and cases.py).
const BUILT_FROM = [
  { set: "heldout", from: "v4", to: "v5" },
  { set: "heldout2", from: "v5", to: "v6" },
  { set: "heldout3", from: "v6", to: "v7" },
];
// Held-out sets made after a version was frozen, with the kinds of break that were new in them.
const FRESH_SETS = [
  { set: "heldout4", after: "v7", kinds: ["bracket", "combo"] },
  { set: "heldout3", after: "v6", kinds: ["quote", "space", "combo"] },
  { set: "heldout2", after: "v5", kinds: ["paren", "src", "combo"] },
];
const OUTCOME_ORDER = ["correct", "cosmetic_only", "changed_behaviour", "still_broken"];
const OUTCOMES = {
  correct: { label: "Correct", short: "correct", desc: "Valid, and it does the same as the original." },
  cosmetic_only: { label: "Cosmetic only", short: "cosmetic", desc: "Some text was rewritten, but it runs the same." },
  changed_behaviour: { label: "Behaviour changed", short: "changed", desc: "The linter is happy, but the workflow now does something else." },
  still_broken: { label: "Still broken", short: "broken", desc: "Lint errors are left." },
};
const KINDS = {
  rename: { label: "Renamed node", desc: "A node was renamed outside the editor (\"v2\", \"(copy)\", \" - copy\" and so on); expressions and connections still use the old name." },
  expr: { label: "Missing }}", desc: "An expression lost its closing }}." },
  typo: { label: "Misspelt reference", desc: "One reference to another node is misspelt: the wrong capitalisation, a dropped letter or two swapped letters." },
  conn: { label: "Misspelt connection", desc: "A connection points at a wrong version of a node name: other capitalisation, a misspelling, or an invisible trailing space." },
  paren: { label: "Missing )", desc: "An expression lost a closing parenthesis." },
  bracket: { label: "Missing ]", desc: "An expression lost a closing square bracket." },
  src: { label: "Misfiled connections", desc: "One node's connections are filed under a misspelt version of its name." },
  quote: { label: "Missing quote", desc: "An expression lost a closing quote." },
  space: { label: "Trailing space", desc: "One node's connections are filed under its name plus an invisible trailing space." },
  combo: { label: "Two breaks", desc: "Two breaks at once: a renamed node and a missing }}, a misspelt connection and a missing ), or a misspelt reference and a missing }}." },
};
// What each tool does, from the tool descriptions in agent.py. Shown when hovering a tool name.
const TOOL_HELP = {
  apply_workflow: "v1's only step: the model's whole reply, read as the fixed workflow.",
  lint: "Show the current lint errors.",
  list_nodes: "Name and type of every node.",
  get_node: "Read one node.",
  get_field: "Read the full value of one field.",
  set_field: "Replace the whole value of one field.",
  edit_field: "Replace a piece of text inside one field. The piece must occur exactly once.",
  replace_text: "Replace an exact piece of text inside one node's parameters. It must occur exactly once.",
  rename_node: "Rename a node, and optionally every expression and connection that uses the old name.",
  list_connections: "Every connection touching one node, with missing names marked.",
  fix_connection: "Point one node's connections at another existing node.",
  rename_source: "Move the connections filed under a missing node name to an existing node.",
  submit: "Finish. Refused while lint errors remain; from v5 on, also refused for deleted nodes, changed node types and new self-loops; from v7 on, also for changed text outside {{ }}.",
  invalid: "The model's reply wasn't valid JSON, so no tool ran.",
};
// Tools per version (V2_TOOLS..V5_TOOLS in agent.py), for the Method page.
const VERSION_TOOLS = {
  v1: { tools: [], how: "One model call: the whole workflow and the lint errors go in, the whole workflow comes back." },
  v2: { tools: ["lint", "list_nodes", "get_node", "replace_text", "rename_node", "submit"],
    how: "get_node returns the node as JSON. submit is refused while lint errors remain." },
  v3: { tools: ["lint", "list_nodes", "get_node", "get_field", "set_field", "rename_node", "submit"],
    how: "get_node lists a node's text fields by path, with long values cut at 400 characters. An identical failed call is refused the second time." },
  v4: { tools: ["lint", "list_nodes", "get_node", "get_field", "edit_field", "set_field", "rename_node", "submit"],
    how: "set_field only works on fields under 400 characters. Tool results older than the last two are shortened." },
  v5: { tools: ["lint", "list_nodes", "get_node", "get_field", "edit_field", "set_field", "rename_node",
    "list_connections", "fix_connection", "rename_source", "submit"],
  how: "Lint errors name the closest existing node. submit also refuses a repair that deleted a node, changed a node's type or made a node connect to itself." },
};
VERSION_TOOLS.v6 = { tools: VERSION_TOOLS.v5.tools,
  how: "The same tools as v5. Each lint error ends with a suggested fix: rename the node back, point the connection at "
    + "the right node, or the path of the field to edit. A run whose submit was never accepted returns the workflow unchanged." };
VERSION_TOOLS.v7 = { tools: VERSION_TOOLS.v5.tools,
  how: "The same tools and hints as v6, but a hint for a broken expression quotes the field's exact current value. submit "
    + "also refuses a repair that changed the text outside {{ }} of an expression, or left whitespace or a stray closing "
    + "bracket after the last }}." };
VERSION_TOOLS.v4t = { tools: VERSION_TOOLS.v4.tools, how: "The same tools as v4, with the model's thinking turned on." };
VERSION_TOOLS.v5t = { tools: VERSION_TOOLS.v5.tools, how: "The same tools as v5, with the model's thinking turned on." };
VERSION_TOOLS.v6t = { tools: VERSION_TOOLS.v6.tools, how: "The same tools and hints as v6, with the model's thinking turned on." };

const STEP_MS = 1100; // one step per 1.1 s at 1x
const RESULT_CAP = 1500; // agent.py keeps the first 1,500 characters of each tool result
const SAFE_PATH = /^(?!\/)(?!.*\.\.)[\w.\-/]+$/; // relative paths inside this folder only

// ------------------------------------------------------------------ DOM helpers

const $ = (sel) => document.querySelector(sel);

/** Create an element. props: class, text, on<event> handlers, other attributes. Children are
 * nodes or strings; strings always become text nodes. */
function h(tag, props, ...children) {
  const el = document.createElement(tag);
  setProps(el, props);
  return add(el, children);
}
const SVG_NS = "http://www.w3.org/2000/svg";
function s(tag, props, ...children) {
  const el = document.createElementNS(SVG_NS, tag);
  setProps(el, props);
  return add(el, children);
}
function setProps(el, props) {
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.setAttribute("class", v);
    else if (k === "text") el.textContent = String(v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : String(v));
  }
}
function add(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
/** el.replaceChildren(...children), but skipping null, undefined and false as h() does. (The native
 * call would print them as the text "null".) */
function fill(el, ...children) {
  el.replaceChildren();
  return add(el, children);
}
function errorBox(...children) {
  return h("div", { class: "error-box", role: "alert" }, ...children);
}

// ------------------------------------------------------------------ formatting

const NF = new Intl.NumberFormat("en-US");
const num = (n) => (Number.isFinite(Number(n)) && n !== null && n !== "" ? NF.format(Number(n)) : "–");
const plural = (n, one, many = one + "s") => `${num(n)} ${Number(n) === 1 ? one : many}`;
function compact(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
  if (n >= 1e4) return Math.round(n / 1e3) + "K";
  if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + "K";
  return String(Math.round(n));
}
function dur(ms) {
  ms = Number(ms);
  if (!Number.isFinite(ms)) return "–";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const sec = ms / 1000;
  return sec < 100 ? `${sec.toFixed(1)} s` : `${Math.round(sec)} s`;
}
const secs = (x) => dur(Number(x) * 1000);
function median(xs) {
  const a = xs.map(Number).filter(Number.isFinite).sort((x, y) => x - y);
  if (!a.length) return NaN;
  const m = a.length >> 1;
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
}
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
/** Position of x in a known order; anything unknown goes after everything known. */
const rank = (order, x) => (order.includes(x) ? order.indexOf(x) : order.length);
function orderBy(list, order) {
  return [...list].sort((a, b) => rank(order, a) - rank(order, b) || String(a).localeCompare(String(b)));
}
/** 6 for "v6"; NaN for "v6t" and anything else that isn't a plain version. */
const baseNumber = (v) => (/^v\d+$/.test(v) ? Number(v.slice(1)) : NaN);

// ------------------------------------------------------------------ data

const DATA = { index: null, cases: [], byId: new Map(), versions: [], sets: [], error: null };
const caseCache = new Map();

async function fetchJson(path) {
  const res = await fetch(path, { cache: "no-cache" });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return res.json();
}

async function loadIndex() {
  const index = await fetchJson("data/index.json");
  const cases = (Array.isArray(index.cases) ? index.cases : []).filter((c) => c && typeof c.id === "string");
  DATA.index = index;
  DATA.cases = cases;
  DATA.byId = new Map(cases.map((c) => [c.id, c]));
  const versions = new Set();
  for (const c of cases) for (const v of Object.keys(c.summary || {})) versions.add(v);
  DATA.versions = orderBy(versions, VERSION_ORDER);
  const sets = new Set([...Object.keys(index.sets || {}), ...cases.map((c) => c.set)].filter(Boolean));
  DATA.sets = orderBy(sets, SET_ORDER);
  const base = DATA.versions.filter((v) => baseNumber(v) > 1).sort((a, b) => baseNumber(a) - baseNumber(b));
  DEFAULT_COMPARE = orderBy(new Set([...DATA.versions.filter((v) => v === "v1"), ...base.slice(-2)]), VERSION_ORDER);
}

/** One case file, fetched the first time it's needed and kept. */
function loadCase(entry) {
  if (!caseCache.has(entry.id)) {
    const p = typeof entry.file === "string" && SAFE_PATH.test(entry.file)
      ? fetchJson("data/" + entry.file)
      : Promise.reject(new Error("This case has no usable file path."));
    caseCache.set(entry.id, p);
    p.catch(() => caseCache.delete(entry.id)); // let a later visit try again
  }
  return caseCache.get(entry.id);
}

const vTitle = (v) => DATA.index?.versions?.[v]?.title || v;
const vWhat = (v) => DATA.index?.versions?.[v]?.what || "";
const setTitle = (x) => DATA.index?.sets?.[x]?.title || x;
const setWhat = (x) => DATA.index?.sets?.[x]?.what || "";
const casesIn = (set) => DATA.cases.filter((c) => c.set === set);
const outcomeInfo = (o) => OUTCOMES[o] || { label: o ? String(o).replace(/_/g, " ") : "Unknown", short: String(o || "?"), desc: "" };
const outcomeClass = (o) => (OUTCOMES[o] ? o : "unknown");
const kindInfo = (k) => KINDS[k] || { label: String(k || "?"), desc: "" };
const outcomesOf = (c, v) => (Array.isArray(c.summary?.[v]?.outcomes) ? c.summary[v].outcomes : []);

/** Version label without its id, for narrow headers: "v4 · edit inside fields" -> "edit inside fields". */
function vSub(v) {
  const t = vTitle(v);
  for (const prefix of [v, v.replace(/t$/, "")]) {
    if (t.startsWith(prefix) && t !== prefix) return t.slice(prefix.length).replace(/^\s*[·:\-–]\s*/, "").trim();
  }
  return t === v ? "" : t;
}

function tally(outcomes) {
  const t = { total: 0 };
  for (const o of outcomes) {
    const k = outcomeClass(o);
    t[k] = (t[k] || 0) + 1;
    t.total += 1;
  }
  return t;
}
function tallyText(t) {
  const parts = [...OUTCOME_ORDER, "unknown"].filter((o) => t[o]).map((o) => `${num(t[o])} ${outcomeInfo(o).label.toLowerCase()}`);
  return `${parts.join(", ")} (of ${plural(t.total, "run")})`;
}

// ------------------------------------------------------------------ tooltip (hover on chart marks)

const tipLines = new WeakMap();
let tipEl = null;
function tip(el, lines) {
  tipLines.set(el, lines);
  el.addEventListener("pointerenter", showTip);
  el.addEventListener("pointermove", moveTip);
  el.addEventListener("pointerleave", hideTip);
}
function showTip(e) {
  const lines = tipLines.get(e.currentTarget);
  if (!lines) return;
  if (!tipEl) {
    tipEl = h("div", { class: "tooltip", role: "tooltip" });
    document.body.append(tipEl);
  }
  tipEl.replaceChildren(...lines.map((line, i) => (i === 0 ? h("b", { text: line }) : h("div", { text: line }))));
  tipEl.hidden = false;
  moveTip(e);
}
function moveTip(e) {
  if (!tipEl || tipEl.hidden) return;
  const r = tipEl.getBoundingClientRect();
  let x = e.clientX + 14, y = e.clientY + 14;
  if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
  if (y + r.height > innerHeight - 8) y = e.clientY - r.height - 14;
  tipEl.style.left = `${Math.max(4, x)}px`;
  tipEl.style.top = `${Math.max(4, y)}px`;
}
function hideTip() {
  if (tipEl) tipEl.hidden = true;
}

// ------------------------------------------------------------------ outcome marks

const dot = (o, extra = "") => h("span", { class: `dot ${outcomeClass(o)} ${extra}`.trim(), "aria-hidden": "true" });

function legend() {
  return h("ul", { class: "legend", "aria-label": "Legend" },
    OUTCOME_ORDER.map((o) => h("li", {}, dot(o), OUTCOMES[o].label)));
}

/** A thin bar split by outcome, with the numbers in its accessible name and tooltip. */
function segBar(t) {
  const bar = h("div", { class: "segbar", role: "img", "aria-label": tallyText(t) });
  for (const o of [...OUTCOME_ORDER, "unknown"]) {
    if (!t[o]) continue;
    const seg = h("span", { class: `seg ${o}` });
    seg.style.flexGrow = String(t[o]);
    tip(seg, [`${num(t[o])} of ${num(t.total)}`, outcomeInfo(o).label]);
    bar.append(seg);
  }
  return bar;
}

// ------------------------------------------------------------------ routing
// The hash holds the whole view state, e.g. #set=heldout2&show=notcorrect or
// #case=lead-qualifier:typo&v=v1,v4,v5&run=1&step=3. Playback updates step= with replaceState;
// changing case, versions, run or set adds a history entry, so Back works as expected.

const VIEWS = ["overview", "board", "case", "check", "method"];
let currentHash = null;
let currentView = null;
let booted = false;
let lastSet = null;

// Also escapes ! ' ( ) *, which encodeURIComponent leaves alone: held-out case ids end in *, and a
// chat app or Markdown autolink can drop a trailing * from a pasted link.
const enc = (x) => encodeURIComponent(String(x))
  .replace(/[!'()*]/g, (c) => "%" + c.charCodeAt(0).toString(16).toUpperCase())
  .replace(/%3A/gi, ":").replace(/%2C/gi, ",");
function dec(x) {
  try { return decodeURIComponent(x); } catch { return x; }
}

function parseHash(hash) {
  const params = {};
  for (const part of hash.replace(/^#/, "").split("&")) {
    if (!part) continue;
    const i = part.indexOf("=");
    params[dec(i < 0 ? part : part.slice(0, i))] = i < 0 ? "" : dec(part.slice(i + 1));
  }
  const view = "case" in params ? "case" : "set" in params || "board" in params ? "board"
    : "check" in params ? "check" : "method" in params ? "method" : "overview";
  return { view, params };
}
function boardHash(set, show = "all", kind = "") {
  return `#set=${enc(set)}${show && show !== "all" ? `&show=${enc(show)}` : ""}${kind ? `&kind=${enc(kind)}` : ""}`;
}
/** at: "v4:2" picks v4's second recorded run; links built from index.json use it, because the index
 * lists outcomes in run order but not the run numbers themselves. */
function caseHash(id, versions, run, step, at) {
  let x = `#case=${enc(id)}`;
  if (versions && versions.length) x += `&v=${versions.map(enc).join(",")}`;
  if (run) x += `&run=${run}`;
  if (at) x += `&at=${enc(at)}`;
  if (step) x += `&step=${step}`;
  return x;
}
/** Change the hash without re-rendering. push: add a history entry. */
function setHash(hash, push = false) {
  if (hash === location.hash) return;
  history[push ? "pushState" : "replaceState"](null, "", hash || location.pathname + location.search);
  currentHash = location.hash;
}

async function route() {
  const hash = location.hash;
  if (hash === currentHash || hash === "#main") return;
  currentHash = hash;
  const { view, params } = parseHash(hash);
  stopPlayback();
  hideTip();
  const viewChanged = view !== currentView;
  showView(view);
  if (viewChanged && booted) window.scrollTo(0, 0);
  if (view === "check") renderCheck(params); // needs only the examples, not the recorded runs
  else if (DATA.error) return showLoadError(view);
  else if (!DATA.index) return; // boot() routes again once the data is in
  else if (view === "overview") renderOverview();
  else if (view === "board") renderBoard(params);
  else if (view === "method") renderMethod();
  else await renderCase(params);
  if (viewChanged && booted && view !== "case") $(`#view-${view} h1`)?.focus({ preventScroll: true });
}

function showView(view) {
  for (const v of VIEWS) document.getElementById(`view-${v}`).hidden = v !== view;
  for (const a of document.querySelectorAll(".site-nav a")) {
    if (a.dataset.nav === view) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  currentView = view;
}

function showLoadError(view) {
  const target = { overview: "#overview-results", board: "#board", case: "#case", method: "#method-versions" }[view];
  const msg = errorBox(
    h("p", {}, h("strong", { text: "The results couldn't be loaded. " }), String(DATA.error?.message || DATA.error)),
    h("p", {}, "If you opened this page straight from disk, serve the folder instead: ",
      h("code", { text: "python3 -m http.server -d docs" }), "."));
  if (target) $(target).replaceChildren(msg);
}

// ------------------------------------------------------------------ overview

function renderOverview() {
  document.title = "n8n repair agent: every run, replayed";
  const maxRuns = Math.max(0, ...DATA.cases.flatMap((c) => Object.values(c.summary || {}).map((x) => (x.outcomes || []).length)));
  const minRuns = Math.min(...DATA.cases.flatMap((c) => Object.values(c.summary || {}).map((x) => (x.outcomes || []).length)));
  const runsNote = maxRuns ? (minRuns === maxRuns ? `${plural(maxRuns, "run")} per case and version` : `up to ${plural(maxRuns, "run")} per case and version`) : "";
  const sets = DATA.sets.filter((x) => casesIn(x).length);

  $("#overview-results").replaceChildren(
    h("div", { class: "section-title" },
      h("h2", { text: "Correct runs, by version and test set" }),
      h("p", { class: "muted small", text: [DATA.index.model, runsNote].filter(Boolean).join(" · ") })),
    legend(),
    sets.length
      ? h("div", { class: "sets-grid" }, sets.map(setCard))
      : h("p", { class: "empty", text: "No runs have been exported yet." }));

  const picks = startHere();
  $("#overview-picks").replaceChildren(...(picks.length ? [
    h("h2", { text: "Start here" }),
    h("div", { class: "picks" }, picks.map((p) => h("div", { class: "panel pick" },
      h("h3", { text: p.title }), h("p", { text: p.text }),
      h("a", { class: "go", href: p.hash, text: "Replay it" })))),
  ] : []));

  $("#overview-cost").replaceChildren(costTable());
}

function setCard(set) {
  const cs = casesIn(set);
  const id = `set-card-${set.replace(/[^\w-]/g, "")}`;
  const versions = DATA.versions.filter((v) => cs.some((c) => outcomesOf(c, v).length));
  return h("section", { class: "panel set-card", "aria-labelledby": id },
    h("h3", { id }, h("a", { href: boardHash(set), text: setTitle(set) })),
    h("p", { class: "set-sub", text: setWhat(set) || plural(cs.length, "case") }),
    versions.map((v) => {
      const t = tally(cs.flatMap((c) => outcomesOf(c, v)));
      const rest = ["cosmetic_only", "changed_behaviour", "still_broken", "unknown"].filter((o) => t[o])
        .map((o) => `${num(t[o])} ${outcomeInfo(o).short}`);
      return h("div", { class: "vrow" },
        h("span", { class: "vname", title: vTitle(v), text: v }),
        segBar(t),
        h("span", { class: "count" }, h("b", { text: num(t.correct || 0) }), `/${num(t.total)}`),
        h("span", { class: "extra", text: `${vSub(v) || vTitle(v)}${rest.length ? ` · ${rest.join(", ")}` : " · all correct"}` }));
    }));
}

/** A few deep links worth opening first, found in the data (nothing here is hard-coded). */
function startHere() {
  const picks = [];
  // Public workflows first (their replays show everything), then the earlier sets.
  const preferred = [...DATA.cases].sort((a, b) => Number(!!a.private) - Number(!!b.private)
    || rank(SET_ORDER, a.set) - rank(SET_ORDER, b.set));
  const has = (c, v) => outcomesOf(c, v).length > 0;
  const at = (c, v, o) => (outcomesOf(c, v).includes(o) ? `${v}:${outcomesOf(c, v).indexOf(o) + 1}` : null);
  const compare = (c, wanted) => {
    const vs = orderBy(new Set(wanted.filter((v) => has(c, v))), VERSION_ORDER);
    return vs.length ? vs : null;
  };

  const silent = preferred.find((c) => outcomesOf(c, "v1").includes("changed_behaviour"));
  if (silent) {
    picks.push({ title: "Lint-clean, but not the same workflow",
      text: `v1 pasted the whole workflow back. The linter passed it, but the diff found a change. ${silent.workflow}: ${silent.what}.`,
      hash: caseHash(silent.id, compare(silent, ["v1", ...DEFAULT_COMPARE]), null, 0, at(silent, "v1", "changed_behaviour")) });
  }

  // The slip v7 was built to stop: on a set made after v7 was frozen, v6 passed the linter but changed the
  // workflow, and v7 got the same case right every time.
  const slip = preferred.find((c) => c.set === "heldout4" && outcomesOf(c, "v6").includes("changed_behaviour")
    && has(c, "v7") && outcomesOf(c, "v7").every((o) => o === "correct"));
  if (slip) {
    picks.push({ title: "v6 changed it silently; v7 didn't",
      text: `${setTitle(slip.set)} was made after v7 was frozen. ${slip.workflow}: ${slip.what}. v6's repair passed the linter but left a space after the closing }}, so n8n reads the value as text with a space on the end.`,
      hash: caseHash(slip.id, compare(slip, ["v1", "v6", "v7"]), null, 0, at(slip, "v6", "changed_behaviour")) });
  }

  let gap = null;
  for (const c of DATA.cases) {
    const vs = Object.entries(c.summary || {}).filter(([v, x]) => Number(x.tokens_med) > 0
      && outcomesOf(c, v).length && outcomesOf(c, v).every((o) => o === "correct"));
    if (vs.length < 2) continue;
    const hi = vs.reduce((a, b) => (b[1].tokens_med > a[1].tokens_med ? b : a));
    const lo = vs.reduce((a, b) => (b[1].tokens_med < a[1].tokens_med ? b : a));
    const ratio = hi[1].tokens_med / lo[1].tokens_med;
    if (!gap || ratio > gap.ratio) gap = { c, hi, lo, ratio };
  }
  if (gap && gap.ratio >= 3) {
    picks.push({ title: "The same repair, very different token bills",
      text: `${gap.c.workflow}: both versions got it right every time, but ${gap.hi[0]} used ${num(Math.round(gap.hi[1].tokens_med))} tokens and ${gap.lo[0]} used ${num(Math.round(gap.lo[1].tokens_med))} (median run). The chart under each column shows where they went.`,
      hash: caseHash(gap.c.id, orderBy([gap.hi[0], gap.lo[0]], VERSION_ORDER)) });
  }

  // The newest "built from" story in the data: a held-out case the older version gave up on and the
  // version built from its failures on that set got right every time.
  for (const { set, from, to } of [...BUILT_FROM].reverse()) {
    const fixed = preferred.find((c) => c.set === set && outcomesOf(c, from).includes("still_broken")
      && has(c, to) && outcomesOf(c, to).every((o) => o === "correct"));
    if (!fixed) continue;
    picks.push({ title: `${from} gave up; ${to} fixed it`,
      text: `A case from ${setTitle(set)}: ${fixed.workflow}, ${fixed.what}. ${to} was built from ${from}'s failures on this set.`,
      hash: caseHash(fixed.id, compare(fixed, [from, to]), null, 0, at(fixed, from, "still_broken")) });
    break;
  }

  // A new kind of break from the newest held-out set in the data, where the runs don't all agree.
  for (const { set, after, kinds } of FRESH_SETS) {
    const fresh = preferred.find((c) => c.set === set && kinds.includes(c.kind)
      && new Set(Object.keys(c.summary || {}).flatMap((v) => outcomesOf(c, v))).size > 1);
    if (!fresh) continue;
    const unseen = !BUILT_FROM.some((b) => b.set === set); // no version was ever built while looking at this set
    picks.push({ title: unseen ? "A break no version was designed for" : "A new kind of break",
      text: `${setTitle(set)} was made after ${after} was frozen. ${fresh.workflow}: ${fresh.what}.`,
      hash: caseHash(fresh.id, compare(fresh, DEFAULT_COMPARE) || compare(fresh, DATA.versions.slice(0, 3))) });
    break;
  }
  return picks;
}

function costTable() {
  const rows = DATA.versions.map((v) => {
    const ss = DATA.cases.map((c) => c.summary?.[v]).filter(Boolean);
    return { v, n: ss.length, tokens: median(ss.map((x) => x.tokens_med)), time: median(ss.map((x) => x.seconds_med)) };
  }).filter((r) => r.n);
  if (!rows.length) return h("div");
  return h("div", { class: "panel" },
    h("h2", { text: "What a typical run costs" }),
    h("div", { class: "table-scroll" },
      h("table", { class: "cost-table" },
        h("caption", { text: "For each case, the median of its runs; then the median across all cases with that version." }),
        h("thead", {}, h("tr", {},
          h("th", { scope: "col", text: "Version" }), h("th", { scope: "col", class: "num cases", text: "Cases" }),
          h("th", { scope: "col", class: "num", text: "Tokens (in + out)" }), h("th", { scope: "col", class: "num", text: "Time" }))),
        h("tbody", {}, rows.map((r) => h("tr", {},
          h("th", { scope: "row", text: vTitle(r.v) }),
          h("td", { class: "num cases", text: num(r.n) }),
          h("td", { class: "num", text: Number.isFinite(r.tokens) ? num(Math.round(r.tokens)) : "–" }),
          h("td", { class: "num", text: secs(r.time) })))))));
}

// ------------------------------------------------------------------ scoreboard

const SHOW_FILTERS = {
  all: { label: "All cases", test: () => true },
  notcorrect: { label: "Some run isn't correct", test: (byV) => byV.some((os) => os.some((o) => o !== "correct")) },
  changed: { label: "Some run changed behaviour", test: (byV) => byV.some((os) => os.includes("changed_behaviour")) },
  broken: { label: "Some run is still broken", test: (byV) => byV.some((os) => os.includes("still_broken")) },
  cosmetic: { label: "Some run is cosmetic only", test: (byV) => byV.some((os) => os.includes("cosmetic_only")) },
  differ: { label: "Versions disagree",
    test: (byV) => byV.some((os) => os.length && os.every((o) => o === "correct")) && byV.some((os) => os.some((o) => o !== "correct")) },
};

function renderBoard(params) {
  const box = $("#board");
  let set = params.set;
  if (!DATA.sets.includes(set)) set = DATA.sets.find((x) => casesIn(x).length) || DATA.sets[0];
  if (!set) {
    box.replaceChildren(h("p", { class: "empty", text: "No test sets in the data yet." }));
    return;
  }
  rememberSet(set);
  const show = Object.hasOwn(SHOW_FILTERS, params.show) ? params.show : "all";
  const kinds = orderBy(new Set(casesIn(set).map((c) => c.kind)), KIND_ORDER);
  const kind = kinds.includes(params.kind) ? params.kind : "";
  document.title = `Scoreboard: ${setTitle(set)} · n8n repair agent`;
  const tabFocused = !!document.activeElement?.closest?.("#board .tabs");

  // Sets with no cases in this export get no tab (unless a link asked for one).
  const tabs = h("nav", { class: "tabs", "aria-label": "Test sets" }, DATA.sets.filter((x) => x === set || casesIn(x).length).map((x) =>
    h("a", { href: boardHash(x), "aria-current": x === set ? "page" : null },
      setTitle(x), h("span", { class: "n", text: `${casesIn(x).length}` }))));
  const showSel = h("select", { id: "f-show" }, Object.entries(SHOW_FILTERS).map(([k, f]) =>
    h("option", { value: k, selected: k === show ? true : null, text: f.label })));
  const kindSel = h("select", { id: "f-kind" },
    h("option", { value: "", text: "All kinds" }),
    kinds.map((k) => h("option", { value: k, selected: k === kind ? true : null, text: `${kindInfo(k).label} (${k})` })));
  const shown = h("span", { class: "shown", "aria-live": "polite" });
  const tableBox = h("div");
  const update = () => {
    setHash(boardHash(set, showSel.value, kindSel.value));
    renderMatrix(tableBox, shown, set, showSel.value, kindSel.value);
  };
  showSel.addEventListener("change", update);
  kindSel.addEventListener("change", update);

  box.replaceChildren(
    tabs,
    h("p", { class: "prose", text: setWhat(set) }),
    h("div", { class: "filters" },
      h("label", { class: "field" }, "Show", showSel),
      h("label", { class: "field" }, "Kind of break", kindSel),
      shown),
    legend(),
    tableBox);
  renderMatrix(tableBox, shown, set, show, kind);
  if (tabFocused) box.querySelector('.tabs a[aria-current="page"]')?.focus();
}

function rememberSet(set) {
  lastSet = set;
  const nav = document.querySelector('.site-nav a[data-nav="board"]');
  if (nav) nav.setAttribute("href", boardHash(set));
}

function renderMatrix(box, shownEl, set, show, kind) {
  const all = casesIn(set);
  const versions = DATA.versions.filter((v) => all.some((c) => outcomesOf(c, v).length));
  if (!all.length || !versions.length) {
    shownEl.textContent = "";
    box.replaceChildren(h("p", { class: "empty", text: "No runs recorded for this set yet." }));
    return;
  }
  const rows = all.filter((c) => (!kind || c.kind === kind) && SHOW_FILTERS[show].test(versions.map((v) => outcomesOf(c, v))));
  shownEl.textContent = `Showing ${num(rows.length)} of ${plural(all.length, "case")}`;
  if (!rows.length) {
    box.replaceChildren(h("p", { class: "empty", text: "No cases match these filters." }));
    return;
  }

  const head = h("thead", {},
    h("tr", {},
      h("th", { scope: "col", class: "rowhead", text: "Case" }),
      versions.map((v) => h("th", { scope: "col", class: "vcol", title: vTitle(v) }, v, h("span", { text: vSub(v) })))));
  // Totals stay pinned to the bottom of the scroll area, so they're visible next to any row.
  const foot = h("tfoot", {},
    h("tr", { class: "totals-row" },
      h("th", { scope: "row", class: "rowhead", text: rows.length === all.length ? "Correct runs" : "Correct runs (rows shown)" }),
      versions.map((v) => {
        const t = tally(rows.flatMap((c) => outcomesOf(c, v)));
        return h("td", { title: tallyText(t) }, h("b", { text: num(t.correct || 0) }), `/${num(t.total)}`);
      })));

  const body = h("tbody");
  let group = null;
  for (const c of rows) {
    if (c.workflow !== group) {
      group = c.workflow;
      body.append(h("tr", { class: "group" }, h("th", { scope: "colgroup", colspan: String(versions.length + 1) },
        h("span", { class: "gname", text: c.workflow }), " ",
        c.private ? h("span", { class: "tag private", title: "Not public yet: node contents are hidden in the replay", text: "private" }) : null)));
    }
    const k = kindInfo(c.kind);
    body.append(h("tr", {},
      h("th", { scope: "row", class: "rowhead" },
        h("a", { href: caseHash(c.id, defaultCompare(c)) },
          h("span", { class: "tag kind", title: k.desc, text: c.kind }), " ",
          h("span", { class: "what", text: c.what }),
          Number.isFinite(c.errors_before) ? h("span", { class: "errs", text: `${plural(c.errors_before, "lint error")} before the repair` }) : null)),
      versions.map((v) => cell(c, v))));
  }
  box.replaceChildren(h("div", { class: "matrix-wrap", role: "region", "aria-label": `Scoreboard for ${setTitle(set)}`, tabindex: "0" },
    h("table", { class: "matrix" },
      h("caption", { class: "sr-only", text: `Outcome of every run in ${setTitle(set)}, by case and version.` }),
      head, body, foot)));
}

function cell(c, v) {
  const outs = outcomesOf(c, v);
  if (!outs.length) return h("td", { class: "none", title: `No ${v} runs`, "aria-label": `No ${v} runs` }, "–");
  const firstBad = outs.findIndex((o) => o !== "correct");
  const list = outs.map((o) => outcomeInfo(o).label.toLowerCase()).join(", ");
  return h("td", { class: "cell" },
    h("a", { class: "cell", href: caseHash(c.id, [v], null, 0, `${v}:${firstBad >= 0 ? firstBad + 1 : 1}`),
      title: `${vTitle(v)}: ${list}`,
      "aria-label": `${v}, ${plural(outs.length, "run")}: ${list}. Replay${firstBad >= 0 ? " the first one that isn't correct" : ""}.` },
    outs.map((o) => dot(o))));
}

function defaultCompare(c, available) {
  const have = available || Object.keys(c.summary || {}).filter((v) => outcomesOf(c, v).length);
  const picked = DEFAULT_COMPARE.filter((v) => have.includes(v));
  return picked.length ? picked : orderBy(have, VERSION_ORDER).slice(0, 3);
}

// ------------------------------------------------------------------ case replay

const player = {
  entry: null, detail: null, available: [], versions: [], run: 1, step: 0, max: 0,
  playing: false, speed: 1, timer: 0, cols: [], els: {}, token: 0,
};

const ICONS = {
  restart: "M5 5h2.5v14H5zM19 5v14L8.5 12z",
  back: "M17 5v14L6.5 12z",
  play: "M7 5v14l11-7z",
  pause: "M6.5 5H10v14H6.5zM14 5h3.5v14H14z",
  next: "M7 5v14l10.5-7z",
  end: "M5 5v14l10.5-7zM16.5 5H19v14h-2.5z",
};
const icon = (name) => s("svg", { viewBox: "0 0 24 24", "aria-hidden": "true", focusable: "false" }, s("path", { d: ICONS[name] }));
function ctl(name, label, onclick, primary = false) {
  return h("button", { type: "button", class: `btn${primary ? " primary" : ""}`, "aria-label": label, onclick },
    icon(name), h("span", { class: "label", text: label }));
}

/** Forget the replay on screen, so keyboard shortcuts and the hash stop following it. */
function resetPlayer() {
  stopPlayback();
  player.entry = player.detail = null;
  player.els = {};
  player.cols = [];
}

async function renderCase(params) {
  const box = $("#case");
  const token = ++player.token;
  const entry = DATA.byId.get(params.case);
  if (!entry) {
    resetPlayer();
    document.title = "Case not found · n8n repair agent";
    box.replaceChildren(h("h1", { tabindex: "-1", text: "Case not found" }),
      h("p", {}, "There is no case with the id ", h("code", { text: params.case || "(empty)" }), ". ",
        h("a", { href: boardHash(lastSet || DATA.sets[0] || "tuned"), text: "Back to the scoreboard" })));
    return;
  }
  const newCase = player.entry?.id !== entry.id;
  document.title = `${entry.workflow}, ${kindInfo(entry.kind).label.toLowerCase()} · n8n repair agent`;
  rememberSet(entry.set);
  const requested = (params.v || "").split(",").filter(Boolean);
  if (newCase || !player.detail) {
    player.detail = null;
    box.replaceChildren(crumbs(entry, requested).nav, caseHeader(entry, null), h("p", { class: "loading", text: "Loading the runs…" }));
  }
  let detail;
  try {
    detail = await loadCase(entry);
  } catch (e) {
    if (token === player.token) {
      resetPlayer();
      box.querySelector(".loading")?.remove();
      box.append(errorBox(h("p", { text: `This case couldn't be loaded: ${e.message}` })));
    }
    return;
  }
  if (token !== player.token) return; // the reader moved on while this loaded

  player.entry = entry;
  player.detail = detail;
  const runsOf = (v) => (Array.isArray(detail.runs?.[v]) ? detail.runs[v] : []);
  player.available = orderBy(Object.keys(detail.runs || {}).filter((v) => runsOf(v).length), VERSION_ORDER);
  const asked = requested.filter((v) => player.available.includes(v));
  const missing = requested.filter((v) => !player.available.includes(v));
  player.versions = asked.length ? orderBy(new Set(asked), VERSION_ORDER) : defaultCompare(entry, player.available);
  const [atV, atN] = (params.at || "").split(":");
  const atRun = runsOf(atV)[Number.parseInt(atN, 10) - 1]?.run;
  player.run = pickRun(atRun ?? Number.parseInt(params.run, 10));

  const els = player.els = {};
  const nav = crumbs(entry, player.versions);
  els.pager = nav.links;
  // The link asked for versions this case has no runs of: say so instead of quietly showing others.
  els.versionNote = missing.length ? h("p", { class: "inline-note", role: "status",
    text: `No runs of ${missing.join(", ")} for this case. Showing ${player.versions.join(", ")}.` }) : null;
  els.chips = h("div", { class: "chip-row" }, player.available.map((v) => {
    const runs = runsOf(v);
    const chip = h("button", { type: "button", class: "chip", title: vTitle(v), onclick: () => toggleVersion(v) },
      h("span", { class: "v", text: v }),
      h("span", { class: "dots", "aria-hidden": "true" }, runs.map((r) => dot(r.outcome))),
      h("span", { class: "sr-only", text: ` ${vTitle(v)}: ${runs.map((r) => `run ${r.run} ${outcomeInfo(r.outcome).label.toLowerCase()}`).join(", ")}` }));
    chip.dataset.v = v;
    return chip;
  }));
  els.run = h("select", { id: "run-select", onchange: () => {
    player.run = Number(els.run.value);
    rebuild(true);
  } });
  els.play = ctl("play", "Play", togglePlay, true);
  els.restart = ctl("restart", "Restart", () => goTo(0));
  els.back = ctl("back", "Back", () => stepBy(-1));
  els.next = ctl("next", "Next", () => stepBy(1));
  els.end = ctl("end", "End", () => goTo(player.max));
  els.speed = h("select", { "aria-label": "Playback speed", onchange: () => {
    player.speed = Number(els.speed.value) || 1;
    if (player.playing) scheduleTick();
  } }, [0.5, 1, 2, 4].map((x) => h("option", { value: String(x), selected: x === player.speed ? true : null, text: `${x}×` })));
  els.slider = h("input", { type: "range", min: "0", value: "0", step: "1", "aria-label": "Step",
    oninput: () => {
      stopPlayback();
      player.step = Number(els.slider.value);
      applyStep({ announce: true });
    } });
  els.pos = h("output", { "aria-live": "off" });
  els.cols = h("div", { class: "cols" });
  els.live = h("div", { class: "sr-only", "aria-live": "polite" });

  fill(box,
    nav.nav,
    caseHeader(entry, detail),
    h("div", { class: "pickers" },
      h("fieldset", { class: "chips" }, h("legend", { text: "Compare versions side by side" }), els.chips),
      h("label", { class: "field", for: "run-select" }, "Run", els.run),
      h("button", { type: "button", class: "btn", onclick: (e) => copyLink(e.currentTarget) }, "Copy link to this step")),
    els.versionNote,
    h("div", { class: "player", role: "group", "aria-label": "Playback" },
      h("div", { class: "btns" }, els.restart, els.back, els.play, els.next, els.end),
      h("label", { class: "speed" }, "Speed", els.speed),
      h("div", { class: "scrub" }, h("span", { "aria-hidden": "true", text: "Step" }), els.pos, els.slider)),
    h("p", { class: "keys" }, "Keys: ", h("kbd", { text: "Space" }), " play or pause · ", h("kbd", { text: "←" }), " ",
      h("kbd", { text: "→" }), " step · ", h("kbd", { text: "Home" }), " restart · ", h("kbd", { text: "End" }), " skip to the end"),
    els.cols,
    els.live);

  rebuild(false);
  player.step = clamp(Number.parseInt(params.step, 10) || 0, 0, player.max);
  applyStep({ replaceHash: true });
  if (newCase && booted) {
    window.scrollTo(0, 0);
    $("#case-title")?.focus({ preventScroll: true });
  }
}

/** The run number to show: the one asked for if a selected version has it, else the first one. */
function pickRun(asked) {
  const nums = runNumbers();
  return nums.includes(asked) ? asked : nums[0] ?? 1;
}
function runNumbers() {
  const set = new Set();
  for (const v of player.versions) for (const r of player.detail.runs[v] || []) set.add(r.run);
  return [...set].sort((a, b) => a - b);
}

/** Back to the scoreboard, plus previous and next case links. Returns the nav and its pager links,
 * so rebuild() can keep the links in step with the versions being compared. */
function crumbs(entry, versions) {
  const list = casesIn(entry.set);
  const i = list.findIndex((c) => c.id === entry.id);
  const links = [];
  const link = (c, text) => {
    const a = h("a", { href: pagerHash(c, versions), text });
    links.push({ a, c });
    return a;
  };
  const nav = h("nav", { class: "crumbs", "aria-label": "Case navigation" },
    h("a", { href: boardHash(entry.set), text: `← ${setTitle(entry.set)}` }),
    h("span", { class: "pager" },
      i > 0 ? link(list[i - 1], "Previous case") : null,
      i >= 0 && i < list.length - 1 ? link(list[i + 1], "Next case") : null,
      i >= 0 ? h("span", { class: "muted", text: `${i + 1} of ${list.length}` }) : null));
  return { nav, links };
}
/** A link to another case that compares the same versions, as far as that case has runs of them. */
function pagerHash(c, versions) {
  const keep = (versions || []).filter((v) => outcomesOf(c, v).length);
  return caseHash(c.id, keep.length ? keep : null);
}

function caseHeader(entry, detail) {
  const k = kindInfo(entry.kind);
  const lintBefore = Array.isArray(detail?.lint_before) ? detail.lint_before : [];
  return h("div", { class: "case-head" },
    h("h1", { id: "case-title", tabindex: "-1" }, entry.workflow, h("span", { class: "muted", text: ` · ${k.label}` })),
    h("p", { class: "meta" },
      h("span", { class: "tag", text: setTitle(entry.set) }),
      h("span", { class: "tag kind", title: k.desc, text: entry.kind }),
      entry.private ? h("span", { class: "tag private", text: "private workflow" }) : null),
    h("p", { class: "what-broke" }, h("strong", { text: "What broke: " }), entry.what),
    entry.private ? h("p", { class: "notice", text: "This workflow isn't public yet, so its contents are hidden. You still "
      + "see node names, field paths, tool names, timings, token counts and outcomes. Hidden: what the nodes contain, any "
      + "text the model wrote (edits, summaries, replies that weren't valid JSON), the expressions quoted in lint errors, "
      + "and the values in the change list." }) : null,
    lintBefore.length ? h("details", { class: "lint-before", open: lintBefore.length <= 4 ? true : null },
      h("summary", { text: `n8n-lint found ${plural(lintBefore.length, "error")} before the repair` }),
      h("ul", { class: "lint-list" }, lintBefore.map((x) => h("li", { text: String(x) })))) : null);
}

function toggleVersion(v) {
  const on = player.versions.includes(v);
  if (on && player.versions.length === 1) {
    announce("At least one version stays selected.");
    return;
  }
  player.versions = orderBy(on ? player.versions.filter((x) => x !== v) : [...player.versions, v], VERSION_ORDER);
  player.run = pickRun(player.run);
  player.els.versionNote?.remove(); // it was about the link; the reader has now picked versions
  rebuild(true);
}

/** Rebuild the columns after the case, versions or run changed. The step is kept (and clamped). */
function rebuild(push) {
  const { els, detail } = player;
  for (const chip of els.chips.children) chip.setAttribute("aria-pressed", String(player.versions.includes(chip.dataset.v)));
  els.run.replaceChildren(...runNumbers().map((n) => h("option", { value: String(n), selected: n === player.run ? true : null,
    text: `Run ${n}: ${player.versions.map((v) => {
      const r = (detail.runs[v] || []).find((x) => x.run === n);
      return `${v} ${r ? outcomeInfo(r.outcome).short : "not recorded"}`;
    }).join(", ")}` })));
  els.run.disabled = els.run.options.length < 2;

  const cols = player.versions.map((v) => {
    const runs = detail.runs[v] || [];
    const exact = runs.find((x) => x.run === player.run);
    const r = exact || runs[0] || null; // a version without this run shows its first one
    return { v, r, fallback: !exact && r ? r.run : null, steps: r && Array.isArray(r.steps) ? r.steps : [] };
  });
  player.max = Math.max(0, ...cols.map((c) => c.steps.length));
  const scaleMax = Math.max(1, ...cols.flatMap((c) => c.steps.map((st) => Number(st.in) || 0)));
  const slots = Math.max(12, player.max);
  els.cols.classList.toggle("single", cols.length === 1);
  els.cols.replaceChildren(...cols.map((c) => buildColumn(c, scaleMax, slots)));
  player.cols = cols;
  els.slider.max = String(player.max);
  els.slider.disabled = player.max === 0;
  for (const { a, c } of els.pager || []) a.setAttribute("href", pagerHash(c, player.versions));
  if (push) {
    player.step = clamp(player.step, 0, player.max);
    applyStep({ pushHash: true });
  }
}

function buildColumn(c, scaleMax, slots) {
  c.progress = h("p", { class: "col-progress" });
  const head = h("header", { class: "col-head" },
    h("h2", { text: vTitle(c.v) }), h("p", { class: "col-what", text: vWhat(c.v) }),
    c.fallback ? h("p", { class: "col-note", text: `Run ${player.run} wasn't recorded for ${c.v}, so this is run ${c.fallback}.` }) : null,
    c.progress);
  if (!c.r) {
    c.cards = [];
    c.note = h("p", { class: "col-note", text: "No recorded run for this version." });
    c.verdict = h("div", { hidden: true });
    c.bars = [];
    c.marker = null;
    return h("article", { class: "col", "aria-label": vTitle(c.v) }, head, c.note);
  }
  const list = h("ol", { class: "steps", "aria-label": `${c.v} steps` });
  c.cards = c.steps.map((st, i) => {
    const li = stepCard(st, i);
    li.hidden = true;
    list.append(li);
    return li;
  });
  c.note = h("p", { class: "col-note", text: c.steps.length ? "Press Play or Next to start." : "This run has no recorded steps." });
  c.verdict = verdictCard(c.r);
  c.verdict.hidden = true;
  return h("article", { class: "col", "aria-label": vTitle(c.v) }, head, c.note, list, c.verdict, tokenChart(c, scaleMax, slots));
}

function stepCard(st, i) {
  const failed = st.ok === false;
  const tool = String(st.tool ?? "?");
  const li = h("li", { class: `step${failed ? " fail" : ""}` },
    h("div", { class: "step-top" },
      h("span", { class: "step-n", "aria-hidden": "true", text: String(i + 1) }),
      h("code", { class: "tool", title: TOOL_HELP[tool] || null, text: tool }),
      failed ? h("span", { class: "tag fail", text: "failed" }) : null,
      st.repeat ? h("span", { class: "tag repeat", title: "The same failed call again. The agent refused it without running it.", text: "repeat" }) : null,
      st.finish === "length" ? h("span", { class: "tag fail", text: "hit the reply limit" }) : null,
      h("span", { class: "cost", title: `Input → output tokens of this model call; it took ${num(st.ms)} ms` },
        `${num(st.in)} → ${num(st.out_tok)} tokens · ${dur(st.ms)}`)));
  if (tool === "apply_workflow") {
    li.append(h("p", { class: "note", text: st.finish === "length"
      ? "The model was writing the whole workflow back and ran out of room, so the JSON is incomplete."
      : "The model wrote the whole workflow back in one reply." }));
  } else if (tool === "invalid") {
    const raw = st.args?.raw;
    const hidden = typeof raw === "string" && HIDDEN_TEXT.test(raw); // a private workflow: the reply is not shown
    li.append(h("p", { class: "note", text: hidden
      ? `The reply wasn't valid JSON, so no tool ran. Its text (${raw.slice(1, -8).trim()}) is hidden, because this workflow isn't public yet.`
      : "The reply wasn't valid JSON, so no tool ran. It began:" }));
    if (hidden) {
      li.append(resultBlock(st, failed));
      return li;
    }
  }
  li.append(argsBlock(st, tool), resultBlock(st, failed));
  return li;
}
// export_site.py's placeholder for hidden text in private workflows: "[58 characters hidden]".
const HIDDEN_TEXT = /^\[\d[\d,]* characters? hidden\]$/;

/** Tool arguments as indented JSON. Long strings are cut to keep cards short; "Show all" shows them. */
function argsBlock(st, tool) {
  const args = st.args;
  if (tool === "invalid" && args && typeof args.raw === "string") return h("pre", { text: args.raw || "(an empty reply)" });
  if (args && typeof args === "object" && !Array.isArray(args) && !Object.keys(args).length) {
    return h("p", { class: "noargs", text: "No arguments." });
  }
  const LIMIT = 200;
  let cut = false;
  const brief = JSON.stringify(args, (k, v) => (typeof v === "string" && v.length > LIMIT ? ((cut = true), v.slice(0, LIMIT) + "…") : v), 2) ?? String(args);
  const pre = h("pre", { text: brief });
  if (!cut) return pre;
  const full = JSON.stringify(args, null, 2);
  const more = `Show all (${num(full.length)} characters)`;
  const btn = h("button", { type: "button", class: "linkish", "aria-expanded": "false", text: more });
  btn.addEventListener("click", () => {
    const open = btn.getAttribute("aria-expanded") === "true";
    pre.textContent = open ? brief : full;
    btn.textContent = open ? more : "Show less";
    btn.setAttribute("aria-expanded", String(!open));
  });
  return h("div", { class: "args" }, pre, btn);
}

/** The tool's answer: inline when short, otherwise collapsible (open when the call failed). */
function resultBlock(st, failed) {
  const text = st.result === null || st.result === undefined ? "" : String(st.result);
  if (!text) return h("p", { class: "result muted", text: "No result." });
  if (text.length <= 140 && !text.includes("\n")) {
    return h("p", { class: `result${failed ? " fail" : ""}` },
      h("span", { class: "arrow", "aria-hidden": "true", text: "→" }), h("span", { class: "sr-only", text: "Result: " }), text);
  }
  const first = text.split("\n")[0];
  const preview = first.length > 80 ? first.slice(0, 80) + "…" : first;
  const clipped = text.length >= RESULT_CAP ? "\n[… the recording kept the first 1,500 characters]" : "";
  return h("details", { class: "result", open: failed ? true : null },
    h("summary", {}, "Result: ", h("span", { class: "preview", text: preview }), ` (${plural(text.length, "character")})`),
    h("pre", { text: text + clipped }));
}

function verdictCard(r) {
  const info = outcomeInfo(r.outcome);
  const changes = Array.isArray(r.changes) ? r.changes.map(String) : [];
  const item = (label, value) => h("div", {}, h("dt", { text: label }), h("dd", { text: value }));
  return h("section", { class: `verdict ${outcomeClass(r.outcome)}`, "aria-label": `Verdict: ${info.label}` },
    h("p", { class: "outcome-badge" }, dot(r.outcome, "big"), info.label),
    h("p", { class: "desc", text: info.desc }),
    h("h3", { text: r.outcome === "still_broken" ? "Differences from the original" : "What the diff found" }),
    changeList(changes, r.outcome === "still_broken" ? "No differences listed." : "Same behaviour as the original."),
    h("dl", { class: "totals" },
      item("Model calls", num(r.calls)),
      item("Tokens in", num(r.tokens_in)),
      item("Tokens out", num(r.tokens_out)),
      item("Time", secs(r.seconds)),
      item("Failed tool calls", num(r.tool_errors)),
      r.repeats ? item("Repeats", num(r.repeats)) : null));
}

/** The referee's change list, first few lines shown, the rest behind "Show all". */
function changeList(changes, emptyText) {
  if (!changes.length) return h("p", { class: "small", text: emptyText });
  const SHOW = 6;
  const items = changes.map((c, i) => h("li", { hidden: i >= SHOW ? true : null }, h("code", { text: c })));
  const ul = h("ul", { class: "changes" }, items);
  if (changes.length <= SHOW) return ul;
  const more = `Show all ${changes.length}`;
  const btn = h("button", { type: "button", class: "linkish", "aria-expanded": "false", text: more });
  btn.addEventListener("click", () => {
    const open = btn.getAttribute("aria-expanded") === "true";
    items.forEach((li, i) => { if (i >= SHOW) li.hidden = open; });
    btn.textContent = open ? more : "Show fewer";
    btn.setAttribute("aria-expanded", String(!open));
  });
  return h("div", {}, ul, btn);
}

/** Input tokens per model call. Every column uses the same scale, so a 90K-token run looks 6 times
 * taller than a 15K one. Bars light up as the replay reaches them. */
function tokenChart(c, scaleMax, slots) {
  const W = 360, H = 84, top = 14, base = 74;
  const slot = W / slots, bw = Math.min(24, slot - 3);
  const ins = c.steps.map((st) => Number(st.in) || 0);
  const total = ins.reduce((a, b) => a + b, 0);
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `Input tokens per model call for ${c.v}: ${ins.map(num).join(", ")}. Total ${num(total)}.` },
  s("line", { class: "tok-grid", x1: 0, x2: W, y1: top, y2: top }),
  s("text", { class: "tok-label", x: 0, y: top - 4 }, `${compact(scaleMax)} tokens`),
  s("line", { class: "tok-base", x1: 0, x2: W, y1: base, y2: base }));
  c.bars = c.steps.map((st, i) => {
    const bh = ins[i] > 0 ? Math.max(1.5, (ins[i] / scaleMax) * (base - top)) : 0;
    const x = i * slot + (slot - bw) / 2;
    const g = s("g", {},
      s("rect", { class: "hit", x: (i * slot).toFixed(2), y: 0, width: slot.toFixed(2), height: H }),
      s("path", { class: `bar${st.ok === false ? " failed" : ""}`, d: barPath(x, base - bh, bw, bh, 3) }));
    tip(g, [`${num(ins[i])} tokens in`, `Call ${i + 1}: ${String(st.tool ?? "?")}${st.ok === false ? " (failed)" : ""}`,
      `${num(st.out_tok)} tokens out · ${dur(st.ms)}`]);
    svg.append(g);
    return g.lastChild;
  });
  c.marker = s("path", { class: "tok-label", d: "M0,0l4,6h-8z", visibility: "hidden" });
  c.markerSlot = { slot, base };
  svg.append(c.marker);
  const out = c.r.tokens_out;
  return h("figure", { class: "tokens" }, svg,
    h("figcaption", {}, `Input tokens per model call: ${num(total)} in total${Number.isFinite(out) ? `, ${num(out)} out` : ""}. `
      + `Same scale in every column. Red bars are failed tool calls.`));
}

function barPath(x, y, w, hgt, r) {
  if (hgt <= 0) return "";
  r = Math.max(0, Math.min(r, w / 2, hgt));
  const f = (n) => n.toFixed(2);
  return `M${f(x)},${f(y + hgt)}V${f(y + r)}Q${f(x)},${f(y)} ${f(x + r)},${f(y)}H${f(x + w - r)}`
    + `Q${f(x + w)},${f(y)} ${f(x + w)},${f(y + r)}V${f(y + hgt)}Z`;
}

/** Show the first `step` steps of every column, plus verdicts, chart state, controls and hash. */
function applyStep(opts = {}) {
  const k = player.step;
  const { els } = player;
  for (const c of player.cols) {
    c.cards.forEach((li, i) => {
      const show = i < k;
      if (show && li.hidden && opts.animate) {
        li.classList.remove("enter");
        void li.offsetWidth; // restart the CSS animation
        li.classList.add("enter");
      }
      li.hidden = !show;
      li.classList.toggle("latest", i === k - 1);
    });
    if (!c.r) continue;
    const n = c.steps.length;
    const done = k >= n; // also true from the start for a run with no recorded steps
    c.verdict.hidden = !done;
    c.note.hidden = n > 0 && k > 0; // "Press Play…" until the first step; "no recorded steps" stays
    c.bars.forEach((bar, i) => {
      bar.classList.toggle("seen", i < k);
      bar.classList.toggle("current", i === k - 1);
    });
    if (c.marker) {
      const on = k > 0 && k <= n;
      c.marker.setAttribute("visibility", on ? "visible" : "hidden");
      if (on) c.marker.setAttribute("transform", `translate(${((k - 0.5) * c.markerSlot.slot).toFixed(2)},${c.markerSlot.base + 2})`);
    }
    const soFar = c.steps.slice(0, Math.min(k, n)).reduce((a, st) => a + (Number(st.in) || 0), 0);
    c.progress.textContent = done ? `Finished: ${plural(n, "model call")}, ${num(c.r.tokens_in)} tokens in, ${secs(c.r.seconds)}.`
      : k === 0 ? `Ready: ${plural(n, "model call")}.`
        : `Step ${k} of ${n} · ${num(soFar)} tokens in so far`;
  }
  els.slider.value = String(k);
  els.pos.textContent = `${k} of ${player.max}`;
  const focused = document.activeElement;
  els.restart.disabled = els.back.disabled = k === 0;
  els.next.disabled = els.end.disabled = k >= player.max;
  els.play.disabled = player.max === 0;
  // A button that just became disabled drops keyboard focus; hand it to Play instead.
  if (focused instanceof HTMLButtonElement && focused.disabled && !els.play.disabled) els.play.focus();
  updatePlayButton();
  if (opts.announce) announce(stepSummary());
  if (opts.follow) follow();
  const hash = caseHash(player.entry.id, player.versions, player.run, k);
  if (opts.pushHash) setHash(hash, true);
  else setHash(hash, false);
}

function stepSummary() {
  const k = player.step;
  const parts = player.cols.filter((c) => c.r).map((c) => {
    const n = c.steps.length;
    if (k === 0) return "";
    if (k > n) return "";
    const st = c.steps[k - 1];
    const what = `${c.v}: ${st.tool}${st.ok === false ? ", failed" : ""}`;
    return k === n ? `${what}. ${c.v} finished: ${outcomeInfo(c.r.outcome).label}.` : `${what}.`;
  }).filter(Boolean);
  return `Step ${k} of ${player.max}. ${parts.join(" ")}`;
}

/** While playing, keep the newest step in view. */
function follow() {
  const k = player.step;
  const c = player.cols.find((col) => col.r && k <= col.steps.length && k > 0);
  const card = c?.cards[k - 1];
  if (!card) return;
  const r = card.getBoundingClientRect();
  if (r.bottom > innerHeight - 16 || r.top < 0) {
    const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    card.scrollIntoView({ block: "nearest", behavior: reduce ? "auto" : "smooth" });
  }
}

async function copyLink(btn) {
  try {
    await navigator.clipboard.writeText(location.href);
    btn.textContent = "Link copied";
  } catch {
    btn.textContent = "Copy the address bar instead";
  }
  setTimeout(() => { btn.textContent = "Copy link to this step"; }, 2500);
}

function announce(text) {
  const live = player.els.live;
  if (!live) return;
  live.textContent = "";
  setTimeout(() => { live.textContent = text; }, 40);
}

function updatePlayButton() {
  const b = player.els.play;
  if (!b) return;
  const label = player.playing ? "Pause" : "Play";
  b.setAttribute("aria-label", label);
  b.replaceChildren(icon(player.playing ? "pause" : "play"), h("span", { class: "label", text: label }));
}

function togglePlay() {
  if (player.playing) {
    stopPlayback();
    announce(`Paused at step ${player.step} of ${player.max}.`);
    return;
  }
  if (!player.max) return;
  if (player.step >= player.max) player.step = 0;
  player.playing = true;
  tick(); // take the first step straight away
}
function tick() {
  if (!player.playing) return;
  player.step = Math.min(player.max, player.step + 1);
  applyStep({ animate: true, follow: true });
  if (player.step >= player.max) {
    stopPlayback();
    announce(`Finished. ${stepSummary()}`);
  } else {
    scheduleTick();
  }
}
function scheduleTick() {
  clearTimeout(player.timer);
  player.timer = setTimeout(tick, STEP_MS / player.speed);
}
function stopPlayback() {
  const was = player.playing;
  player.playing = false;
  clearTimeout(player.timer);
  if (was) updatePlayButton();
}
function stepBy(d) {
  stopPlayback();
  const k = clamp(player.step + d, 0, player.max);
  if (k === player.step) return;
  player.step = k;
  applyStep({ animate: d > 0, announce: true });
}
function goTo(k) {
  stopPlayback();
  player.step = clamp(k, 0, player.max);
  applyStep({ announce: true });
}

// Keyboard shortcuts on the replay page: Space, arrows, Home and End (no letter keys, so nothing
// fires by accident). They work when the page, the case title or a player button has focus. Form
// fields, and links, buttons and summaries outside the player, keep their usual keys.
document.addEventListener("keydown", (e) => {
  if (currentView !== "case" || !player.detail || !player.els.play) return;
  if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
  const t = e.target instanceof Element ? e.target : null;
  if (t?.closest("input, textarea, select, [contenteditable]")) return;
  const control = t?.closest("a, button, summary");
  if (control && !control.closest(".player")) return;
  const key = e.key;
  if (key === " ") {
    if (control) return; // a focused player button: Space presses it
    e.preventDefault();
    togglePlay();
  } else if (key === "ArrowLeft") { e.preventDefault(); stepBy(-1); }
  else if (key === "ArrowRight") { e.preventDefault(); stepBy(1); }
  else if (key === "Home") { e.preventDefault(); goTo(0); }
  else if (key === "End") { e.preventDefault(); goTo(player.max); }
});

// ------------------------------------------------------------------ check a repair

let checkWired = false;
let examples = null; // null: not loaded yet; []: none
let examplesLoading = null;
let currentExample = null;

function renderCheck(params) {
  document.title = "Check a repair · n8n repair agent";
  if (!checkWired) wireCheck();
  ensureExamples().then(() => {
    if (params.example === undefined) return;
    const n = Number.parseInt(params.example, 10);
    const ex = examples[n - 1];
    if (!ex) { // say so, rather than quietly ignoring the link
      $("#example-info").replaceChildren(h("p", { class: "inline-note", role: "status", text: examples.length
        ? `There is no example ${params.example}. Pick one from the list.` : "There are no examples yet." }));
      return;
    }
    if (currentExample !== ex) {
      $("#example-select").value = String(n - 1);
      loadExample(ex, n);
    }
  });
}

function wireCheck() {
  checkWired = true;
  $("#check-run").addEventListener("click", () => runCheck());
  $("#check-clear").addEventListener("click", () => {
    $("#check-original").value = "";
    $("#check-repaired").value = "";
    $("#check-out").replaceChildren();
    $("#example-info").replaceChildren();
    currentExample = null;
    setHash("#check");
  });
  $("#example-load").addEventListener("click", () => {
    const i = Number($("#example-select").value);
    if (examples?.[i]) {
      setHash(`#check&example=${i + 1}`);
      loadExample(examples[i], i + 1);
    }
  });
  for (const [input, area] of [["#file-original", "#check-original"], ["#file-repaired", "#check-repaired"]]) {
    $(input).addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        $(area).value = await file.text();
      } catch (err) {
        $("#check-out").replaceChildren(errorBox(h("p", { text: `Couldn't read ${file.name}: ${err.message}` })));
      }
    });
  }
}

/** examples/index.json: a list of {title, file, expected} (file relative to this folder, or to
 * examples/), or {examples: [...]}. A missing or broken index just means "no examples". */
function ensureExamples() {
  if (!examplesLoading) {
    examplesLoading = fetchJson("examples/index.json").then((data) => {
      const list = Array.isArray(data) ? data : Array.isArray(data?.examples) ? data.examples : [];
      examples = list.map(normaliseExample).filter(Boolean);
    }).catch(() => { examples = []; }).then(fillExampleSelect);
  }
  return examplesLoading;
}

function normaliseExample(e, i) {
  if (typeof e === "string") e = { file: e };
  if (!e || typeof e !== "object") return null;
  const file = [e.file, e.path, e.href, e.url].find((x) => typeof x === "string") || null;
  const title = e.title ?? e.name ?? e.label ?? (file ? file.split("/").pop() : `Example ${i + 1}`);
  return { title: String(title), file, expected: e.expected, note: e.note, original: e.original, repaired: e.repaired ?? e.fixed };
}

function examplePath(p) {
  if (typeof p !== "string" || !SAFE_PATH.test(p)) return null;
  return p.startsWith("examples/") ? p : `examples/${p}`;
}

function fillExampleSelect() {
  const sel = $("#example-select");
  const btn = $("#example-load");
  if (!examples.length) {
    sel.replaceChildren(h("option", { value: "", text: "No examples yet" }));
    sel.disabled = btn.disabled = true;
    return;
  }
  sel.replaceChildren(...examples.map((e, i) => h("option", { value: String(i), text: e.title })));
  sel.disabled = btn.disabled = false;
}

async function loadExample(entry, n) {
  const info = $("#example-info");
  info.replaceChildren(h("p", { class: "loading", text: "Loading the example…" }));
  currentExample = entry; // set now, so a second route while this loads doesn't load it again
  try {
    let doc = entry;
    if (entry.file) {
      const path = examplePath(entry.file);
      if (!path) throw new Error("the example's path isn't a relative path in this folder");
      doc = { ...entry, ...(await fetchJson(path)) };
    }
    const resolve = async (x) => (typeof x === "string" ? fetchJson(examplePath(x) ?? "examples/invalid-path") : x);
    const original = await resolve(doc.original);
    const repaired = await resolve(doc.repaired ?? doc.fixed);
    if (!original || !repaired) throw new Error("the example needs both an original and a repaired workflow");
    $("#check-original").value = JSON.stringify(original, null, 2);
    $("#check-repaired").value = JSON.stringify(repaired, null, 2);
    const facts = [doc.case, doc.version].filter((x) => typeof x === "string").join(" · ");
    fill(info,
      h("p", {}, h("strong", { text: String(doc.title ?? entry.title) }), facts ? h("span", { class: "muted", text: ` (${facts})` }) : null),
      typeof doc.what_broke === "string" ? h("p", { class: "muted", text: `What broke: ${doc.what_broke}` }) : null,
      typeof doc.note === "string" ? h("p", { text: doc.note }) : null,
      doc.broken && typeof doc.broken === "object" ? h("p", {}, h("button", { type: "button", class: "linkish",
        text: "Check the broken workflow instead", onclick: () => {
          $("#check-repaired").value = JSON.stringify(doc.broken, null, 2);
          runCheck({ note: "This is the broken workflow, before any repair." });
        } })) : null);
    runCheck({ expected: entry.expected ?? doc.expected });
  } catch (e) {
    currentExample = null; // let the reader try again
    info.replaceChildren(errorBox(h("p", { text: `Example ${n} couldn't be loaded: ${e.message}` })));
  }
}

function parseWorkflow(text, label) {
  if (!text.trim()) return { error: `Paste the ${label} workflow first.` };
  let value;
  try {
    value = JSON.parse(text);
  } catch (e) {
    return { error: `The ${label} workflow isn't valid JSON: ${e.message}` };
  }
  if (Array.isArray(value)) return { error: `The ${label} JSON is a list. Paste one workflow (an object with "nodes"), not a list of them.` };
  if (!value || typeof value !== "object") return { error: `The ${label} JSON must be a workflow object.` };
  return { value };
}

function runCheck(opts = {}) {
  const out = $("#check-out");
  const a = parseWorkflow($("#check-original").value, "original");
  const b = parseWorkflow($("#check-repaired").value, "repaired");
  const problems = [a.error, b.error].filter(Boolean);
  if (!problems.length && !Array.isArray(a.value.nodes)) problems.push('The original workflow has no "nodes" list.');
  if (problems.length) {
    out.replaceChildren(errorBox(...problems.map((p) => h("p", { text: p }))));
    return;
  }
  let findings, verdict, originalErrors = 0;
  try {
    findings = lint(b.value);
    originalErrors = lint(a.value).filter((f) => f.severity === "error").length;
    verdict = judge(a.value, b.value);
  } catch (e) {
    out.replaceChildren(errorBox(h("p", { text: `The referee couldn't compare these workflows: ${e.message}` })));
    return;
  }
  const bySev = (sev) => findings.filter((f) => f.severity === sev);
  const errs = bySev("error"), warns = bySev("warn"), notes = bySev("info");
  const info = outcomeInfo(verdict.outcome);
  const findingList = (list) => h("ul", { class: "findings" }, list.map((f) =>
    h("li", {}, h("code", { text: f.code }), " ", h("strong", { text: String(f.node) }), `: ${f.message}`)));
  const expected = typeof opts.expected === "string" ? opts.expected : null;

  out.replaceChildren(
    h("div", { class: `panel verdict ${outcomeClass(verdict.outcome)}` },
      h("p", { class: "outcome-badge" }, dot(verdict.outcome, "big"), info.label),
      h("p", { class: "desc", text: info.desc }),
      opts.note ? h("p", { class: "agree", text: opts.note }) : null,
      expected ? h("p", { class: "agree", text: expected === verdict.outcome
        ? `This matches the verdict recorded for this example by the Python referee (${outcomeInfo(expected).label}).`
        : `The recorded verdict for this example was ${outcomeInfo(expected).label}.` }) : null),
    h("div", { class: "panel" },
      h("h3", { text: "n8n-lint on the repaired workflow" }),
      h("p", { text: `${plural(errs.length, "error")}, ${plural(warns.length, "warning")}, ${plural(notes.length, "note")}.` }),
      errs.length ? findingList(errs) : h("p", { class: "muted small", text: "No errors left." }),
      warns.length ? h("details", {}, h("summary", { text: `Warnings (${warns.length})` }), findingList(warns)) : null,
      notes.length ? h("details", {}, h("summary", { text: `Notes (${notes.length})` }), findingList(notes)) : null),
    h("div", { class: "panel" },
      h("h3", { text: "The diff against the original" }),
      changeList(verdict.changes, "Same behaviour as the original."),
      originalErrors ? h("p", { class: "muted small", text: `The original itself has ${plural(originalErrors, "lint error")}. The diff still treats it as the right answer.` }) : null));
}

// ------------------------------------------------------------------ method

function renderMethod() {
  document.title = "Method · n8n repair agent";
  if (DATA.index.model) $("#method-model").textContent = `${DATA.index.model}.`;
  $("#method-sets").replaceChildren(h("dl", { class: "defs" }, DATA.sets.flatMap((x) => [
    h("dt", {}, h("a", { href: boardHash(x), text: setTitle(x) })),
    h("dd", { text: `${setWhat(x)} ${casesIn(x).length ? `(${plural(casesIn(x).length, "case")} in this data.)` : "(Not in this data yet.)"}` }),
  ])));
  const versions = orderBy(new Set([...Object.keys(DATA.index.versions || {}), ...DATA.versions]), VERSION_ORDER);
  $("#method-versions").replaceChildren(...versions.map((v) => {
    const extra = VERSION_TOOLS[v];
    return h("div", { class: "panel version-item" },
      h("h3", { text: vTitle(v) }),
      vWhat(v) ? h("p", { text: vWhat(v) }) : null,
      extra?.how ? h("p", { class: "muted small", text: extra.how }) : null,
      extra?.tools?.length ? h("p", { class: "tools", "aria-label": "Tools" }, extra.tools.map((t) => h("code", { title: TOOL_HELP[t] || null, text: t }))) : null,
      DATA.versions.includes(v) ? null : h("p", { class: "muted small", text: "No runs of this version in the data yet." }));
  }));
  const workflows = new Map(DATA.cases.map((c) => [c.workflow, !!c.private]));
  const hidden = [...workflows.values()].filter(Boolean).length;
  if (workflows.size) {
    $("#method-private").textContent = `${hidden} of the ${workflows.size} workflows aren't public yet. For those, the replay `
      + "shows node names, field paths, tool names, timings, token counts and outcomes. It hides what the nodes contain, any "
      + "text the model wrote (edits, summaries, replies that weren't valid JSON), the expressions quoted in lint errors, and "
      + "the values in the change list. The export stops if any longer piece of private text is left.";
  }
}

// ------------------------------------------------------------------ start

async function boot() {
  // "#main" is the skip link's own target: the browser follows it if the link is used before this
  // script has loaded, and it can arrive in a shared URL. It names no view, so show the overview.
  if (location.hash === "#main") history.replaceState(null, "", location.pathname + location.search);
  $("#skip-link").addEventListener("click", (e) => {
    e.preventDefault();
    $("#main").focus();
  });
  const video = $("#video-link");
  if (video?.getAttribute("href") === "#") video.setAttribute("aria-disabled", "true"); // no video yet
  video?.addEventListener("click", (e) => {
    if (video.getAttribute("href") === "#") e.preventDefault();
  });
  window.addEventListener("hashchange", route);
  window.addEventListener("popstate", route);
  route(); // show the right view while the data loads
  try {
    await loadIndex();
  } catch (e) {
    DATA.error = e;
  }
  currentHash = null;
  await route();
  booted = true;
}

boot();
