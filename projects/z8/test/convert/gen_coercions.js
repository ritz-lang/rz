#!/usr/bin/env node
// gen_coercions.js: the oracle for the abstract operations in lib/convert.ritz.
//
// Run under the pinned Node 22 LTS (v22.23.5; its archive SHA-256 is in
// test/js/README.md). Each row names an operation and its operands as
// JavaScript source; the expectation is what V8 answers. A run that throws
// is recorded as `throw` (the TypeError the spec raises).
//
// Usage: node gen_coercions.js > coercions.tsv
//
// Value encoding in a column (so the Ritz test can build the same value):
//
//   u            undefined
//   n            null
//   t / f        true / false
//   d:HHHH...    an f64 by its 16-bit-pattern hex bits (NaN and -0 exact)
//   b:DECIMAL    a BigInt
//   s:TEXT       a string, ASCII printable; `\\`, `\t`, `\n`, `\r`, `\v`,
//                `\f`, `\,`, `\[`, `\]` and `\:` are escaped
//   a:[V,...]    an array of values
//
// A row is `op \t a \t b \t expected`; `b` is `-` for the unary operations.

'use strict';

const UNARY = new Set(['toboolean', 'tonumber', 'tostring']);

function numberBits(n) {
  const f = new Float64Array([n]);
  const u = new BigUint64Array(f.buffer);
  return u[0].toString(16).padStart(16, '0');
}

function escapeString(s) {
  let out = '';
  for (const ch of s) {
    const c = ch.codePointAt(0);
    if (ch === '\\') out += '\\\\';
    else if (ch === '\t') out += '\\t';
    else if (ch === '\n') out += '\\n';
    else if (ch === '\r') out += '\\r';
    else if (ch === '\v') out += '\\v';
    else if (ch === '\f') out += '\\f';
    else if (ch === ',') out += '\\,';
    else if (ch === '[') out += '\\[';
    else if (ch === ']') out += '\\]';
    else if (ch === ':') out += '\\:';
    else if (c < 0x20 || c > 0x7e) {
      throw new Error(`fixture strings are ASCII printable: ${JSON.stringify(s)}`);
    } else out += ch;
  }
  return out;
}

function encode(v) {
  if (v === undefined) return 'u';
  if (v === null) return 'n';
  if (typeof v === 'boolean') return v ? 't' : 'f';
  if (typeof v === 'number') return 'd:' + numberBits(v);
  if (typeof v === 'bigint') return 'b:' + v.toString();
  if (typeof v === 'string') return 's:' + escapeString(v);
  if (Array.isArray(v)) return 'a:[' + v.map(encode).join(',') + ']';
  throw new Error(`cannot encode value of type ${typeof v}`);
}

// The value an expression names. Operands are evaluated fresh, so two
// syntactically equal arrays in one row are two objects, as in the test.
function operand(src) {
  return (0, eval)(src);
}

const CASES = [];
function unary(op, src) {
  CASES.push([op, src, '-']);
}
function binary(op, a, b) {
  CASES.push([op, a, b]);
}

// --- ToBoolean / ToNumber / ToString over primitives and arrays ------------
const PRIMITIVE_INPUTS = [
  'undefined', 'null', 'true', 'false',
  '0', '-0', '1', '-1', '1.5', 'NaN', 'Infinity', '-Infinity',
  '2 ** 53', '1e21', '0.1', '5e-324',
  "''", "' '", "'\\t'", "'0'", "'-0'", "'1'", "' 42 '", "'-7'",
  "'0x10'", "'0b101'", "'0o17'", "'1e3'", "'Infinity'", "'-Infinity'",
  "'NaN'", "'foo'", "'true'",
  '0n', '1n', '-1n', '9007199254740993n', '123456789012345678901234567890n',
];
const ARRAY_INPUTS = [
  '[]', '[1, 2]', '[null]', '[undefined]', "['']", "['42']", '[5]',
  '[[1], [2]]', '[true]', "['x']", '[1, [2, 3]]', '[-0]',
];
const INPUTS = PRIMITIVE_INPUTS.concat(ARRAY_INPUTS);

for (const src of INPUTS) unary('toboolean', src);
for (const src of INPUTS) unary('tonumber', src);
for (const src of INPUTS) unary('tostring', src);

// --- equality, relational comparison and addition -------------------------
const PAIRS = [
  // loose and strict: same type, coercion, nullish and objects
  ['1', "'1'"],
  ['0', "''"],
  ['0', "'0'"],
  ['-0', "'0'"],
  ['NaN', 'NaN'],
  ['null', 'undefined'],
  ['null', '0'],
  ['undefined', '0'],
  ['true', '1'],
  ['false', '0'],
  ['true', "'1'"],
  ["'foo'", "'foo'"],
  ["'foo'", "'bar'"],
  ['[]', "''"],
  ['[0]', '0'],
  ['[1, 2]', "'1,2'"],
  ["['']", '0'],
  ['[1]', '[1]'],
  ['0n', 'false'],
  ['1n', '1'],
  ["1n", "'1'"],
  ["1n", "'1.0'"],
  ['1n', '1n'],
  ['1n', '2'],
  ['1n', '1.5'],
  ['2n', '[2]'],
  // relational
  ['1', '2'],
  ['2', '1'],
  ['1', '1'],
  ["'10'", "'9'"],
  ["'a'", "'b'"],
  ["'2'", '10'],
  ['10', "'2'"],
  ['NaN', '1'],
  ['1', 'NaN'],
  ['null', '0'],
  ['undefined', '0'],
  ['true', '1'],
  ['[2]', '3'],
  ['[1, 2]', '[1, 3]'],
  ['1n', '2'],
  ['2n', '1'],
  ["1n", "'2'"],
  ["'2'", '1n'],
  ['1n', '1.5'],
  ['-1n', '-1'],
  ['0n', '0.5'],
  ['0n', '-0.5'],
  ['1n', '1'],
  // addition
  ['1', '2'],
  ['1', "'2'"],
  ["'1'", '2'],
  ["'a'", "'b'"],
  ["''", '1'],
  ['null', '1'],
  ['undefined', '1'],
  ['true', 'true'],
  ['[]', '[]'],
  ['[]', '1'],
  ['[1, 2]', '3'],
  ['[1]', '[2]'],
  ['1n', '2n'],
  ['1n', '1'],
  ['1', '1n'],
  ["'a'", 'null'],
  ['true', "'x'"],
];

for (const [a, b] of PAIRS) {
  binary('loose', a, b);
  binary('strict', a, b);
  binary('lt', a, b);
  binary('le', a, b);
  binary('gt', a, b);
  binary('ge', a, b);
  binary('add', a, b);
}

const THROWN = Symbol('thrown');

function evaluate(op, a, b) {
  try {
    const x = operand(a);
    switch (op) {
      case 'toboolean': return Boolean(x);
      case 'tonumber': return +x; // ToNumber: unary plus, so BigInt and Symbol throw
      case 'tostring': return '' + x; // ToString: Add with a string short-circuits to it
      case 'loose': return x == operand(b);
      case 'strict': return x === operand(b);
      case 'lt': return x < operand(b);
      case 'le': return x <= operand(b);
      case 'gt': return x > operand(b);
      case 'ge': return x >= operand(b);
      case 'add': return x + operand(b);
      default: throw new Error(`unknown op ${op}`);
    }
  } catch (error) {
    if (error instanceof TypeError) return THROWN;
    throw error;
  }
}

const lines = [];
lines.push('# Generated by gen_coercions.js under Node v' + process.version.slice(1) +
           ' (the pinned Node 22 LTS). Do not edit by hand.');
lines.push('# op\ta\tb\texpected');
for (const [op, a, b] of CASES) {
  const a_encoded = encode(operand(a));
  const b_encoded = b === '-' ? '-' : encode(operand(b));
  const result = evaluate(op, a, b);
  const expected = result === THROWN ? 'throw' : encode(result);
  lines.push(`${op}\t${a_encoded}\t${b_encoded}\t${expected}`);
}
process.stdout.write(lines.join('\n') + '\n');
