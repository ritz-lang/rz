#!/usr/bin/env node
// Writes cases.tsv, the RegExp match oracle that test_regexp.ritz checks the
// engine against, and prints one line per case to stderr.
//
// The normal rows are what Node v22.23.5 (the pinned Node 22 LTS; see
// ../../../test/js/README.md) reports for `new RegExp(pattern, flags + "d")`
// and one exec. The `d` flag is added only to read capture indices; it does
// not change which text matches. Run from this directory:
//
//     node gen_cases.js > cases.tsv
//
// Columns: pattern, flags, input, match, captures, named, error.
//   match      the match index, or "-" for no match
//   captures   one start-end per group (0 is the whole match), "-" for an
//              unset group, comma separated
//   named      name=start-end (or name=-), comma separated, or "-"
//   error      "-" normally; "syntax" for a pattern JS rejects; the budget
//              rows name the engine error they prove ("step-limit" or
//              "stack-limit"), because they test z8's bound, not Node's.
// Text is escaped as \\, \t, \r, \n, \v, \f so every row stays one line.

function escapeField(value) {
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

const cases = [
  // literals and alternation
  { pattern: "abc", flags: "", input: "xxabcyy" },
  { pattern: "cat|dog", flags: "", input: "a dog here" },
  { pattern: "cat|dog", flags: "", input: "no pet" },
  { pattern: "a|", flags: "", input: "zzz" },
  { pattern: "", flags: "", input: "abc" },
  { pattern: "a{2,1}", flags: "", input: "aa", error: "syntax" },
  { pattern: "*a", flags: "", input: "a", error: "syntax" },

  // groups
  { pattern: "a(b)(c)?", flags: "", input: "xab" },
  { pattern: "(?<year>\\d{4})-(?<month>\\d{2})", flags: "", input: "on 2026-11" },
  { pattern: "(?:ab)+", flags: "", input: "xababx" },
  { pattern: "(a|b)+", flags: "", input: "abab" },
  { pattern: "(?:(a)|(b))+", flags: "", input: "ab" },
  { pattern: "(a*)*", flags: "", input: "aaa" },
  { pattern: "(a?){2}", flags: "", input: "" },

  // quantifiers, greedy and lazy
  { pattern: "a*", flags: "", input: "bbb" },
  { pattern: "ba+", flags: "", input: "xbaaay" },
  { pattern: "ba+?", flags: "", input: "xbaaay" },
  { pattern: "a{2,3}", flags: "", input: "aaaa" },
  { pattern: "a{2,}", flags: "", input: "aaa" },
  { pattern: "a{3}", flags: "", input: "xaa" },
  { pattern: "a{0,1}?b", flags: "", input: "ab" },
  { pattern: "(a+)(a+)", flags: "", input: "aaaa" },
  { pattern: "(a+?)(a+)", flags: "", input: "aaaa" },

  // classes
  { pattern: "[a-z]+", flags: "", input: "12abc3" },
  { pattern: "[^0-9]+", flags: "", input: "123abc456" },
  { pattern: "\\d+", flags: "", input: "ab123" },
  { pattern: "\\D+", flags: "", input: "12ab" },
  { pattern: "[\\w-]+", flags: "", input: "--a_b-" },
  { pattern: "[\\s]+", flags: "", input: "a \t b" },
  { pattern: "[\\n\\t]+", flags: "", input: "a\t\nb" },
  { pattern: "[]", flags: "", input: "abc" },
  { pattern: "[^]", flags: "", input: "abc" },
  { pattern: "[\\]]", flags: "", input: "a]b" },
  { pattern: "[-a]+", flags: "", input: "b-a" },
  { pattern: "[a-c-e]+", flags: "", input: "a-e" },
  { pattern: "\\.", flags: "", input: "a.b" },

  // anchors and dot
  { pattern: "^abc$", flags: "", input: "abc" },
  { pattern: "^abc$", flags: "", input: "xabc" },
  { pattern: "^abc$", flags: "m", input: "x\nabc\ny" },
  { pattern: "b$", flags: "m", input: "a\nb\nc" },
  { pattern: "b$", flags: "", input: "a\nb\nc" },
  { pattern: "a.b", flags: "", input: "a\nb" },
  { pattern: "a.b", flags: "s", input: "a\nb" },
  { pattern: "\\bword\\b", flags: "", input: "a word b" },
  { pattern: "a\\Bb", flags: "", input: "ab" },

  // back-references
  { pattern: "(ab)\\1", flags: "", input: "xxabab" },
  { pattern: "(ab)\\1", flags: "", input: "ab" },
  { pattern: "(a)?b\\1", flags: "", input: "b" },
  { pattern: "(?<x>ab)\\k<x>", flags: "", input: "abab" },
  { pattern: "(?<x>ab)\\k<x>", flags: "", input: "ab" },

  // lookaround
  { pattern: "a(?=b)", flags: "", input: "ab" },
  { pattern: "a(?=b)", flags: "", input: "ac" },
  { pattern: "a(?!b)", flags: "", input: "ac" },
  { pattern: "(?=(a))a", flags: "", input: "xa" },
  { pattern: "(?!(a))b", flags: "", input: "xb" },
  { pattern: "(?<=a)b", flags: "", input: "ab" },
  { pattern: "(?<=a)b", flags: "", input: "cb" },
  { pattern: "(?<!a)b", flags: "", input: "cb" },
  { pattern: "(?<=(a))b", flags: "", input: "ab" },
  { pattern: "(?<=ab)c", flags: "", input: "abc" },
  { pattern: "a(?=b", flags: "", input: "", error: "syntax" },
  { pattern: "(?<1a>x)", flags: "", input: "", error: "syntax" },
  { pattern: "(?<a>x)(?<a>y)", flags: "", input: "", error: "syntax" },
  { pattern: "(", flags: "", input: "", error: "syntax" },
  { pattern: "[", flags: "", input: "", error: "syntax" },
  { pattern: "\\", flags: "", input: "", error: "syntax" },

  // case folding and unicode code points
  { pattern: "abc", flags: "i", input: "xABC" },
  { pattern: "[a-z]+", flags: "i", input: "12ABC3" },
  { pattern: "\\u{1F600}", flags: "u", input: "x\u{1F600}" },
  { pattern: ".", flags: "u", input: "\u{1F600}x" },
  { pattern: ".", flags: "", input: "\u{1F600}x" },
  { pattern: "[a-z]+", flags: "u", input: "12abc3" },
  { pattern: "[😀]", flags: "u", input: "x😀" },
  { pattern: "é", flags: "u", input: "xé" },

  { pattern: "\\u{110000}", flags: "u", input: "", error: "syntax" },
  { pattern: "\\u{D800}", flags: "u", input: "" },
  { pattern: "\\u{000000003f}", flags: "u", input: "?" },
  { pattern: "\\q", flags: "u", input: "", error: "syntax" },
  { pattern: "[\\q]", flags: "u", input: "", error: "syntax" },
  { pattern: "[z-a]", flags: "", input: "", error: "syntax" },
  { pattern: "a**", flags: "", input: "", error: "syntax" },
  { pattern: "(?=a)*", flags: "u", input: "", error: "syntax" },
  { pattern: "]", flags: "u", input: "", error: "syntax" },
  { pattern: "}", flags: "u", input: "", error: "syntax" },

  // zero-width and empty iterations
  { pattern: "a{0}b", flags: "", input: "b" },
  { pattern: "(a){0}b", flags: "", input: "b" },

  // the engine's own bounds, not Node's answer
  { pattern: "(a+)+$", flags: "", input: "a".repeat(29) + "!", error: "step-limit" },
  { pattern: "(a|a)*$", flags: "", input: "a".repeat(12000), error: "stack-limit" }
];

function joinNamed(groups) {
  const entries = Object.entries(groups);
  if (entries.length === 0) return "-";
  return entries
    .map(([name, pair]) => (pair ? `${name}=${pair[0]}-${pair[1]}` : `${name}=-`))
    .join(",");
}

const lines = [
  "# RegExp match oracle, produced by gen_cases.js under v22.23.5",
  "# (the pinned Node 22 LTS; see ../../../test/js/README.md).",
  "# pattern	flags	input	match	captures	named	error"
];

for (const item of cases) {
  const base = [escapeField(item.pattern), escapeField(item.flags), escapeField(item.input)];
  if (item.error) {
    lines.push([...base, "-", "-", "-", item.error].join("\t"));
    if (item.error !== "syntax") console.error(`budget ${item.error}: ${item.pattern}`);
    continue;
  }
  let re;
  try {
    re = new RegExp(item.pattern, item.flags + "d");
  } catch (e) {
    lines.push([...base, "-", "-", "-", "syntax"].join("\t"));
    continue;
  }
  let m;
  try {
    m = re.exec(item.input);
  } catch (e) {
    // A failure here means the case needs the budget rows instead.
    throw new Error(`unexpected exec error for ${JSON.stringify(item.pattern)}: ${e}`);
  }
  if (m === null) {
    lines.push([...base, "-", "-", "-", "-"].join("\t"));
    continue;
  }
  const captures = m.indices
    .map((pair) => (pair ? `${pair[0]}-${pair[1]}` : "-"))
    .join(",");
  lines.push([...base, String(m.index), captures, joinNamed(m.indices.groups || {}), "-"].join("\t"));
  console.error(`ok ${item.pattern} ${item.flags} -> ${m.index}`);
}

process.stdout.write(lines.join("\n") + "\n");
