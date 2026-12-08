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
