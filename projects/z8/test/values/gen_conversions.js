#!/usr/bin/env node
// Writes conversions.tsv, the JavaScript primitive conversion oracle that
// test_value.ritz checks ToBoolean/ToNumber/ToString against. The committed
// file was produced by the pinned Node 22 LTS (v22.23.5; the tarball and its
// SHA-256 are recorded in test/js/README.md). Run:
//
//     node gen_conversions.js > conversions.tsv
//
// Columns: kind, input, Boolean(v), Number(v), String(v). input is the
// literal that builds v (empty for undefined and null) and is escaped as
// \\, \t, \r, \n, \v, \f so a row stays one line.

const rows = [
  ["undefined", undefined],
  ["null", null],
  ["boolean", true],
  ["boolean", false],
  ["number", 0],
  ["number", -0],
  ["number", 42],
  ["number", -42],
  ["number", 1],
  ["number", -1],
  ["number", 0.1],
  ["number", -0.1],
  ["number", 1.5],
  ["number", 1000000],
  ["number", 1e20],
  ["number", 1e21],
  ["number", 1e-6],
  ["number", 1e-7],
  ["number", 123456789.12345678],
  ["number", Number.MAX_SAFE_INTEGER],
  ["number", Number.MAX_SAFE_INTEGER + 1],
  ["number", Number.MAX_VALUE],
  ["number", Number.MIN_VALUE],
  ["number", Number.EPSILON],
  ["number", NaN],
  ["number", Infinity],
  ["number", -Infinity],
  ["string", ""],
  ["string", " "],
  ["string", "  \t\n\r\v\f "],
  ["string", "42"],
  ["string", " 42 "],
  ["string", "-42"],
  ["string", "+42"],
  ["string", "0"],
  ["string", "-0"],
  ["string", "+0"],
  ["string", "00"],
  ["string", ".5"],
  ["string", "5."],
  ["string", "1e3"],
  ["string", "1E+3"],
  ["string", "1e"],
  ["string", "1e+"],
  ["string", "."],
  ["string", "+"],
  ["string", "-"],
  ["string", "abc"],
  ["string", "1_000"],
  ["string", "Infinity"],
  ["string", "+Infinity"],
  ["string", "-Infinity"],
  ["string", "infinity"],
  ["string", "INFINITY"],
  ["string", "NaN"],
  ["string", "nan"],
  ["string", "inf"],
  ["string", "0x10"],
  ["string", "0X1f"],
  ["string", "0b101"],
  ["string", "0B11"],
  ["string", "0o17"],
  ["string", "0O10"],
  ["string", "0x"],
  ["string", "0x1g"],
  ["string", "0b2"],
  ["string", "0o8"],
  ["string", "-0x10"],
  ["string", "+0x10"],
  ["string", "0x1FFFFFFFFFFFFFFFF"],
  ["string", "0x" + "f".repeat(30)],
  ["string", "0x20000000000000"],
  ["string", "0x20000000000001"],
  ["string", "0x20000000000003"],
  ["string", "0x10000000000000000"],
  ["string", "0x10000000000000001"],
  ["string", "0x10000000000000c00"],
  ["string", "0x10000000000000880"],
  ["string", "0x1" + "0".repeat(300)],
  ["string", "0x" + "f".repeat(300)],
  ["string", "0b" + "1".repeat(70)],
  ["string", "123456789012345678901234567890"],
];

function escapeField(s) {
  return s
    .replace(/\\/g, "\\\\")
    .replace(/\t/g, "\\t")
    .replace(/\r/g, "\\r")
    .replace(/\n/g, "\\n")
    .replace(/\v/g, "\\v")
    .replace(/\f/g, "\\f");
}

// The text that rebuilds the same f64: String() is shortest round-trip, and
// -0 is spelled out because String(-0) is "0".
function numberText(v) {
  if (Number.isNaN(v)) return "NaN";
  if (v === Infinity) return "Infinity";
  if (v === -Infinity) return "-Infinity";
  if (Object.is(v, -0)) return "-0";
  return String(v);
}

function inputText(v) {
  if (typeof v === "number") return numberText(v);
  if (typeof v === "string") return escapeField(v);
  if (typeof v === "boolean") return v ? "true" : "false";
  return "";
}

console.log("# JavaScript primitive conversions, produced by gen_conversions.js");
console.log("# under " + process.version + " (the pinned Node 22 LTS; see test/js/README.md).");
console.log("# kind\tinput\tBoolean(v)\tNumber(v)\tString(v)");
for (const [kind, v] of rows) {
  console.log(
    [kind, inputText(v), String(Boolean(v)), numberText(Number(v)), escapeField(String(v))].join("\t")
  );
}
