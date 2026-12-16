# z8 against test262: the ES5-era baseline

This file holds the measured test262 pass rates behind ZM2's bar
([DESIGN.md](DESIGN.md) §9.3: ES5-era directories at 90% or more, with no
crash and no timeout). It names the directories that make up that bar and
records each run. A rate in this file comes from a run, never an estimate.

## The ES5-era directories

These are test262's directories for the ES5 built-ins and the core language.
test262 sorts by subject, not by edition, so each directory also holds
tests for later features (`features:` in the frontmatter). The bar counts
every test the runner does not skip. The "no `features:`" column counts
the tests that need no later feature: what an engine with only ES5 can pass.

- `built-ins/`: `Object`, `Array`, `String`, `Number`, `Boolean`,
  `Function`, `Error`, `NativeErrors`, `JSON`, `Math`, `Date`, `RegExp`,
  `global`, `eval`, `parseInt`, `parseFloat`, `isNaN`, `isFinite`,
  `decodeURI`, `decodeURIComponent`, `encodeURI`, `encodeURIComponent`,
  `undefined`, `NaN`, `Infinity`
- `language/`: `expressions`, `statements`, `types`, `function-code`,
  `global-code`, `eval-code`, `arguments-object`, `asi`, `comments`,
  `directive-prologue`, `identifiers`, `identifier-resolution`, `keywords`,
  `future-reserved-words`, `reserved-words`, `line-terminators`, `literals`,
  `punctuators`, `source-text`, `white-space`

To repeat a run, build z8 and fetch the pin (README.md), then run each
directory:

    projects/z8/build/debug/z8 --test262 --engine projects/z8/build/debug/z8 \
        --dir built-ins/Boolean --jobs 32 --quiet --json boolean.json

## ZM3: TDZ and destructuring (#6517), run 2026-12-16

Run from the branch `ritz-task-6517` on base `3ceb9cc74`, test262 pin
`0b1abd5e`, `--jobs 4`, the default timeout and memory cap, the debug build.
ZM3's first card's bar is 80% of `language/statements/let`,
`language/statements/const` and the destructuring-assignment directories.

**554 of the 652 tests in those directories pass (85.0%; 171 before).**
Across all of `language/`, 12664 of 22985 pass (8980 before), and no test
that passed before fails.

| Directory | Tests | Before | Pass | Rate |
|---|---:|---:|---:|---:|
| `language/statements/let` | 145 | 50 | 134 | 92.4% |
| `language/statements/const` | 136 | 43 | 127 | 93.4% |
| `language/expressions/assignment/dstr` | 368 | 78 | 292 | 79.3% |
| `language/expressions/assignment/destructuring` | 3 | 0 | 1 | 33.3% |
| `language/expressions` (all) | 10705 | 4085 | 5794 | 54.3% |
| `language/statements` (all) | 9132 | 2522 | 4476 | 49.2% |
| `language/destructuring` | 17 | 0 | 15 | 88.2% |

What changed: array and object patterns in `var`/`let`/`const`, parameters
(arrows included), for-in/for-of heads, catch clauses and assignment, with
defaults, holes and rest elements; the iterator protocol a pattern reads
(arrays and strings by index, generator objects through `next`, closed
with `return` when the pattern stops early or throws); object rest that
leaves the named keys out; anonymous functions and classes named by the
binding they initialize; computed keys `[k]` that read `k`; object spread.

What is left in these directories: 79 tests build iterables with
`Symbol.iterator`, which arrives with the iterators card; 13 read `yield` as
a name in sloppy code, which the parser takes as a `yield` expression.

## `language/statements`: derived constructors, run 2026-12-16

Run from the branch `ritz-task-6509` on base `47d008bcb`, test262 pin
`0b1abd5e`, `--jobs 4`, the debug build.

**1311 of the 1430 feature-free tests in `language/statements` pass
(91.7%), up from 1245 (87.1%) on the base; 2589 of all 9132 tests run
pass.** No test that passed on the base fails, here or in
`language/expressions`, `language/arguments-object`, `language/eval-code`,
`language/function-code`, `built-ins/Object`, `built-ins/Array`,
`built-ins/Function`, `built-ins/Error` or `built-ins/NativeErrors`.

What changed: a derived class's constructor starts with `this` unbound;
`super(...)` constructs the parent for the derived constructor's new.target
and binds the result once; the constructor's result is an object, or `this`
for undefined, else a TypeError; calling a class constructor without `new`
is a TypeError; builtin constructors honour new.target, so `class E extends
Error` and `extends Array` make instances of the subclass; `extends null`;
`super.x` in accessors, constructors and arrows.

The largest remaining causes among the feature-free failures: async tests
that need a job queue (19), early errors the validator does not report (8
negative tests that run), ES2015 syntax the parser refuses (9 "unexpected
token"), and builtins z8 does not have (`Symbol`, `Map`, `Set`, `Promise`,
typed arrays).

## Global code: z8 at ritz-task-6515 (#6515), run 2026-12-16

Run on base `47d008bcb`, test262 pin `0b1abd5e`, `--jobs 4`, the debug
build, for the four directories of strict mode, eval and function code.
Each holds ZM2's bar among its tests that need no later feature:

| Directory | Tests | No `features:` | of them pass | Pass | Fail | Rate |
|---|---:|---:|---:|---:|---:|---:|
| `language/function-code` | 217 | 217 | 209 | 209 | 8 | 96.3% |
| `language/global-code` | 43 | 32 | 31 | 41 | 2 | 95.3% |
| `language/eval-code` | 347 | 208 | 206 | 246 | 101 | 70.9% |
| `language/directive-prologue` | 62 | 62 | 62 | 62 | 0 | 100.0% |

What changed: a script's `let`, `const` and `class` live in the global
declarative record, which later scripts share, and every script runs
GlobalDeclarationInstantiation before any of it does (its collisions are a
SyntaxError, a global object that refuses a binding a TypeError); the
runner's tests get `$262.evalScript`. global-code went from 16 to 31 of its
32 feature-free tests. The one left, `yield-non-strict.js`, is `yield` as a
sloppy identifier, which the parser refuses. No test that passed on the base
fails in `language/{statements,expressions,block-scope,arguments-object,
identifier-resolution}` or `built-ins/{eval,global,Function}`.

## The small directories at ritz-task-6516 (#6516), run 2026-12-16

Run from the branch `ritz-task-6516` on base `47d008bcb`, test262 pin
`0b1abd5e`, `--jobs 4`, the debug build. Mapped `arguments` objects (a
sloppy function's parameters and its `arguments` indices are one value until
a delete, an accessor or a read-only define unmaps an index) and the
%ThrowTypeError% `callee` of an unmapped one take `language/arguments-object`
from 96 to 123 of its 124 feature-free tests; the one left destructures its
parameters. Against the base, across the directories below plus
`built-ins/Object`, `built-ins/Array`, `built-ins/Function`,
`language/expressions`, `language/statements`, `language/function-code`,
`language/eval-code` and `language/global-code`, 36 more tests pass and none
that passed fails.

| Directory | No `features:` | of them pass | Rate |
|---|---:|---:|---:|
| `built-ins/Number` | 277 | 268 | 96.8% |
| `built-ins/JSON` | 107 | 107 | 100.0% |
| `built-ins/NativeErrors` | 79 | 79 | 100.0% |
| `built-ins/Error` | 34 | 33 | 97.1% |
| `built-ins/Boolean` | 46 | 46 | 100.0% |
| `built-ins/global` | 27 | 27 | 100.0% |
| `built-ins/Infinity`, `NaN`, `undefined` | 20 | 20 | 100.0% |
| `language/arguments-object` | 124 | 123 | 99.2% |
| `language/identifiers` | 197 | 197 | 100.0% |
| `language/literals` | 262 | 257 | 98.1% |
| `language/line-terminators` | 41 | 41 | 100.0% |
| `language/reserved-words` | 27 | 27 | 100.0% |
| `language/types` | 109 | 109 | 100.0% |
| `language/comments` | 20 | 20 | 100.0% |
| `language/white-space` | 65 | 65 | 100.0% |

## ZM2: z8 at ritz-task-6502 (#6502), run 2026-12-16

Run from the branch `ritz-task-6502` on base `804af2192`, test262 pin
`0b1abd5e`, `--jobs 40`, the default 10 s timeout and 1 GiB cap, the debug
build.

**14063 of the 14826 tests that need no later feature pass (94.9%): ZM2's
bar (90%) is met.** Of all 33857 tests run, 18035 pass (53.3%). No test
crashes. Two time out: `decodeURI/S15.1.3.1_A2.5_T1.js` and
`decodeURIComponent/S15.1.3.2_A2.5_T1.js` each loop about a million times
building strings, which the debug build does not finish in 10 s. Against the
2026-12-08 baseline no feature-free test that passed fails; 17 tests with
`features:` that passed only by accident (a missing method threw the
TypeError the test expected) now reach the feature they test (`Symbol`,
class fields, destructuring) and fail.

What changed: array elements and an array's `length` carry attributes;
wrapper objects; strict mode reaches every function; scripts declare their
`var`s on the global object and keep a completion value; direct `eval`;
`with` objects reach closures; `Function.prototype.bind` and the `Function`
constructor; the ES5 Array, String, Number, Date, RegExp, JSON and Object
methods and the global functions, each running user code through the
machine; the early errors and syntax test262 checks most; property-name
interning by hash rather than a scan.

The largest remaining causes among the feature-free tests, by count: ES2015
syntax inside feature-free directories (tagged templates, `super[x]`,
destructuring parameters: about 65 "unexpected token"); async tests that need
a job queue (46); mapped `arguments` objects that do not track their
parameters (about 25); assignment-order and reference subtleties in
`language/expressions` (`scope.x` after a `with`-scope delete, 30 "expected a
TypeError but got a Test262Error"); defining an array `length` from an object
value (24 RangeError).

| Directory | Tests | No `features:` | of them pass | Skip | Pass | Fail | Crash | Timeout | Rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `built-ins/Object` | 3402 | 3076 | 2949 | 1 | 2985 | 416 | 0 | 0 | 87.8% |
| `built-ins/Array` | 3003 | 2470 | 2401 | 0 | 2455 | 548 | 0 | 0 | 81.8% |
| `built-ins/String` | 1182 | 896 | 883 | 0 | 1021 | 161 | 0 | 0 | 86.4% |
| `built-ins/Number` | 335 | 277 | 268 | 0 | 314 | 21 | 0 | 0 | 93.7% |
| `built-ins/Boolean` | 51 | 46 | 46 | 0 | 48 | 3 | 0 | 0 | 94.1% |
| `built-ins/Function` | 507 | 412 | 379 | 0 | 408 | 99 | 0 | 0 | 80.5% |
| `built-ins/Error` | 41 | 34 | 33 | 0 | 34 | 7 | 0 | 0 | 82.9% |
| `built-ins/NativeErrors` | 117 | 79 | 79 | 0 | 79 | 38 | 0 | 0 | 67.5% |
| `built-ins/JSON` | 144 | 107 | 107 | 0 | 118 | 26 | 0 | 0 | 81.9% |
| `built-ins/Math` | 311 | 275 | 272 | 0 | 307 | 4 | 0 | 0 | 98.7% |
| `built-ins/Date` | 770 | 660 | 660 | 0 | 707 | 63 | 0 | 0 | 91.8% |
| `built-ins/RegExp` | 1833 | 580 | 574 | 138 | 811 | 884 | 0 | 0 | 47.8% |
| `built-ins/global` | 29 | 27 | 27 | 0 | 29 | 0 | 0 | 0 | 100.0% |
| `built-ins/eval` | 10 | 8 | 8 | 0 | 10 | 0 | 0 | 0 | 100.0% |
| `built-ins/parseInt` | 60 | 58 | 58 | 0 | 60 | 0 | 0 | 0 | 100.0% |
| `built-ins/parseFloat` | 59 | 42 | 42 | 0 | 59 | 0 | 0 | 0 | 100.0% |
| `built-ins/isNaN` | 17 | 9 | 9 | 0 | 10 | 7 | 0 | 0 | 58.8% |
| `built-ins/isFinite` | 17 | 9 | 9 | 0 | 10 | 7 | 0 | 0 | 58.8% |
| `built-ins/decodeURI` | 55 | 54 | 53 | 0 | 54 | 0 | 0 | 1 | 98.2% |
| `built-ins/decodeURIComponent` | 55 | 54 | 53 | 0 | 54 | 0 | 0 | 1 | 98.2% |
| `built-ins/encodeURI` | 31 | 30 | 30 | 0 | 31 | 0 | 0 | 0 | 100.0% |
| `built-ins/encodeURIComponent` | 31 | 30 | 30 | 0 | 31 | 0 | 0 | 0 | 100.0% |
| `built-ins/undefined` | 8 | 8 | 8 | 0 | 8 | 0 | 0 | 0 | 100.0% |
| `built-ins/NaN` | 6 | 6 | 6 | 0 | 6 | 0 | 0 | 0 | 100.0% |
| `built-ins/Infinity` | 6 | 6 | 6 | 0 | 6 | 0 | 0 | 0 | 100.0% |
| `language/expressions` | 10705 | 2573 | 2318 | 27 | 4085 | 6593 | 0 | 0 | 38.3% |
| `language/statements` | 9132 | 1430 | 1245 | 33 | 2522 | 6577 | 0 | 0 | 27.7% |
| `language/types` | 113 | 109 | 109 | 0 | 109 | 4 | 0 | 0 | 96.5% |
| `language/function-code` | 217 | 217 | 209 | 0 | 209 | 8 | 0 | 0 | 96.3% |
| `language/global-code` | 43 | 32 | 16 | 0 | 26 | 17 | 0 | 0 | 60.5% |
| `language/eval-code` | 347 | 208 | 206 | 0 | 244 | 103 | 0 | 0 | 70.3% |
| `language/arguments-object` | 263 | 124 | 96 | 0 | 131 | 132 | 0 | 0 | 49.8% |
| `language/asi` | 102 | 102 | 102 | 0 | 102 | 0 | 0 | 0 | 100.0% |
| `language/comments` | 52 | 20 | 20 | 0 | 42 | 10 | 0 | 0 | 80.8% |
| `language/directive-prologue` | 62 | 62 | 62 | 0 | 62 | 0 | 0 | 0 | 100.0% |
| `language/identifiers` | 248 | 197 | 197 | 0 | 198 | 50 | 0 | 0 | 79.8% |
| `language/identifier-resolution` | 14 | 12 | 11 | 0 | 12 | 2 | 0 | 0 | 85.7% |
| `language/keywords` | 25 | 25 | 25 | 0 | 25 | 0 | 0 | 0 | 100.0% |
| `language/future-reserved-words` | 55 | 55 | 55 | 0 | 55 | 0 | 0 | 0 | 100.0% |
| `language/reserved-words` | 27 | 27 | 27 | 0 | 27 | 0 | 0 | 0 | 100.0% |
| `language/line-terminators` | 41 | 41 | 41 | 0 | 41 | 0 | 0 | 0 | 100.0% |
| `language/literals` | 534 | 262 | 257 | 83 | 411 | 40 | 0 | 0 | 91.1% |
| `language/punctuators` | 11 | 11 | 11 | 0 | 11 | 0 | 0 | 0 | 100.0% |
| `language/source-text` | 1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | 100.0% |
| `language/white-space` | 67 | 65 | 65 | 0 | 67 | 0 | 0 | 0 | 100.0% |
| **Total** | **34139** | **14826** | **14063** | **282** | **18035** | **15820** | **0** | **2** | **53.3%** |


## Baseline: z8 at the parser (#5973), run 2026-12-08

Run from tree `55240d75c` (base `b2f3d837c`), test262 pin `0b1abd5e`,
`--jobs 24`, the default 10 s timeout and 1 GiB cap.

**9365 of 33857 tests run pass (27.7%); of the 14860 that need no later
feature, 6635 pass (44.7%). No crash and no timeout.** `z8 FILE.js` now
lexes, parses (the parser ritzgen generates from `grammars/z8.grammar`),
validates, compiles and runs a script, and the harness (`assert.js`,
`sta.js`, `propertyHelper.js`) runs. "of them pass" counts the
feature-free tests that pass.

The largest remaining causes among the tests with no `features:`, by count:
missing builtins (`Object.getOwnPropertyNames`, `Function`, the `Date` and
`RegExp` constructors, global `isNaN`/`isFinite`/`parseInt`/`parseFloat`,
the URI functions, wrapper objects), array elements that refuse attribute
changes, `eval` (370), early errors the validator does not report yet
(negative parse tests that run instead, 243), `with` (217, not lowered),
and ES2015 syntax inside feature-free directories (class, destructuring,
tagged templates: 513). #6125 tracks the sage corpus's share of them.

| Directory | Tests | No `features:` | of them pass | Skip | Pass | Fail | Crash | Timeout | Rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `built-ins/Object` | 3402 | 3076 | 1416 | 1 | 1439 | 1962 | 0 | 0 | 42.3% |
| `built-ins/Array` | 3003 | 2470 | 235 | 0 | 252 | 2751 | 0 | 0 | 8.4% |
| `built-ins/String` | 1182 | 896 | 368 | 0 | 426 | 756 | 0 | 0 | 36.0% |
| `built-ins/Number` | 335 | 277 | 158 | 0 | 199 | 136 | 0 | 0 | 59.4% |
| `built-ins/Boolean` | 51 | 46 | 29 | 0 | 31 | 20 | 0 | 0 | 60.8% |
| `built-ins/Function` | 507 | 412 | 114 | 0 | 128 | 379 | 0 | 0 | 25.2% |
| `built-ins/Error` | 41 | 34 | 20 | 0 | 21 | 20 | 0 | 0 | 51.2% |
| `built-ins/NativeErrors` | 117 | 79 | 61 | 0 | 61 | 56 | 0 | 0 | 52.1% |
| `built-ins/JSON` | 144 | 107 | 67 | 0 | 69 | 75 | 0 | 0 | 47.9% |
| `built-ins/Math` | 311 | 275 | 271 | 0 | 306 | 5 | 0 | 0 | 98.4% |
| `built-ins/Date` | 770 | 660 | 337 | 0 | 380 | 390 | 0 | 0 | 49.4% |
| `built-ins/RegExp` | 1833 | 580 | 55 | 138 | 60 | 1635 | 0 | 0 | 3.5% |
| `built-ins/global` | 29 | 27 | 15 | 0 | 15 | 14 | 0 | 0 | 51.7% |
| `built-ins/eval` | 10 | 8 | 0 | 0 | 0 | 10 | 0 | 0 | 0.0% |
| `built-ins/parseInt` | 60 | 58 | 0 | 0 | 0 | 60 | 0 | 0 | 0.0% |
| `built-ins/parseFloat` | 59 | 42 | 0 | 0 | 0 | 59 | 0 | 0 | 0.0% |
| `built-ins/isNaN` | 17 | 9 | 0 | 0 | 0 | 17 | 0 | 0 | 0.0% |
| `built-ins/isFinite` | 17 | 9 | 0 | 0 | 0 | 17 | 0 | 0 | 0.0% |
| `built-ins/decodeURI` | 55 | 54 | 0 | 0 | 0 | 55 | 0 | 0 | 0.0% |
| `built-ins/decodeURIComponent` | 55 | 54 | 0 | 0 | 0 | 55 | 0 | 0 | 0.0% |
| `built-ins/encodeURI` | 31 | 30 | 0 | 0 | 0 | 31 | 0 | 0 | 0.0% |
| `built-ins/encodeURIComponent` | 31 | 30 | 0 | 0 | 0 | 31 | 0 | 0 | 0.0% |
| `built-ins/undefined` | 8 | 8 | 5 | 0 | 5 | 3 | 0 | 0 | 62.5% |
| `built-ins/NaN` | 6 | 6 | 5 | 0 | 5 | 1 | 0 | 0 | 83.3% |
| `built-ins/Infinity` | 6 | 6 | 4 | 0 | 4 | 2 | 0 | 0 | 66.7% |
| `language/expressions` | 10705 | 2590 | 1875 | 27 | 3199 | 7479 | 0 | 0 | 30.0% |
| `language/statements` | 9132 | 1447 | 741 | 33 | 1786 | 7313 | 0 | 0 | 19.6% |
| `language/types` | 113 | 109 | 96 | 0 | 96 | 17 | 0 | 0 | 85.0% |
| `language/function-code` | 217 | 217 | 73 | 0 | 73 | 144 | 0 | 0 | 33.6% |
| `language/global-code` | 43 | 32 | 10 | 0 | 20 | 23 | 0 | 0 | 46.5% |
| `language/eval-code` | 347 | 208 | 7 | 0 | 14 | 333 | 0 | 0 | 4.0% |
| `language/arguments-object` | 263 | 124 | 46 | 0 | 48 | 215 | 0 | 0 | 18.3% |
| `language/asi` | 102 | 102 | 102 | 0 | 102 | 0 | 0 | 0 | 100.0% |
| `language/comments` | 52 | 20 | 16 | 0 | 37 | 15 | 0 | 0 | 71.2% |
| `language/directive-prologue` | 62 | 62 | 25 | 0 | 25 | 37 | 0 | 0 | 40.3% |
| `language/identifiers` | 248 | 197 | 125 | 0 | 126 | 122 | 0 | 0 | 50.8% |
| `language/identifier-resolution` | 14 | 12 | 5 | 0 | 6 | 8 | 0 | 0 | 42.9% |
| `language/keywords` | 25 | 25 | 25 | 0 | 25 | 0 | 0 | 0 | 100.0% |
| `language/future-reserved-words` | 55 | 55 | 55 | 0 | 55 | 0 | 0 | 0 | 100.0% |
| `language/reserved-words` | 27 | 27 | 19 | 0 | 19 | 8 | 0 | 0 | 70.4% |
| `language/line-terminators` | 41 | 41 | 25 | 0 | 25 | 16 | 0 | 0 | 61.0% |
| `language/literals` | 534 | 262 | 168 | 83 | 245 | 206 | 0 | 0 | 54.3% |
| `language/punctuators` | 11 | 11 | 11 | 0 | 11 | 0 | 0 | 0 | 100.0% |
| `language/source-text` | 1 | 1 | 1 | 0 | 1 | 0 | 0 | 0 | 100.0% |
| `language/white-space` | 67 | 65 | 50 | 0 | 51 | 16 | 0 | 0 | 76.1% |
| **Total** | **34139** | **14860** | **6635** | **282** | **9365** | **24492** | **0** | **0** | **27.7%** |

## Baseline: z8 at bb717a657, run 2026-12-05

Run from tree `f5a4fa39e25e` (the last z8 change is `bb717a657`,
2026-12-02), test262 pin `0b1abd5e` (`test262.lock`), `--jobs 32`, with the
default 10 s timeout and 1 GiB cap.

**0 of 33857 tests pass. All fail for one reason: z8 never runs a
script.** `z8 FILE.js` loads the file and exits 1 with `z8: engine not
implemented` (`lib/cli.ritz`). The VM dispatches 8 of its opcodes
(`lib/vm.ritz`), and the builtins are not connected to it. #5804 connects
the pipeline. The other gaps can be told apart only after #5804 lands and
this table is run again.

There were no crashes and no timeouts. The runner reports a few failures
under other reasons, all with the same cause. 4798 async tests show "did
not call `$DONE`". 3934 negative tests show "expected SyntaxError in parse,
got exit 1", and 22 runtime-negative tests expect a thrown error.

| Directory | Tests | No `features:` | Skip | Pass | Fail | Crash | Timeout | Rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `built-ins/Object` (accessors: #5768) | 3402 | 3076 | 1 | 0 | 3401 | 0 | 0 | 0.0% |
| `built-ins/Array` | 3003 | 2470 | 0 | 0 | 3003 | 0 | 0 | 0.0% |
| `built-ins/String` | 1182 | 896 | 0 | 0 | 1182 | 0 | 0 | 0.0% |
| `built-ins/Number` | 335 | 277 | 0 | 0 | 335 | 0 | 0 | 0.0% |
| `built-ins/Boolean` | 51 | 46 | 0 | 0 | 51 | 0 | 0 | 0.0% |
| `built-ins/Function` | 507 | 412 | 0 | 0 | 507 | 0 | 0 | 0.0% |
| `built-ins/Error` | 41 | 34 | 0 | 0 | 41 | 0 | 0 | 0.0% |
| `built-ins/NativeErrors` | 117 | 79 | 0 | 0 | 117 | 0 | 0 | 0.0% |
| `built-ins/JSON` | 144 | 107 | 0 | 0 | 144 | 0 | 0 | 0.0% |
| `built-ins/Math` (#5774) | 311 | 275 | 0 | 0 | 311 | 0 | 0 | 0.0% |
| `built-ins/Date` (#5790) | 770 | 660 | 0 | 0 | 770 | 0 | 0 | 0.0% |
| `built-ins/RegExp` | 1833 | 580 | 138 | 0 | 1695 | 0 | 0 | 0.0% |
| `built-ins/global` | 29 | 27 | 0 | 0 | 29 | 0 | 0 | 0.0% |
| `built-ins/eval` | 10 | 8 | 0 | 0 | 10 | 0 | 0 | 0.0% |
| `built-ins/parseInt` | 60 | 58 | 0 | 0 | 60 | 0 | 0 | 0.0% |
| `built-ins/parseFloat` | 59 | 42 | 0 | 0 | 59 | 0 | 0 | 0.0% |
| `built-ins/isNaN` | 17 | 9 | 0 | 0 | 17 | 0 | 0 | 0.0% |
| `built-ins/isFinite` | 17 | 9 | 0 | 0 | 17 | 0 | 0 | 0.0% |
| `built-ins/decodeURI` | 55 | 54 | 0 | 0 | 55 | 0 | 0 | 0.0% |
| `built-ins/decodeURIComponent` | 55 | 54 | 0 | 0 | 55 | 0 | 0 | 0.0% |
| `built-ins/encodeURI` | 31 | 30 | 0 | 0 | 31 | 0 | 0 | 0.0% |
| `built-ins/encodeURIComponent` | 31 | 30 | 0 | 0 | 31 | 0 | 0 | 0.0% |
| `built-ins/undefined` | 8 | 8 | 0 | 0 | 8 | 0 | 0 | 0.0% |
| `built-ins/NaN` | 6 | 6 | 0 | 0 | 6 | 0 | 0 | 0.0% |
| `built-ins/Infinity` | 6 | 6 | 0 | 0 | 6 | 0 | 0 | 0.0% |
| `language/expressions` | 10705 | 2590 | 27 | 0 | 10678 | 0 | 0 | 0.0% |
| `language/statements` | 9132 | 1447 | 33 | 0 | 9099 | 0 | 0 | 0.0% |
| `language/types` | 113 | 109 | 0 | 0 | 113 | 0 | 0 | 0.0% |
| `language/function-code` | 217 | 217 | 0 | 0 | 217 | 0 | 0 | 0.0% |
| `language/global-code` | 43 | 32 | 0 | 0 | 43 | 0 | 0 | 0.0% |
| `language/eval-code` | 347 | 208 | 0 | 0 | 347 | 0 | 0 | 0.0% |
| `language/arguments-object` | 263 | 124 | 0 | 0 | 263 | 0 | 0 | 0.0% |
| `language/asi` | 102 | 102 | 0 | 0 | 102 | 0 | 0 | 0.0% |
| `language/comments` | 52 | 20 | 0 | 0 | 52 | 0 | 0 | 0.0% |
| `language/directive-prologue` | 62 | 62 | 0 | 0 | 62 | 0 | 0 | 0.0% |
| `language/identifiers` | 248 | 197 | 0 | 0 | 248 | 0 | 0 | 0.0% |
| `language/identifier-resolution` | 14 | 12 | 0 | 0 | 14 | 0 | 0 | 0.0% |
| `language/keywords` | 25 | 25 | 0 | 0 | 25 | 0 | 0 | 0.0% |
| `language/future-reserved-words` | 55 | 55 | 0 | 0 | 55 | 0 | 0 | 0.0% |
| `language/reserved-words` | 27 | 27 | 0 | 0 | 27 | 0 | 0 | 0.0% |
| `language/line-terminators` | 41 | 41 | 0 | 0 | 41 | 0 | 0 | 0.0% |
| `language/literals` | 534 | 262 | 83 | 0 | 451 | 0 | 0 | 0.0% |
| `language/punctuators` | 11 | 11 | 0 | 0 | 11 | 0 | 0 | 0.0% |
| `language/source-text` | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0.0% |
| `language/white-space` | 67 | 65 | 0 | 0 | 67 | 0 | 0 | 0.0% |
| **Total** | **34139** | **14860** | **282** | **0** | **33857** | **0** | **0** | **0.0%** |

The skips are features in `test262-exclusions.txt` (later editions and
`tail-call-optimization`). Work in flight owns some directories:
`built-ins/Math` (#5774), `built-ins/Date` (#5790), accessors and property
descriptors in `built-ins/Object` and `language/expressions/object` (#5768),
and GC stress (#5767, no test262 directory).
