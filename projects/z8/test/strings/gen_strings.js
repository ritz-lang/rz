#!/usr/bin/env node
// Writes cases.tsv, the JavaScript string oracle test_string.ritz checks its
// UTF-16 code-unit representation and operations against. Produced by the
// pinned Node 22 LTS (v22.23.5; the tarball and SHA-256 are in
// test/js/README.md). Run:
//
//     node gen_strings.js > cases.tsv
//
// Text is columns of UTF-16 code units in hex, not UTF-8: a lone surrogate has
// no UTF-8 encoding, and it is exactly what the representation must preserve.
// Columns: op, lhs, arg1, arg2, rhs, expected. lhs/rhs/expected are
// space-separated four-digit hex code units, empty for no units. For an op
// whose expected is a number it is decimal, with `NaN` for a non-number and
// `none` for a missing code unit. `utf8` rows put hex bytes in expected.

function unitsHex(s) {
  const parts = [];
  for (let i = 0; i < s.length; i += 1) {
    parts.push(s.charCodeAt(i).toString(16).toUpperCase().padStart(4, "0"));
  }
  return parts.join(" ");
}

function bytesHex(s) {
  return Array.from(Buffer.from(s, "utf8"), (b) =>
    b.toString(16).toUpperCase().padStart(2, "0")
  ).join(" ");
}

// A canonical array index: a canonical decimal string for an integer in
// [0, 2^32 - 2]. Mirrors ES2024 7.1.21 CanonicalNumericIndexString applied to
// the ArrayIndex definition in 6.1.7.
function isArrayIndex(s) {
  if (!/^(0|[1-9][0-9]*)$/.test(s)) return false;
  const n = Number(s);
  return n >= 0 && n < 2 ** 32 - 1 && String(n) === s;
}

const T = {
  empty: "",
  ascii: "abc",
  latin1: "héllo",
  latin2: "ÿÀ",
  boundary: "ÿĀ",
  astral: "a\u{1F600}b",
  clef: "\u{1D11E}",
  loneHigh: "\uD800",
  loneLow: "\uDC00",
  highAscii: "\uD800A",
  lowHigh: "\uDC00\uD800",
  pairStray: "a😀b\uD800c",
  pairs: "😀𐀀\uD800",
  name: "\uD800name",
  maxUnit: "￿",
  nul: "a\u0000b",
};

const rows = [];

function push(op, lhs, arg1, arg2, rhs, expected) {
  rows.push([op, unitsHex(lhs), `${arg1}`, `${arg2}`, unitsHex(rhs), expected]);
}

// length: the number of UTF-16 code units.
for (const s of Object.values(T)) {
  push("length", s, "", "", "", String(s.length));
}

// unit: s[i] as a code unit, or none past the end (and before the start).
// charCodeAt: the same index as a number, or NaN.
for (const s of Object.values(T)) {
  const at = new Set([-1, 0, 1, s.length - 1, s.length, s.length + 1]);
  for (const i of [...at].sort((a, b) => a - b)) {
    const inRange = i >= 0 && i < s.length;
    push("unit", s, i, "", "", inRange ? unitsHex(s[i]) : "none");
    push("charCodeAt", s, i, "", "", inRange ? String(s.charCodeAt(i)) : "NaN");
  }
}

const slices = [
  ["empty", [0, 0]],
  ["ascii", [0, 0], [0, 1], [1, 3], [0, 3], [1, 3], [-1, 3], [-2, -1], [-3, -1], [2, 1], [-10, 10], [8, 8]],
  ["latin1", [0, 2], [-2, 5], [2, 1]],
  ["astral", [0, 1], [1, 3], [1, 1], [0, 4], [-3, -1], [-4, 4]],
  ["loneHigh", [0, 1], [1, 1], [-1, 1], [-2, 1]],
  ["pairs", [0, 2], [2, 4], [1, 4], [-3, -1], [-1, 10]],
  ["pairStray", [1, 3], [3, 4], [4, 5], [-2, 10]],
];
for (const [name, ...pairs] of slices) {
  for (const [a, b] of pairs) {
    push("slice", T[name], a, b, "", unitsHex(T[name].slice(a, b)));
  }
}

const substrings = [
  ["ascii", [0, 0], [0, 1], [1, 3], [3, 1], [0, 3], [1, 3], [-2, 2], [2, -1], [10, 10], [-10, 10]],
  ["latin1", [0, 2], [4, 1], [-2, 5]],
  ["astral", [0, 1], [1, 3], [3, 1], [0, 4], [-3, 2]],
  ["loneHigh", [0, 1], [1, 0], [1, 1]],
  ["pairs", [0, 2], [2, 4], [4, 2], [1, 4]],
];
for (const [name, ...pairs] of substrings) {
  for (const [a, b] of pairs) {
    push("substring", T[name], a, b, "", unitsHex(T[name].substring(a, b)));
  }
}

const substrs = [
  ["ascii", [0, 0], [0, 1], [1, 2], [1, 3], [-1, 1], [-2, 2], [-2, 1], [2, -1], [2, 0], [2, 10], [10, 10], [-10, 10]],
  ["astral", [0, 2], [1, 2], [-2, 2], [-2, 1]],
  ["loneHigh", [0, 1], [-1, 1], [1, 1]],
];
for (const [name, ...pairs] of substrs) {
  for (const [a, b] of pairs) {
    push("substr", T[name], a, b, "", unitsHex(T[name].substr(a, b)));
  }
}

const concats = [
  ["ascii", "latin1"],
  ["latin1", "ascii"],
  ["astral", "ascii"],
  ["loneHigh", "loneLow"],
  ["empty", "ascii"],
  ["loneHigh", "ascii"],
  ["pairs", "loneHigh"],
  ["nul", "ascii"],
];
for (const [a, b] of concats) {
  push("concat", T[a], "", "", T[b], unitsHex(T[a] + T[b]));
}

// toString at the engine boundary: UTF-8, with an unpaired surrogate becoming
// U+FFFD exactly as V8's encoder writes it.
for (const s of Object.values(T)) {
  push("utf8", s, "", "", "", bytesHex(s));
}

// Property keys: a canonical index normalises to a number, the rest stays a
// string.
const indexTexts = [
  "", "0", "1", "10", "00", "01", "007", "4294967293", "4294967294",
  "4294967295", "4294967296", "-1", "-0", "1.0", "1e2", " 1", "1 ", "+1",
  "abc", "9007199254740991", "18446744073709551616",
];
for (const s of indexTexts) {
  push("arrayIndex", s, "", "", "", isArrayIndex(s) ? String(Number(s)) : "none");
}

process.stdout.write(
  "# JavaScript string operations, produced by gen_strings.js under\n" +
    "# v22.23.5 (the pinned Node 22 LTS; see test/js/README.md).\n" +
    "# op\tlhs\targ1\targ2\trhs\texpected\n"
);
for (const row of rows) process.stdout.write(row.join("\t") + "\n");
