# Ritz Testing

Practical guide to writing and running tests across the Ritz codebase, with
the canonical integration-test template and the gotchas that took an
afternoon to find.

---

## Status (April 2026)

### Tier coverage

| Tier | Pkgs | `test/test_*.ritz` | `test.sh` | Notes |
|---|---|---|---|---|
| 1 (basics 01-10) | 10 | 10/10 ✅ | 10/10 | Mature; tests language features |
| 2 (stdlib 11-20) | 11 | **11/11 ✅** | 11/11 | Backfilled in 2026-04 with the template below |
| 3 (coreutils 21-30) | 10 | 0/10 | 10/10 | Pending — same template applies |
| 4 (apps 31-40) | 10 | 0/10 | 10/10 | Pending |
| 5 (async 41+) | 32 | 9/32 | 24/32 | Partial; async makes the template more complex |
| **Total** | **73** | **30/73** | **65/73** | |

### Test driver

`python3 build.py test <pkg>` runs `ritz0 --test` on each `test/*.ritz` (and
`bash test.sh` if present). Each file becomes one test binary: the file
compiled in test mode, linked with ritzunit as `main` (LANGUAGE_SPEC.md
§17.1). ritzunit forks a child per `[[test]]` function, so a SIGSEGV in one
test does not stop the others. Exit 0 = pass, anything else = fail.

`[[test]]` fns inside a package's own modules run too. Each `.ritz` file
under `src/` (searched recursively) that has a `[[test]]` line becomes a test
file; `[test] sources = ["lib", ...]` in `ritz.toml` adds more dirs. `ritz0
--test` runs only the file's own `[[test]]` fns, so imports don't pull in
more. angelo and prism work this way. Before AGAST #3279 nothing read src/,
and `rz test angelo` printed "No tests found"; until #1873 src/ was opt-in,
so prism's in-source tests ran under no gate. A `[[test]]` fn under src/
runs, and fails the package if it fails: it is never silently skipped.

A test file imports the module it tests; it does not redeclare the module's
types or copy its functions. A copy keeps passing while production breaks
(AGAST #1873 deleted three: prism's damage and core tests, ritzunit's
inventory).

A `test.sh` that needs scratch files takes them from its own `mktemp -d`
and removes that dir in its own EXIT trap: `T=$(mktemp -d) || exit 1;
trap 'rm -rf "$T"' EXIT`. Every gate runs every `test.sh`, and two gates
share the host's /tmp, so a fixed name like `/tmp/ritz_ls_test` belongs to
both of them, and a glob cleanup deletes the other gate's files.
`tools/test_gate_tmpdirs.py` fails on any literal /tmp path in a `test.sh`,
the regression scripts or the Makefile (AGAST #3178), and in the hand-run
scripts listed in its `SHARED_HOST_SHELL` (bench/run.sh, the ritz1
Makefile and others), since rooms sharing a host collide there just the
same (AGAST #3183). It also fails on a fixed `/tmp/<name>` in any
`projects/*/tools/*.sh`, except the guest paths in its `GUEST_TMP_NAMES`.

A test binary run by hand takes `-j N` to run up to N of its tests at once.
Each child gets its own output capture, and results are reported in table
order whatever order the children finish in. The harness does not pass `-j`.
`rz test --all -j` already runs files in parallel (#1809), and a second level
of parallelism inside each binary would oversubscribe the CPUs.

### ritzunit

Lives at `projects/ritzunit/`; `./rz test ritzunit` runs its own tests. The
intentional-failure demo (SIGSEGV / assert / infinite loop tests) lives at
`projects/ritzunit/examples/isolation_demo.ritz`, outside `test/`, because
its failures are deliberate.

---

## The `[[test]]` annotation

A function-level annotation directly above the `fn` declaration. The
compiler lists each annotated function in the file's test table, and ritzunit
runs each one in its own forked process (LANGUAGE_SPEC.md §17.1).

```ritz
import ritzlib.sys
import ritzlib.io

[[test]]
fn test_arithmetic() -> i32
    assert 2 + 3 == 5
    assert 10 - 4 == 6
    0  # 0 = pass; assert hard-exits with code 1 on failure
```

**Rules:**
- A test takes no parameters and returns an integer (`0` = pass, anything
  else = fail) or nothing (LANGUAGE_SPEC.md §17.1).
- `assert <cond>` evaluates `<cond>`, and on `false` writes its diagnostic to
  stderr and exits with status 1. It does *not* return — control never
  reaches the next line. A comparison prints both sides.
- `assert <cond>, "message"` — same, with the message in the diagnostic. The
  message is a `"..."` literal; a `c"..."` message is refused (§19.2).
- `assert` is allowed only in `[[test]]` and `[[test_helper]]` functions.
- Helper functions in the same file (without `[[test]]`) are linked into
  every test binary that uses them.

**Discovery:**
- `ritz0 --test` parses each `*.ritz` file in `test/`, finds every
  `[[test]]` function, compiles a per-test binary, runs it, and reports.
- For `test_only` packages (like ritzunit itself), `test_*.ritz` at the
  package root is also discovered.

---

## Canonical integration-test template

For example packages (tier 2+), the most valuable tests run the built
binary with controlled args, env and stdin and assert on its captured
output and exit code. `ritzlib.testlib` does the running; every example
test copies this shape, so it takes StrViews and returns a `Result`, never
a C argv and an out-param (AGAST #4643). The template is
`tier2_stdlib/11_grep/test/test_grep.ritz`.

Tests run with cwd = the package dir, where the build links `./<name>` to
the binary. A package reached through another tree's symlink (an overlay
root's `examples -> …/examples`) builds into `ROOT/build/linked/` instead,
and its tests run in a per-root shadow of the package whose `./<name>` is
that root's binary (AGAST #3818, #3831); `build.py clean` removes it. Open
package files by paths relative to the package, never `../`.

```ritz
import ritzlib.testlib

[[test]]
fn test_basic_invocation() -> i32
    let args: [1]StrView = ["some-arg"]
    match exec_capture("./<bin>", @args, span_empty<StrView>(), "input data")
        Ok(c) =>
            assert c.status.exit_code == 0, "binary should exit 0"
            assert buf_eq(c.output(), "expected out"), "output mismatch"
        Err(_) =>
            assert false, "spawn ./<bin>"
    0
```

`exec_capture(bin, args, env, stdin) -> Result<Captured, Errno>`:

- `args` is argv[1..]; argv[0] is `bin`.
- `env` is the child's whole environment (`"KEY=VALUE"` views); an empty
  span is an empty one, so `bin` must be a path, not a name to search.
- `stdin` is the child's whole input, then EOF (gotcha 2); `""` for none.
  The child never inherits the harness's stdin.
- `Captured.status` is a `ProcessResult` (`exit_code`, `signaled`,
  `signal`); `Captured.out` holds stdout and stderr merged in the order
  written, read until EOF (gotcha 1). `c.output()` is it as a `Span<u8>`.
- A missing or non-executable `bin` is `Err(NoEnt)` / `Err(Acces)`, not a
  child that exits 127.

What a function prints, rather than a binary, is `capture(body: fn() -> i32)
-> Result<Captured, Errno>` (AGAST #4928): `body` runs in a child process
(`ritzlib.process`'s `spawn_fn`) with stdin at EOF and stdout and stderr on two pipes, drained together (a child filling one
pipe can't stall the other), and exits with `body`'s return value. Here
`c.output()` is stdout alone and `c.err_output()` stderr. Never hand-roll
fork + pipe + dup2 in a test:

```ritz
import ritzlib.io
import ritzlib.testlib

fn case_help() -> i32
    print("usage: demo\n")
    0

[[test]]
fn test_help_is_exact() -> i32
    match capture(case_help)
        Ok(c) =>
            assert c.status.exit_code == 0
            assert buf_eq(c.output(), "usage: demo\n")
            assert c.err_output().len == 0
        Err(_) =>
            assert false, "fork"
    0
```

A server a test talks to runs beside it: `spawn_background(program: @&Command)
-> Result<Background, Errno>` starts a `ritzlib.command` `Command` in a process
group of its own with its three streams on `/dev/null`, and dropping the
`Background` kills the group. Hold the `Background` in the fixture, never a
pid file in the sandbox: the sandbox is often gone before the fixture drops.
A test that ends without drops (a failed `assert`, gotcha 3; a crash; the
runner's timeout) still stops its server: a guard process kills the group when
the test process is gone.

Scratch files go under `sandbox_path(prefix, suffix) -> String`
(`<tmp>/ritz_<prefix>_<pid>_<suffix>`, where `<tmp>` is `$TMPDIR` when it
is set and non-empty, else `/tmp`: a host's `/tmp` may be noexec, so the gate
gives each test an exec-capable `$TMPDIR`; `p.as_ptr()` for a syscall,
`p.as_view()` for a StrView API), read and written with `ritzlib.fs`'s
`read_file` / `write_file`. A test that cleans up before it asserts binds
the `Result` first, cleans up, then matches it.

**To use this template for a new utility:**

1. Copy `tier2_stdlib/11_grep/test/test_grep.ritz` as a starting point.
2. Change `./grep` and its args to your binary's.
3. Mirror the scenarios from `test.sh` as `[[test]]` functions, plus
   any unit tests for internal helpers (only useful when there's
   real logic to test — most coreutils-style binaries are pure I/O
   and don't have such helpers).

---

## Harness gotchas (read this before writing more integration tests)

These are documented because they each cost real time to find.

### 1. `sys_read` returns on ANY data, not on EOF

`sys_read` on a blocking pipe returns as soon as there's *any* data
available — not when the writer is done. A naive single read will
catch the first chunk and silently lose the rest if the child writes
more later (e.g., grep emitting one match, computing the next, then
emitting again).

**Fix**: always loop until `sys_read` returns `0` (EOF), as
`exec_capture` (through `Process.read_stdout_all`) does. `0` arrives only when the writer's
pipe end is closed (child exited and the OS reaped the fd).

```ritz
var total: i64 = 0
while total < 1024
    let r: i64 = sys_read(stdout_pipe[0], out_buf + total, 1024 - total)
    if r <= 0
        break
    total += r
```

### 2. Temp-file stdin is more reliable than pipe stdin

Even with pre-fork buffering, pipe-based stdin had a residual ~5%
flake under `ritz0 --test`'s harness — usually one test in 10-15
runs would see grep get no input, exit 1 ("no match"), and trip an
assert.

**Fix**: deliver stdin via a temp file, as `exec_capture` does
(`sandbox_path("stdin", "in")`, unlinked as soon as it is open; the
child gets it as fd 0 through `process.spawn_env_merged`). The child
sees a regular file with full contents and EOF at end. Race-free, and
the parent can't take a SIGPIPE from a child that never reads its input.

The pid suffix is a `sys_getpid()` call inside the test process — each
`[[test]]` function compiles to its own binary and runs as its own
subprocess, so pids differ per test. No collisions.

### 3. `assert` is a hard exit, not a return

A failed `assert` writes its diagnostic and exits the process with code 1 —
control never reaches subsequent statements, no cleanup runs. This
matters because:

- Test code that allocates resources after an assert will leak them
  if the assert fires (usually fine in short test processes).
- To tell failures apart, give each `assert` its own message, or put the
  check in a `[[test_helper]]`: the diagnostic names the failing test's line
  and the runner shows the captured stderr of a test that did not pass.

### 4. Move intentional-failure tests to `examples/`, not `test/`

`test_isolation.ritz` in ritzunit was moved out of `test/` to
`examples/isolation_demo.ritz` because its 4 tests intentionally
SIGSEGV / assert-fail / loop forever to demonstrate fork isolation.
Under `ritz0 --test` (no fork isolation) they look like real failures
and trip the build. They're meaningful again once `build.py test`
cuts over to the native ritzunit binary.

Rule of thumb: anything in `test/` should be expected to *pass* under
the current driver. Demonstrators / examples / fixtures live elsewhere.

---

## Running tests

```bash
# Single example
python3 projects/ritz/build.py test projects/ritz/examples/tier2_stdlib/11_grep

# Every examples/**/test/*.ritz suite: the gate's step (AGAST #3729)
make -C projects/ritz example-tests

# ritzunit self-tests
python3 projects/ritz/build.py test projects/ritzunit

# Compiler regression matrix (ritz0 + ritz1 + selfhost)
make -C projects/ritz matrix          # ritz1-only, ~12 s
make -C projects/ritz matrix-full     # full bootstrap + matrix, ~1m 40s
```

`example-tests` (`tools/example_tests.py`) runs each example's `test/*.ritz`
but not its `test.sh`, which `scripts/regression.sh` runs. A failure that
is not listed in `known-failures/<agast>.toml` (`gate = "examples"`) fails it, a
listed file that passes fails it, and so does a `test/*.ritz` on disk that no
`ritz.toml` discovers. A new example's `test/` needs a `ritz.toml` beside it,
even a `test_only = true` one.

`RITZ_PATH` must point at `projects/ritz` so `import ritzlib.sys` etc.
resolves. `build.py` sets it automatically; if you call ritz0 directly,
set it yourself.

Mutation-checking ritz0 needs no fresh `RITZ_CACHE_DIR`: each ritz0 sig records
a hash of ritz0's own `.py` sources, and a sig from any other ritz0 counts as a
miss, so an edited emitter recompiles unchanged `.ritz` files (AGAST #3086).
Before #3086 the "Skipped (unchanged)" path served the old ritz0's IR, and
mutants passed. ritz1's sigs record its binary's hash in the same way (#1279).

See `docs/VALIDATION.md` for the full validation workflow (incremental
vs. clean rebuilds, when matrix-full is needed, hard rules).

### Which compiler tests a package (AGAST #5656)

ritz0 and ritz1 are at parity, so ritz0 only needs to build a package when
the language changes: when a diff moves ritz1's build closure (the
compilers, the grammar, the runtime, the ritzlib modules ritz1 imports, and
the compiler gate's corpus; `tools/compiler_closure.py <base>` exits 1).
The train gate skips the compiler steps on the same verdict (below). Any other change
builds and tests a package under ritz1, as the gate's workspace sweep does,
and boots the OS that ritz1_bootstrap or ritz1 built:

```bash
./rz build indium --compiler ritz1
./rz test indium --compiler ritz1
bash projects/indium/tools/build_os.sh
SKIP_BUILD=1 bash projects/indium/tools/test_prism_boot.sh
```

`build_os.sh` and every boot script (through `harland/tools/os_out.sh`) take
the compiler from `COMPILER`, else `RZ_OS_COMPILER`, else ritz1: a bare
boot script builds and boots the ritz1 image, and ritz0's only when one of
them names it (`COMPILER=ritz0`, or `build_os.sh ritz0`).
A room's smoke plan follows the same rule
(`.claude/skills/rz-iterate/smoke-plan.sh`: `pkg:<p>` under ritz1,
`parity:<p>` under all three compilers for a language diff), and so does the
gate: build-all builds one OS image, ritz1's, and every boot reads it; a
compiler gate (below) also builds ritz0's and boots its Tier-1 suite, in the
ritz0-os job (AGAST #6107), and runs the suites of the packages that image
holds under ritz0 (goliath, AGAST #7246): a ritz0 wrong-code bug the boot
never reaches.

### When the gate runs the compiler steps (AGAST #5903, #6104)

The compiler steps (`ci_local.py`'s `COMPILER_STEPS`: the ritz0 and ritz1
unit suites, `make matrix-full`, the enum-layout and three-way
differentials, rz's parity with rz0 under ritz0, and the ritz0 OS image,
its Tier-1 boot and its packages' suites, which run only when ritz0's own
sources move) prove the compilers. rz's parity runs in its own job,
`rz-parity`, beside test-all's sweep rather than after it. A train whose closure key (`tools/compiler_closure.py key`)
equals its base's cannot change what they prove. With `--compiler-gate
auto`, the default, the gate skips them and prints both keys; ritz1's
build, the one package test sweep under ritz1 (test-all), ritzlib's tests,
the OS image under ritz1 and its boots still run. A
step that `tools/ritz0_scope.py` finds reachable from a package outside
`projects/ritz` (the ritz0 suite reads harland's tree) runs anyway, as does
rz's parity step for a change to rz, rz0 or the `./rz` dispatcher
(`COMPILER_STEP_READS`). `RZ_GATE_COMPILER=1` forces the full compiler gate
(a bug hunt, a language change); no `--diff-base` runs it too. CI on main
asks the same question of the pushed range: the toolchain job's
`compiler-gate` output, which each compiler step's `if:` reads. The merge train
plans on the same verdict: a car that moves the closure rides a compiler
train of its own, so the others do not pay for it.

### Time budgets

A test file has three bounds, each with an environment override:

| Bound | Default | Covers |
|---|---|---|
| `RITZ_TEST_BUILD_TIMEOUT` | 900 s | building the file's test binary: its import closure, harness and link |
| `RITZ_TEST_TIMEOUT` | 180 s | running the test binary |
| `RITZ_TEST_CASE_TIMEOUT_MS` | 10 000 ms | one `[[test]]` fn inside the binary (ritzunit's `-t`), in its CPU time |

The build has its own budget because a cold one compiles every module the
file imports, one ritz0 process at a time: `ritz1/test/test_array_src.ritz`
took 147 s cold under load against ~10 s warm, and that compile used to be
charged to the 180 s meant for the run (AGAST #5540). A file that overruns
either budget is a TIMEOUT, and its line says which: `building the test
binary` or `running the test binary`.

The per-test bound is the test's CPU time, not wall time: a loaded host
stretches the wait for a CPU, which is not on that clock, so it cannot time
out a test that passes on an idle one. A test that blocks uses no CPU; a
wall-clock guard at ten times the bound stops it.

### The Sema/emitter agreement probes

`ritz1/src/sema_probe.ritz`, run by `tests/test_ritz1_sema_type.py` and
`tests/test_ritz1_sema_slot_ty.py` with `RITZ1_SEMA_PROBE=1`, compiles every
`ritz0/test/*.ritz` file and requires Sema's typed answer for each expression
the emitter lowers to equal the emitter's own typer (`synth_slot_ty`,
`bool_kind`) on the same node.  They guard the #1816 move of the checks off
the emitter: anything the corpus exercises must type the same on both sides,
and the corpus' bool-kind gap count is a ceiling a change may close but not
open.  A new corpus file is a probe row, so a construct it adds has to agree
on both sides too.  The two type the same program from different state — Sema
from its typed scope before lowering, the emitter from its `LocalVar` scope
mid-lowering — so a node whose type depends on how a binding was recorded has
to be taught the same rule on both sides.  An impl receiver is the worked
example: Sema types `self: @&T` as a MutRef, so the emitter binds that
receiver as a MutRef too; `*self` is then the pointee on both sides, rather
than its pointee on one and an i64 default on the other.

---

## What a ritz0 pytest case costs (read before adding a matrix)

The `ritz0/tests/` pytest suite is a gate step, and it grows with every ticket:
(the tests moved out of `ritz0/` itself in AGAST #4373; cost-report keys and
the budget's overrides are relative to `ritz0/`, so they read
`tests/test_foo.py`.)
150 files on 2026-10-29, 332 on 2026-11-12, ~31k cases and over half the
gate before AGAST #2793.  Every parametrised row is paid on every gate, by
every room, forever.  Rough per-case costs on the gate host (idle; the gate's
own load multiplies them 2-4x):

| Step | Cost | Notes |
|---|---|---|
| pytest + xdist bookkeeping | ~1-2 ms | ~5 ms per case with a venv's stray plugins; the gate runs `--disable-plugin-autoload -p xdist` |
| ritz0 compile (`run_ritz0`, forked) | ~25-50 ms | `python3 ritz0.py` would be ~160 ms: never spawn it per case |
| ritz1_bootstrap / ritz1 compile | ~5-10 ms | |
| link with `clang` | ~50 ms | almost all of it clang starting up |
| link with `fast_link.clang` | ~6 ms | drop-in for `subprocess.run(clang_cmd, ...)` on a link expected to succeed |
| `build.py build` of a package | ~1 s | with `--no-cache` it recompiles all of ritzlib: 3-6 s |
| cold rllvm / rld | ~150 / ~33 CPU-s | the session builds both before any test (conftest item 16); a test takes rllvm from the `rllvm` fixture, never `producers.tool` |

Rules:

1. **Size the matrix to the rule, not to the cross product.** A row earns
   its place by being able to fail on its own for a reason no other row
   covers.  A ticket that adds hundreds of single-compile cases is adding
   minutes to every gate; pick the rows that separate the code paths.
2. **Batch rows that can share a program.**  Mark the file
   `pytestmark = pytest.mark.batched` and have its harness function ask
   `batching.run(compiler, program, build, compile=compile)` /
   `batching.refused(compiler, program, compile, at=)` first (AGAST #2806;
   `_run` / `_assert_refused` in `test_ref_into_value.py`, `run_with` in
   `test_ritz1_for_header.py` already do).  48 rows of a test function
   (`RITZ_TEST_BATCH_CHUNK`) then compile and link as one program per
   compiler: each row's `main` becomes a function, the names rows define
   differently are renamed per row, and each row runs in its own process
   (run rows) or is handed the diagnostics inside its own lines (refusal
   rows; ritz1 reports every error, ritz0's checker does, ritz0's emitter
   stops at its first).  A batch only ever passes a row: anything it can't
   answer, and any test that fails on a batched answer, is compiled again
   on its own, so every failure is the row's own.  Each chunk is an
   `xdist_group`, so one worker compiles it.  `RITZ_TEST_BATCH=0` turns it
   off; `RITZ_TEST_BATCH_LOG=<file>` logs each batch and every miss.  The
   11 files #2806 converted went from 529 to 160 test-seconds.

   **A row can't borrow from its batch (AGAST #2867).**  A batch is one
   module, so a generic instance (`Vec$i32_get`) or an import one row's code
   brings in is there for every row: a row whose compiler never registers
   the instance it calls still links.  So a row that could lean (it lacks an
   import the batch has, or code it reaches from `__row<k>` mentions a `$`
   instance) is also compiled on its own, `compile=` above, the emit only.
   It gets a batched answer only if that compile succeeds and its module
   declares nothing external the batch's didn't, and uses no named type it
   doesn't define that the batch's does (#2988: an `alloca %Option$i32` a
   row's own module never defined, which clang refuses alone, ran batched on
   a sibling's definition); otherwise it runs alone and fails as its own.  A
   test pinning "X gets instantiated" is then as strong batched as
   unbatched; the log names the symbol or type (`lean ... leans on
   Vec$i32_get`, `leans on %Option$i32`).  It costs: the 12 batched files
   went from 605 to 1078 test-seconds (unbatched: 1600), almost all of it
   ritz0's ~120 ms emit for rows that touch a generic.

   **Or make the table one test (AGAST #3518, #3519, #3566).**  Batching
   still collects, dispatches and reports every row as a case.  A table test
   doesn't, and `ritz0/tests/test_table_rows.py` is the one helper for it (#3566
   folded #3518's `test_row_table.py` into #3519's).  Rows are data,
   compiled as one program per compiler and chunk (`batching.run_rows` /
   `refuse_rows`, #2867's leaning checks included), each run row in its own
   process; a row the batch doesn't answer, or answers wrongly, is compiled
   again on its own, so a failure is still the row's own.  The failure names
   every failing row with its old id, what it wanted and what it got
   (`ritz1 a_read_runs_right[Span-at_next-pointer]: want exit 20, got 30`),
   the first 20 with their detail and the rest by name.  `gaps` ({row id:
   ticket}) are strict xfails: a gap row that passes fails the table.  Two
   ways to write one.  A dict per table, one test per compiler:
   `assert_runs(compiler, tmp_path, {name: (program, exit)}, gaps)` and
   `assert_refusals(compiler, tmp_path, {name: (marked, message)}, gaps)`,
   `batching.CHUNK` rows a compile, built as test_ref_into_value.py builds
   unless `build=` / `compile=` say otherwise.  A refusal's `^` is where its
   message must be reported, the whole message unless it's a `Prefix`; a
   program without a `^` must report it, as a prefix, somewhere in its own
   lines (`test_member_through_levels.py` and
   `test_receiver_through_levels.py`: 1,749 cases to 18).  Or, for rows
   that need their own build (a String slice linking ritzlib/string) or only
   some compilers, each old test function becomes a `@case` returning
   `Run(program, want)` or `Refused(program, message, at=, located=)`, and
   `test_every_row[<compiler>-<chunk>]` checks 64 rows at a time with
   `assert_rows(compiler, rows, build=, compile=, work=, gaps=)`.  A
   `Refused` message is said somewhere in the output (a tuple: every part
   of it; None: any refusal), or is a `Prefix` / `Whole` that one
   diagnostic, at `at` if given, starts with or is.  A grid with holes
   needs no `@case`: list `Row(id, compilers, spec)`s directly, as
   `test_array_store_rule.py` and `test_ritz1_array_pointer_index.py` do
   (AGAST #3517: 3,348 tests to 58, 46 to ~26 CPU-s).
   `test_index_through_reference.py` and `test_slice_through_reference.py`
   went from 2,070 tests to 37, but only from 102 to 93 CPU-s: most of
   what's left is the per-row compile that #2867's leaning check makes for
   a row that reaches a generic.  AGAST #3889 did 18 more (4,988 tests to
   133).  The CPU win is largest where each case was its own `build.py`
   package: a chunk built as ONE package took four such files from 167 to
   18 CPU-s.  Rows that import ritzlib use `table_rows.assert_ritzlib_rows`
   (`ritzlib_build`, AGAST #3906): every module a chunk imports is compiled
   once per process per compiler and linked onto the batch, with no python
   start or cold build cache per chunk (the same four files: 20 to 5
   CPU-s).  `chunks` gives each import set its own chunks when that takes
   no more chunks than source order does, because a row whose imports
   differ from its batch's is compiled alone as well
   (`test_deref_index.py`: 5 to 3 CPU-s).  A file whose rows all reach a
   generic saves little CPU, because #2867's leaning check still compiles
   each row alone.  AGAST #4141 did 7 more (3,962 tests to 124).  A row
   that must also prove no `.ll` was written, or that each compiler says
   what ritz0 says, keeps a small loop that collects every failing row
   and raises once through `table_rows._assert_none`.
3. **Link with `fast_link.clang`** when the link is expected to succeed.
   Anything it does not model, and every failure, is answered by real clang,
   so messages are clang's.  Call clang directly when a test asserts that a
   link *fails*.
4. **Build packages with the cache.**  Drop `--no-cache` and set
   `RITZ_BUILD_CACHE_DIR` to a directory in the test's package: ritzlib
   objects then come from the session's content-addressed store, and the
   tree's `.ritz-cache` is left alone (see `_run_pkg` in
   `ritz0/tests/test_ritz1_builtin_struct_shadow.py`).
5. **Compile ritz0 in process** (`ritz0_inproc.run_ritz0` / `ritz0_oracle`),
   never `python3 ritz0.py` per case.
6. **Measure.**  `pytest --cost-report=cost.json` prints the costliest
   files by CPU-seconds (`ritz0/cost_meter.py`); `--durations=0` lists
   tests.  Anything over ~200 ms a case needs a reason.
7. **The budget is enforced (AGAST #3453).**  The gate's ritz0 step runs
   with `--durations=30 --cost-report=pytest-cost.json` and then
   `tools/check_test_budget.py`, which fails the step when a file or the
   suite is over `tools/test_budget.toml`: a default per file, plus
   overrides that each name the ticket paying the file down.  It budgets
   CPU-seconds (the test process and every child it waits for), not wall
   time, so a busy host doesn't turn it red.  CPU-seconds still differ by
   host (AGAST #3897: 1,454.5 on toffee, 2,347 on omegalisk for one suite),
   so the step first runs `tools/cpu_calibrate.py`, a fixed ~5 s workload,
   and the check divides by the host's factor against
   `[calibration] reference_cpu_s`: caps are in reference-host CPU-s, and
   the budget line prints raw, factor and normalised.  Check locally with
   `cd ritz0 && python ../tools/cpu_calibrate.py --out cal.json && python
   -m pytest ... --cost-report=c.json && python ../tools/check_test_budget.py
   c.json --calibration cal.json`.  A host whose live reading is noisy
   fixes its factor instead (host.env's `RZ_CPU_FACTOR`, AGAST #4172;
   measure it idle with `cpu_calibrate.py --runs 5`): the step passes
   `--factor` and nothing is timed.  The workload EXECs the linked binary,
   so the scratch dir must be on an exec mount: where `/tmp` is `noexec`
   (bangerang was) the tool probes `--scratch`, `$TMPDIR` and
   `~/.cache/ritz/exec-tmp` and uses the first that runs a file (AGAST
   #4431), so `--runs 5` works as printed; pass `--scratch DIR` to choose
   another exec-capable dir.  Over budget?  Batch and resize
   the matrix; raising the number or adding an override needs a ticket.
8. **A nested pytest loads only what it tests.**  Set
   `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` and name what it needs with `-p`
   (`-p xdist.plugin`, `-p spawn_guard`); ritz0's conftest.py loads its own
   plugins by name.  Autoloading the installed plugins (django, asyncio,
   cov, ...) cost 3-5 s per process, and one session per case multiplied
   that.  Run the cases in one session and read each verdict from
   `--junitxml` (`test_spawn_guard.py`).  AGAST #3898 took four such files
   from ~120 to ~37 CPU-s.
9. **Read a package by naming its path, and lint every package in `tools/`.**
   A gate skips this whole step when no change can reach it
   (`tools/ritz0_scope.py`), and it finds what can by scanning this step's
   code for package paths (`PROJECTS / "harland"`, `import zeus.x`; not
   comments or docstrings).  `ritz0/read_guard.py` fails a test that opens,
   lists or hands a child a path the scope would skip, naming it: name the
   package by path in the test.  A check that walks every package (as the
   syscall-number lint did, AGAST #4032) belongs in `tools/`, whose step
   always runs; here it would make every package an input, and a
   package-only gate could never skip ~7 minutes.  `RITZ_READ_GUARD=0`
   turns the guard off for a local run.
10. **The regression steps read a measured file list; keep it measured.**
   "Regression harness self-tests" and "Differential corpus regression"
   are skipped the same way, each by its own read set (`HARNESS` and
   `REGRESSION` in `tools/ritz0_scope.py`: scripts/, examples/, ritz0/
   less its tests, ritz1/, ritzlib/, runtime/, build*.py, ...; AGAST #4206).
   They run ritz1, clang and make, which no audit hook sees into, so
   `tools/test_ritz0_scope.py` re-derives the paths the scripts name and
   the modules their Python imports, and a full trace checks the rest.
   After teaching either step to read a new file, add it to the step's
   `reads` and re-run the trace:
   `strace -f -qq -y -e trace=%file,execve -o /tmp/r.strace ./scripts/regression.sh --no-baseline-cache`
   then `python3 tools/ritz0_scope.py --audit "<step name>" /tmp/r.strace`
   (exit 0: the read set covers it), or stream it without the ~1 GB file:
   `python3 tools/ritz0_scope.py --trace "<step name>" -- ./scripts/regression.sh`.
   CI's `read-set-audit` job (main.yml) runs that `--trace` on both steps
   on every push to main (AGAST #4315), so a read the trace finds and the
   read set lacks turns main red; add the path to the step's `reads`.
   Under `--trace`, `RITZ_TRACED=1`: `test-regression-parallel.sh` skips
   its wall-clock checks, which strace's overhead breaks.

### The tools/ suite has its own collected-test cap (AGAST #5629)

`tools/` is a separate gate step with its own `tools/tools_budget.toml`. Its
`[suite] tests` cap counts *collected* tests, so a parametrized matrix costs
that many cases on every gate, forever. When the rows differ only in data and
share one body, make them table rows instead: `case_table.assert_rows(body,
rows)` in `projects/ritz/tools/` runs each `(name, args)` row inside one test,
collects every `AssertionError`, and raises once with each failing row's id and
message. Every row still runs and a failure still names its row; only the
collection count shrinks. AGAST #5629 turned six such matrices into rows
(4,082 to 3,923 collected) without dropping an assertion.

### Stale pytest basetemps: install the sweep timer once per host

A pytest run outside a gate puts its `tmp_path`s in
`/tmp/pytest-of-$USER/pytest-N`.  pytest keeps the last 3, but not one whose
run was killed (its `.lock` holds it for 3 days) or one a test left a mode-000
dir in.  On 2026-11-19 29 of them (110-145k files each) used all of
bangerang's /tmp inodes and every gate failed at `mktemp` (AGAST #4274).
Gates don't add to it: their TMPDIR, and the ritz0 step's `--basetemp`, are
their own and removed afterwards (`chmod -R u+rwx` first).  For the rest,
every host runs `tools/sweep_pytest_tmp.py` from a user timer.  Once per host,
from any checkout:

```bash
python3 projects/ritz/tools/sweep_pytest_tmp.py --install     # copy + enable the timer
python3 projects/ritz/tools/sweep_pytest_tmp.py --dry-run     # what it would remove now
```

Every 30 minutes it removes the `pytest-*` dirs untouched for 3 hours (or
dated in the future: gate-queue tests set future mtimes) whose
`.lock` names no live process.

### ritz0-only test files: ritz1 must refuse what they see ritz0 refuse

A test file that never names ritz1 checks ritz0 alone, and survey #4631
found every goal-3 gap ("ritz1 rejects everything ritz0 rejects") in such
files.  So the gate's "ritz0 unit tests" step runs pytest with
`RITZ_REFUSAL_CAPTURE` set (AGAST #4669).  For each test in a file with no
`ritz1` in it, `ritz0/harness/refusal_capture.py` records the programs ritz0's
CLI refused (`run_ritz0`) and the sources the test lexed in-process.  Then
`tools/refusal_parity.py replay` compiles each program with ritz0's CLI and
ritz1, each in a private copy.  A ritz0 refusal counts only if a second
compile repeats it, because the forkserver occasionally misreports an exit
status.  Every refusal ritz0 makes, ritz1 must make too,
reporting ritz0's first `<file>.ritz:LINE` (gate `refusal`) and, at that
line, ritz0's first message among its own (gate `refusal-wording`: the
rest of the line after `file:L:C:`, `error: ` dropped, whitespace
collapsed).  ~20 s on top of the step; `make unit` does not capture.

When it fails, do one of two things: fix the compiler whose behaviour or
wording is wrong, or make the test 3-compiler (add ritz1 to it, which also
takes it out of the replay).  If the gap has an open ticket, cite it in
`known-failures/<agast>.toml` (`gate` = the one the failure names,
`compiler = "ritz1_bootstrap"`, `unit` = the test id).  Each list is strict: an entry
whose test now agrees fails the step, so the list only shrinks.  An entry
whose test was renamed fails `tools/test_known_failures.py`.  A gap no
open ticket covers cites the goal ticket (`1828.toml`); some of those are
ritz0's own bugs (its CLI refuses a fixture its checker accepts), kept so
the replay stays exact.

---

## Test attributes reference

| Attribute | Status | Description |
|---|---|---|
| `[[test]]` | ✅ Implemented | Function-level annotation; runner compiles + runs each |
| `@test` | ❌ Removed | No longer parses: `@` is the reference operator (LANGUAGE_SPEC.md §17.3) |
| `[[test(should_fail)]]` | ❌ Not implemented | Test expected to exit non-zero (would unblock isolation_demo) |
| `[[test(timeout = N)]]` | ❌ Not implemented | Per-test timeout |
| `[[test(skip)]]` | ❌ Not implemented | Skip unless explicitly requested |

---

## Test file locations

```
projects/ritz/
├── ritz0/
│   ├── tests/
│   │   └── test_*.py         # Python unit tests (pytest), AGAST #4373
│   ├── test_runner.py        # ritz0 --test driver
│   └── test/
│       └── test_issue_*.ritz # 33 regression tests (compiler matrix)
├── ritz1/
│   └── test/
│       └── test_*.ritz       # unit suites for ritz1/src modules (nfa, regex,
│                             #   lexer): `make ritz1-unit`, a bootstrap
│                             #   gate step; red on zero tests (AGAST #1556)
└── examples/
    └── tier{1..5}_*/*/
        ├── test/
        │   └── test_*.ritz   # ritzunit-style integration tests
        └── test.sh           # Shell-based tests (legacy / belt-and-braces)

projects/ritzunit/
├── src/                      # Test framework source
├── test/                     # Self-tests (27 passing)
└── examples/
    └── isolation_demo.ritz   # Fork-isolation demo (moves to test/ when
                              #   the native binary is the runner)
```

---

## What's next

The broader plan lives in AGAST, the task tracker. Testing-relevant items:

1. **Backfill tier 3 (coreutils 21-30)** — same template, ~5 tests
   each, mostly mechanical.
2. **Backfill tier 4 (apps 31-40)** — same.
3. **Backfill tier 5 async (41+)** — async tests are non-trivial; some
   may need new ritzlib helpers (timed waits, cooperative cancellation).
4. **Wire native ritzunit binary** — make ritzunit produce a real
   binary, change `build.py test` to invoke it. Captures the 90×
   speedup that's currently sitting on the floor.
5. **Move `isolation_demo.ritz` back to `test/`** once the native
   runner is in place.
6. **Implement `[[test(should_fail)]]`** to formalise expected-fail
   tests instead of relocating files.

---

*Last updated: 2026-04-26*
