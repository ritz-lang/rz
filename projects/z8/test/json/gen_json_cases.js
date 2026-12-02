#!/usr/bin/env node
// gen_json_cases.js: the oracle for JSON.parse and JSON.stringify.
//
// Run under the pinned Node 22 LTS (v22.23.5; its archive SHA-256 is in
// test/js/README.md). Each case is evaluated by V8 and written as one
// tab-separated row: operation, input, reviver or replacer, space, expected
// value or text. A thrown error records the class z8 reports.
//
// Usage: node gen_json_cases.js > cases.tsv
//
// Value encoding (so the Ritz test builds the same value):
//
//   u / n / t / f      undefined, null, true, false
//   d:HHHH...          an f64 by its 16 hexadecimal bit-pattern digits
//   s:TEXT             a string, with \ \t \n \r \v \f , [ ] : { } = "
//                      escaped
//   a:[V,...]          an array
//   o:{K=V,...}        an object, keys in insertion order
//   fn / big / sym     a function, a BigInt, a symbol
//   tojson:V           an object whose toJSON returns V
//   cycle:object / cycle:array   a structure that contains itself
//
// An expected text column uses the same control escapes but no value tag;
// quotes and brackets stay literal there because the test decodes the whole
// column.

'use strict';

function numberBits(n) {
  const f = new Float64Array([n]);
  const u = new BigUint64Array(f.buffer);
  return u[0].toString(16).padStart(16, '0');
}

function escapeDsl(s) {
  let out = '';
  for (const ch of s) {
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
    else if (ch === '{') out += '\\{';
    else if (ch === '}') out += '\\}';
    else if (ch === '=') out += '\\=';
    else if (ch === '"') out += '\\"';
    else out += ch;
  }
  return out;
}

function escapeText(s) {
  let out = '';
  for (const ch of s) {
    if (ch === '\\') out += '\\\\';
    else if (ch === '\t') out += '\\t';
    else if (ch === '\n') out += '\\n';
    else if (ch === '\r') out += '\\r';
    else if (ch === '\v') out += '\\v';
    else if (ch === '\f') out += '\\f';
    else out += ch;
  }
  return out;
}

function encode(v) {
  if (v === undefined) return 'u';
  if (v === null) return 'n';
  if (typeof v === 'boolean') return v ? 't' : 'f';
  if (typeof v === 'number') return 'd:' + numberBits(v);
  if (typeof v === 'bigint') return 'big:' + v.toString();
  if (typeof v === 'symbol') return 'sym';
  if (typeof v === 'function') return 'fn';
  if (typeof v === 'string') return 's:' + escapeDsl(v);
  if (Array.isArray(v)) return 'a:[' + v.map(encode).join(',') + ']';
  if (typeof v === 'object') {
    const keys = Object.keys(v);
    if (keys.includes('toJSON') && typeof v.toJSON === 'function') {
      return 'tojson:' + encode(v.toJSON(''));
    }
    return 'o:{' + keys.map((k) => escapeDsl(k) + '=' + encode(v[k])).join(',') + '}';
  }
  throw new Error(`cannot encode a value of type ${typeof v}`);
}

function guarded(fn) {
  try {
    return { value: fn() };
  } catch (e) {
    return { error: e && e.name ? e.name : 'Error' };
  }
}

const rows = [];

// --- parse ---------------------------------------------------------------
const parseCases = [
  'null', 'true', 'false', '0', '-0', '1e21', '1e-7', '9007199254740992',
  '"hi"', '"a\\n\\u0041"', '"\\uD834\\uDD1E"', '[1,2]', '{"a":1}',
  '{"a":1,"a":2}', '{"__proto__":1}', '{"b":2,"a":1}',
  '[true,false,null,"x"]', '{ "a" : [ 1 ] }',
  '01', '+1', '.1', '1.', '[1,]', '{}{}', 'tru', '"\\x"', 'NaN', '[1 2]',
];
for (const text of parseCases) {
  const result = guarded(() => JSON.parse(text));
  rows.push(['parse', text, '-', '-',
    result.error ? `throw:${result.error}` : encode(result.value)]);
}

// --- parse with a reviver ----------------------------------------------
const reviverCases = [
  ['{"a":1,"b":2}', 'double', (k, v) => (typeof v === 'number' ? v * 2 : v)],
  ['{"a":1,"b":2}', 'drop:b', (k, v) => (k === 'b' ? undefined : v)],
  ['[1,2]', 'double', (k, v) => (typeof v === 'number' ? v * 2 : v)],
  ['"hi"', 'upper', (k, v) => (typeof v === 'string' ? v.toUpperCase() : v)],
  ['{"a":1}', 'root:s:42', (k, v) => (k === '' ? '42' : v)],
  ['{"a":1}', 'identity', (k, v) => v],
];
for (const [text, arg, reviver] of reviverCases) {
  const result = guarded(() => JSON.parse(text, reviver));
  rows.push(['parse-reviver', text, arg, '-',
    result.error ? `throw:${result.error}` : encode(result.value)]);
}

// --- stringify ----------------------------------------------------------
const upper = (k, v) => (typeof v === 'string' ? v.toUpperCase() : v);

function replacerName(replacer) {
  if (replacer === undefined) return '-';
  if (Array.isArray(replacer)) return 'keys:' + replacer.join(',');
  return 'upper';
}

function spaceName(space) {
  if (space === undefined) return '-';
  return typeof space === 'number' ? `num:${space}` : `str:${space}`;
}

function stringifyCase(input, make, replacer, space) {
  const result = guarded(() => JSON.stringify(make(), replacer, space));
  const expect = result.error
    ? `throw:${result.error}`
    : result.value === undefined ? 'undefined' : escapeText(result.value);
  rows.push(['stringify', input, replacerName(replacer), spaceName(space), expect]);
}

function value(make) {
  return encode(make());
}

stringifyCase(value(() => 'hello'), () => 'hello');
stringifyCase(value(() => 1e21), () => 1e21);
stringifyCase(value(() => -0), () => -0);
stringifyCase(value(() => 1e-7), () => 1e-7);
stringifyCase(value(() => NaN), () => NaN);
stringifyCase(value(() => Infinity), () => Infinity);
stringifyCase(value(() => -Infinity), () => -Infinity);
stringifyCase(value(() => true), () => true);
stringifyCase(value(() => null), () => null);
stringifyCase(value(() => undefined), () => undefined);
stringifyCase(value(() => function named() {}), () => function named() {});
stringifyCase(value(() => [1, undefined, 'x']), () => [1, undefined, 'x']);
stringifyCase(value(() => ({ a: 1, b: undefined, c: 2 })), () => ({ a: 1, b: undefined, c: 2 }));
stringifyCase(value(() => ({ b: 1, a: 2 })), () => ({ b: 1, a: 2 }));
stringifyCase(value(() => ({ a: 1, b: 2 })), () => ({ a: 1, b: 2 }), ['a']);
stringifyCase(value(() => ({ a: 'x', b: 'y' })), () => ({ a: 'x', b: 'y' }), upper);
stringifyCase(value(() => [1, 2]), () => [1, 2], undefined, 2);
stringifyCase(value(() => ({ a: { b: 1 } })), () => ({ a: { b: 1 } }), undefined, 0);
stringifyCase(value(() => ({ a: { toJSON() { return 'hi'; } } })),
  () => ({ a: { toJSON() { return 'hi'; } } }));
stringifyCase('cycle:object', () => {
  const o = {};
  o.self = o;
  return o;
});
stringifyCase('cycle:array', () => {
  const a = [];
  a.push(a);
  return a;
});
stringifyCase(value(() => 1n), () => 1n);
stringifyCase(value(() => Symbol('s')), () => Symbol('s'));
stringifyCase(value(() => '\u{1D11E}'), () => '\u{1D11E}');
stringifyCase(value(() => ['a', 'b']), () => ['a', 'b'], undefined, '--');

const header = [
  '# Generated by gen_json_cases.js under Node v' + process.version.slice(1) +
    ' (the pinned Node 22',
  '# LTS). Do not edit by hand.',
  '# op\tinput\targ\tspace\texpect',
];
process.stdout.write(header.concat(rows.map((r) => r.join('\t'))).join('\n') + '\n');
