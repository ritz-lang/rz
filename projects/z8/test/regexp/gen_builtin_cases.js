#!/usr/bin/env node
// Emits builtin_cases.tsv, the oracle test_regexp_builtin.ritz runs the
// RegExp object and the regex paths of String.prototype against.
//
// Every ordinary row is what Node v22.23.5 (the pinned Node 22 LTS; see
// ../../../test/js/README.md) reports for the equivalent script:
//
//     node gen_builtin_cases.js > builtin_cases.tsv
//
// The `step-limit` row names z8's own engine budget instead: it proves the
// DoS bound, which Node has no equivalent of.
//
// Columns (tab separated):
//   op      exec | test | ctor | match | matchAll | match_str | search |
//           search_str | split | split_lit | split_undef | replace |
//           replaceAll | replace_lit | replaceAll_lit | replace_bang |
//           replaceAll_bang | replace_describe | replaceAll_group
//   pattern the RegExp's source, or the literal text for a *_lit op
//   flags   the RegExp's flags
//   text    the string argument (exec/test) or the receiver (string methods)
//   arg1    replacement template or a split limit
//   arg2    initial lastIndex for exec/test and for the string methods
//   calls   how many exec/test calls to make
//   expect  the test's serializer: `index/whole/caps/groups`, arrays joined
//           by `,` or `;`, `-` for "absent" and `~` for undefined
//   last    the RegExp's lastIndex after the call, or `-` when not checked
//   error   `-`, `SyntaxError`, `TypeError`, `step-limit` or `stack-limit`
//
// Text is escaped as \\, \t, \r, \n, \v, \f so every row stays one line.
function esc(value) {
  let out = "";
  for (const ch of value) {
    if (ch === "\\") out += "\\\\";
    else if (ch === "\t") out += "\\t";
    else if (ch === "\r") out += "\\r";
    else if (ch === "\n") out += "\\n";
    else if (ch === "\v") out += "\\v";
    else if (ch === "\f") out += "\\f";
    else out += ch;
  }
  return out;
}
function caps(m) {
  const parts = [];
  for (let i = 1; i < m.length; i++) parts.push(m[i] === undefined ? "-" : m[i]);
  return parts.length ? parts.join(",") : "-";
}
function groups(m) {
  if (m.groups === undefined) return "-";
  const parts = Object.keys(m.groups).map((k) => `${k}=${m.groups[k]}`);
  return parts.length ? parts.join(",") : "-";
}
function serial(m) {
  if (m === null) return "null";
  return `${m.index}/${m[0]}/${caps(m)}/${groups(m)}`;
}
function arrayText(v) {
  if (v.length === 0) return "-";
  return v.map((x) => (x === undefined ? "~" : String(x))).join(";");
}

const cases = [
  { op: "ctor", pattern: "", flags: "" },
  { op: "ctor", pattern: "a/b", flags: "" },
  { op: "ctor", pattern: "x", flags: "gimsuy" },
  { op: "ctor", pattern: "(", flags: "" },
  { op: "exec", pattern: "a", flags: "", text: "ba" },
  { op: "exec", pattern: "a", flags: "g", text: "ba ab", calls: 3 },
  { op: "exec", pattern: "a", flags: "y", text: "ab", calls: 2 },
  { op: "exec", pattern: "a", flags: "gy", text: "aab", calls: 2 },
  { op: "exec", pattern: "a", flags: "g", text: "ab", arg2: 5 },
  { op: "exec", pattern: "(a)(b)?", flags: "", text: "xa" },
  { op: "exec", pattern: "(?<y>\\d{2})", flags: "", text: "x12" },
  { op: "exec", pattern: "", flags: "g", text: "ab", calls: 2 },
  { op: "exec", pattern: "(a+)+$", flags: "", text: "a".repeat(29) + "!", error: "step-limit" },
  { op: "test", pattern: "a", flags: "g", text: "aba", calls: 2 },
  { op: "test", pattern: "a", flags: "g", text: "bb" },
  { op: "match", pattern: "\\d", flags: "g", text: "a1b2" },
  { op: "match", pattern: "x", flags: "", text: "abc" },
  { op: "match", pattern: "a", flags: "", text: "ab" },
  { op: "match", pattern: "\\d", flags: "g", text: "a1b2", arg2: 4 },
  { op: "match_str", pattern: "a.", flags: "", text: "xay" },
  { op: "match_str", pattern: "\\d", flags: "", text: "a1b2" },
  { op: "matchAll", pattern: "\\d", flags: "g", text: "a1b2" },
  { op: "matchAll", pattern: "a", flags: "", text: "ab" },
  { op: "matchAll", pattern: "a", flags: "g", text: "aab" },
  { op: "matchAll", pattern: "(?:)", flags: "g", text: "ab" },
  { op: "matchAll_str", pattern: "\\d", flags: "", text: "a1b2" },
  { op: "search", pattern: "\\d", flags: "", text: "a1b2" },
  { op: "search", pattern: "z", flags: "", text: "a1b2" },
  { op: "search", pattern: "\\d", flags: "g", text: "a1b2", arg2: 4 },
  { op: "search_str", pattern: "\\d", flags: "", text: "a1b2" },
  { op: "split", pattern: "\\d", flags: "", text: "a1b2c" },
  { op: "split", pattern: "\\d", flags: "", text: "a1b2c", arg1: "2" },
  { op: "split", pattern: "(\\d)", flags: "", text: "a1b2c" },
  { op: "split", pattern: "(?:)", flags: "", text: "abc" },
  { op: "split", pattern: "(?:)", flags: "", text: "abc", arg1: "2" },
  { op: "split", pattern: "a", flags: "", text: "x" },
  { op: "split", pattern: "(?:)", flags: "", text: "" },
  { op: "split", pattern: "\\d", flags: "", text: "a1b", arg1: "0" },
  { op: "split", pattern: "(x)?(a)", flags: "", text: "ab" },
  { op: "split_lit", pattern: ",", flags: "", text: "a,b" },
  { op: "split_lit", pattern: "", flags: "", text: "abc" },
  { op: "split_undef", pattern: "", flags: "", text: "abc" },
  { op: "replace", pattern: "b", flags: "", text: "abc", arg1: "X" },
  { op: "replace", pattern: "\\d", flags: "g", text: "a1b2", arg1: "#" },
  { op: "replace", pattern: "b", flags: "", text: "abc", arg1: "[$&]" },
  { op: "replace", pattern: "b", flags: "", text: "abc", arg1: "[$`]" },
  { op: "replace", pattern: "b", flags: "", text: "abc", arg1: "[$']" },
  { op: "replace", pattern: "(b)", flags: "", text: "abc", arg1: "$1$1" },
  { op: "replace", pattern: "(b)", flags: "", text: "abc", arg1: "$2" },
  { op: "replace", pattern: "(b)?a", flags: "", text: "abc", arg1: "$1X" },
  { op: "replace", pattern: "(?<y>\\d{4})-(?<m>\\d{2})", flags: "", text: "2026-11", arg1: "$<m>/$<y>" },
  { op: "replace", pattern: "a", flags: "", text: "a", arg1: "$$" },
  { op: "replace", pattern: "(?:)", flags: "g", text: "ab", arg1: "-" },
  { op: "replace_lit", pattern: ".", flags: "", text: "a.b", arg1: "X" },
  { op: "replace_lit", pattern: "a", flags: "", text: "aaa", arg1: "b" },
  { op: "replaceAll_lit", pattern: "a", flags: "", text: "aaa", arg1: "b" },
  { op: "replaceAll_lit", pattern: "", flags: "", text: "abc", arg1: "-" },
  { op: "replaceAll", pattern: "\\d", flags: "g", text: "a1b2", arg1: "#" },
  { op: "replaceAll", pattern: "\\d", flags: "", text: "a1b2", arg1: "#" },
  { op: "replace_bang", pattern: "b", flags: "", text: "abc" },
  { op: "replaceAll_bang", pattern: "\\d", flags: "g", text: "a1b2" },
  { op: "replace_describe", pattern: "a", flags: "", text: "xa" },
  { op: "replaceAll_group", pattern: "(\\d)", flags: "g", text: "a1b2" },
];

function compute(c) {
  const calls = c.calls === undefined ? 1 : c.calls;
  if (c.op === "ctor") {
    try {
      const r = new RegExp(c.pattern, c.flags);
      return [`${esc(r.source)}/${esc(r.flags)}`, "-", "-"];
    } catch (e) {
      return ["-", "-", e.name];
    }
  }
  if (c.op === "split_lit" || c.op === "split_undef") {
    const limit = c.arg1 === undefined ? undefined : Number(c.arg1);
    const sep = c.op === "split_lit" ? c.pattern : undefined;
    return [esc(arrayText(c.text.split(sep, limit))), "-", "-"];
  }
  if (c.op === "replace_lit" || c.op === "replaceAll_lit") {
    const all = c.op === "replaceAll_lit";
    const out = all ? c.text.replaceAll(c.pattern, c.arg1) : c.text.replace(c.pattern, c.arg1);
    return [esc(out), "-", "-"];
  }
  const re = new RegExp(c.pattern, c.flags);
  if (c.arg2 !== undefined) re.lastIndex = c.arg2;
  switch (c.op) {
    case "exec": {
      const parts = [];
      for (let i = 0; i < calls; i++) parts.push(esc(serial(re.exec(c.text))));
      return [parts.join(";"), String(re.lastIndex), "-"];
    }
    case "test": {
      const parts = [];
      for (let i = 0; i < calls; i++) parts.push(re.test(c.text) ? "true" : "false");
      return [parts.join("/"), String(re.lastIndex), "-"];
    }
    case "match": {
      const m = c.text.match(re);
      const text = Array.isArray(m) && re.global ? m.join(",") : serial(m);
      return [esc(text), String(re.lastIndex), "-"];
    }
    case "match_str":
      return [esc(serial(c.text.match(c.pattern))), String(re.lastIndex), "-"];
    case "matchAll": {
      try {
        return [esc([...c.text.matchAll(re)].map(serial).join(";")), String(re.lastIndex), "-"];
      } catch (e) {
        return ["-", String(re.lastIndex), e.name];
      }
    }
    case "matchAll_str":
      return [esc([...c.text.matchAll(c.pattern)].map(serial).join(";")), String(re.lastIndex), "-"];
    case "search":
      return [String(c.text.search(re)), String(re.lastIndex), "-"];
    case "search_str":
      return [String(c.text.search(c.pattern)), String(re.lastIndex), "-"];
    case "split": {
      const limit = c.arg1 === undefined ? undefined : Number(c.arg1);
      return [esc(arrayText(c.text.split(re, limit))), String(re.lastIndex), "-"];
    }
    case "replace":
      return [esc(c.text.replace(re, c.arg1)), String(re.lastIndex), "-"];
    case "replaceAll": {
      try {
        return [esc(c.text.replaceAll(re, c.arg1)), String(re.lastIndex), "-"];
      } catch (e) {
        return ["-", String(re.lastIndex), e.name];
      }
    }
    case "replace_bang":
      return [esc(c.text.replace(re, (m) => `${m}!`)), String(re.lastIndex), "-"];
    case "replaceAll_bang":
      return [esc(c.text.replaceAll(re, (m) => `${m}!`)), String(re.lastIndex), "-"];
    case "replace_describe":
      return [esc(c.text.replace(re, (m, ...rest) => `${m}@${rest[rest.length - 2]}`)), String(re.lastIndex), "-"];
    case "replaceAll_group":
      return [esc(c.text.replaceAll(re, (m, g) => (g === undefined ? "nil" : `<${g}>`))), String(re.lastIndex), "-"];
    default:
      throw new Error(c.op);
  }
}

const lines = [
  "# RegExp object and String.prototype regex oracle, produced by",
  "# gen_builtin_cases.js under v22.23.5 (the pinned Node 22 LTS;",
  "# see ../../../test/js/README.md). The step-limit row names z8's",
  "# engine budget, not a Node answer.",
  "# op\tpattern\tflags\ttext\targ1\targ2\tcalls\texpect\tlast\terror",
];
for (const c of cases) {
  let expect, last, error;
  if (c.error) {
    expect = "-"; last = "-"; error = c.error;
  } else {
    [expect, last, error] = compute(c);
  }
  lines.push([
    c.op,
    esc(c.pattern),
    c.flags === "" ? "" : c.flags,
    esc(c.text === undefined ? "" : c.text),
    c.arg1 === undefined ? "-" : esc(c.arg1),
    c.arg2 === undefined ? "-" : String(c.arg2),
    c.calls === undefined ? "1" : String(c.calls),
    expect,
    last,
    error,
  ].join("\t"));
}
console.log(lines.join("\n"));
