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
