# Ritzunit

The test runner of every Ritz test binary: compiler-emitted test discovery and fork isolation.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

Ritzunit is the `main` of every Ritz test binary (LANGUAGE_SPEC.md §17.1). The compiler, in test mode, emits a table of a test file's `[[test]]` functions; ritzunit runs each entry. No registration and no naming convention: `[[test]]` decides what is a test.

Each test runs in a forked process for complete isolation: a crashing test cannot affect other tests or the runner. Ritzunit supports rich filtering with glob patterns and boolean expressions, and outputs results in human-readable, JSON, or JUnit XML formats for CI/CD integration.

## Features

- Discovery from the compiler's `[[test]]` table - no registration, no `test_` naming rule
- Each test's stdout/stderr captured; shown (and put in `--json`) only for tests that did not pass
- Exit status 0 iff every selected test passed, else 1
- Fork-based process isolation - crashes don't abort the test run
- Fuzz targets (`[[fuzz]]`) with a seeded mutator, minimised findings and corpus replay in `./rz test`
- Benchmarks (`[[bench]]`) with warmup, a time budget, median/p95/min/MAD and ops/s, saved baselines and a regression threshold
- `-j N`: up to N tests at once, each in its own child with its own capture; reported in run order, so the report does not depend on scheduling
- Glob pattern and boolean expression filtering
- Attribute-based test tagging via naming conventions (`@slow`, `@ignore`, `@fast`)
- JSON output for tooling integration
- JUnit XML output for CI/CD systems
- Per-test deadlines on the test's CPU time (`-t`), so a loaded host cannot
  time out a passing test; a test that blocks is stopped by a wall-clock guard
  at ten times the deadline
- Shuffle mode with reproducible seeds
- Fail-fast mode for quick feedback
- Differential tests against a reference program, with named normalisers and honest skips
- Snapshot (golden-file) assertions with a unified diff and `--update-snapshots`
- ANSI color output with TTY auto-detection

## Installation

```bash
# Run ritzunit's own tests
./rz test ritzunit
```

There is nothing to install or declare. `./rz test` links the runner into
every test binary itself (see Running tests), so a package does not list
ritzunit in its `[dependencies]` unless it imports a `ritzunit.<module>`
directly. A declaration it never imports is a false claim, and
`projects/ritz/tools/test_nested_packages.py` fails on one (AGAST #1875).

## Usage

Mark tests with `[[test]]`. (`@test` was the old syntax and is no longer
correct — see `projects/ritz/docs/STANDARD.md`, S-TEST-1.)

```ritz
import ritzlib.str { strlen }

[[test]]
fn test_addition() -> i32
    if 2 + 2 != 4
        return 1  # FAIL
    return 0      # PASS

[[test]]
fn test_string_length() -> i32
    let s: *u8 = "hello"
    if strlen(s) != 5
        return 1
    return 0
```

### Running tests

```bash
./rz test <project>
```

For each `test/*.ritz`, `ritz0 --test` builds one test binary: the file
compiled in test mode (`ritz0 --test-table`), linked with `src/bin_main.ritz`
and the runner as one object whose only global symbol is `main` (so the
runner's names cannot collide with yours), and runs it once with `--json`.
That logic lives in `projects/ritz/ritz0/test_runner.py` (`build_test_binary`).
A test binary takes the options below.

### CLI Reference

From a test binary's `--help`:

```
Usage: ritzunit [OPTIONS]

Unit test framework for Ritz

Options:
  -v, --verbose        Show detailed output
  -q, --quiet          Minimal output - only failures and summary
  -l, --list           List tests without running them
  -h, --help           Show this help message
  -f, --filter=EXPR    Filter tests by EXPR (glob, @attr, bool)
  -t, --timeout=MS     CPU time per test in milliseconds (default: 5000)
      --no-fork        Disable fork isolation (run tests in main process)
      --core           Let a crashing test dump core (default: it cannot)
  -j, --jobs=N         Run up to N tests at once, each in its own child (default: 1)
  -x, --fail-fast      Stop on first test failure
  -s, --shuffle        Randomize test execution order
      --seed=N         Random seed for shuffling (0 = auto)
      --json           Output results in JSON format (no short form: -j is --jobs)
      --junit          Output results in JUnit XML format
      --update-snapshots  Rewrite changed snapshot files instead of failing
      --snapshot-state=PATH  Record the snapshots used and written to PATH
      --color          Force colored output (even when not a TTY)
      --no-color       Disable colored output
```

### Crashes and core dumps

A test child cannot dump core: before running its test it sets
`PR_SET_DUMPABLE 0` and `RLIMIT_CORE 0`. The kernel runs the core handler
before the runner sees the crash. A piped `core_pattern` (apport,
systemd-coredump) can take longer than the test's `-t` deadline. The runner's
SIGKILL then interrupts the dump, and the crash is reported as a timeout. With
both settings off, a crash is reported as a crash at once, and no core files
or crash reports are left behind (AGAST #2072).

A non-dumpable process cannot read its own `/proc/self/environ`, which is
where `ritzlib.os.env` loads the environment from. So the runner loads that
cache before it forks, and every child inherits it (AGAST #3725). Outside
ritzunit, a program that drops dumpable before its first environment read
still sees an empty environment; AGAST #3737 tracks that.

To debug a crash from its core file, pass `--core`. Children then keep the
runner's own dumpable flag and core limit, so raise the limit first:

```bash
ulimit -c unlimited
$BIN --core -f 'crashing_test'
```

### Differential tests

`ritzunit/difftest.ritz` runs a reference implementation and ours on the same
argv, stdin, environment and a scratch working directory of their own, then
compares exit status, stdout, stderr and any files each leaves behind. It is
for Deckard against `git`, Rythoz against CPython, z8 against `node`, and
`ssh-keygen` against OpenSSH.

```ritz
import ritzunit.difftest

[[test]]
fn version_matches_git() -> i32
    match reference("git")
        Missing(why) =>
            # Absent, not wrong: honest skip, never a pass.
            return skip(why.as_view())
        Found(ref) =>
            var ours: Command = program("./deckard")
            ours.arg("--version")
            ref.arg("--version")
            let norm = timestamps()
            var case: Case = case_new(ref, ours)
            run_pair(@case, @norm)
```

- A mismatch prints a unified diff per stream or watched file, with the
  normaliser named. `run_pair` returns 1; a match returns 0.
- References come from an explicit table (`git`, `python3`, `node`,
  `ssh-keygen`), overridden by `RITZ_REF_GIT`, `RITZ_REF_CPYTHON`,
  `RITZ_REF_NODE`, `RITZ_REF_SSH_KEYGEN`. Nothing is found on `PATH` by
  default.
- A normaliser is a trait value (no closures): `identity()`, `timestamps()`,
  `temp_paths()`, `object_ids()`, `addresses()`, or `all(a, b)` to chain two.
- A test that returns `skip(reason)` (status 77) is reported SKIPPED with its
  reason: neither a pass nor a failure. `./rz test` prints the count.

## Snapshot tests

A snapshot (golden-file) test compares a value the program under test
produces — a parser tree dump, a diagnostic, a rendered document — against a
file checked in beside the test, so a change shows up as a reviewable diff
instead of a hand-written expectation that drifts.

```ritz
import ritzunit.snapshot_assert

[[test]]
fn test_dump_tree() -> i32
    assert_snapshot("tree", dump(@ast))
    0
```

The file is `test/snapshots/<test>/<name>.snap`, relative to the package
root. It holds a header naming the test, then the expected text with LF line
endings:

```text
# ritzunit snapshot: test_dump_tree/tree
(module
  (expr 1))
```

- A mismatch fails the test with a unified diff of the expected file against
  the actual text. CRLF is normalised to LF before comparing, so a file is
  the same on every platform.
- A missing file is a failure too: CI never blesses its own output.
- `./rz test <project> --update-snapshots` writes the snapshots that changed
  (and the missing ones), then lists each file it wrote.
- A file under `test/snapshots/<test>/` that the test never uses is reported
  as a stale snapshot. Nothing is deleted for you.

## Fuzzing

Ritzunit also drives fuzzing (AGAST #5230). A fuzz target is a function
declared the way a test is, carrying `[[fuzz]]`, in a file under the
package's `fuzz/` directory:

```ritz
import ritzlib.json { json_parse }
import ritzlib.span { Span }
import ritzlib.strview { StrView }

[[fuzz]]
fn fuzz_json_parse(input: [u8]) -> i32
    let text: StrView = input.as_strview()
    match json_parse(text)
        Ok(_) => pass
        Err(_) => pass
    0
```

A target takes exactly one `[u8]` input and returns an integer or nothing.
It must return 0 for every input: the return value says "this input is
wrong", and the fuzz driver counts a non-zero result, a signal (a crash, an
overflow stop), a deadline overrun or the memory cap as a **finding**.

```bash
./rz fuzz <project> [target] [--runs N] [--seed S] [--time T]
```

`fuzz/<target>.ritz` declares the targets; `fuzz/<target>/` holds the data:

```
fuzz/json.ritz              the target(s), compiled in fuzz mode
fuzz/json/corpus/*          seed inputs, and the regression corpus
fuzz/json/crashes/*.bin     findings, minimised, kept as regressions
fuzz/json/dict              optional tokens, one per line
```

The campaign is deterministic: edge indices are a stable hash of the source
location, so the same seed and target produce the same execution sequence,
the same edge count and the same admitted inputs, and a finding is
reproduced by rerunning the printed seed. Each execution runs in a forked
child with `RLIMIT_AS` (`--mem`, default 256 MiB) and a deadline, so a hang
or an unbounded allocation is a finding rather than a dead campaign. The
deadline (`--timeout`, default 1000 ms) is the child's CPU time, so a busy
host cannot turn a passing input into a timeout; a child that blocks is
stopped by a wall-clock guard at ten times it. A child killed at its deadline
is a finding whose edges are not counted: where it stopped is not
reproducible.
Every finding is delta-minimised and written to `crashes/`; the name is a
hash of the contents, so replaying a finding does not duplicate it.
`--runs` is executions per target, `--time` is a campaign deadline in
seconds.

Since AGAST #5256 the campaign is coverage-guided. A fuzz build counts every
basic-block edge: the driver maps the table shared, and the forked child
enables counting just before it runs the target, so only the target's
execution is measured. An input that reaches an edge no earlier execution
did is kept in `corpus/` (a content-named file) and becomes a base for later
mutations, replacing the older one-in-eight random admission. The compiler
emits no counters outside fuzz mode, so normal builds and test binaries are
unchanged.

`--compiler ritz1_bootstrap` (or `ritz1`) builds the same
coverage-guided binary with a ritz1 compiler. On this tree, from the two seed
inputs:

```bash
./rz fuzz projects/ritz json --runs 20000 --seed 424242
fuzz: fuzz_json_parse: 20000 execution(s), 0 finding(s), 610 edge(s), 56 new-coverage input(s)
```

`./rz test <project>` replays every file in `corpus/` and `crashes/` with no
mutation and fails the package if one misbehaves. That is the CI half: the
campaign is a tool you run, the replay is a regression test that runs every
time.

## Benchmarking

Ritzunit also drives benchmarks (AGAST #5249). A bench is a function declared
the way a test is, carrying `[[bench]]`, in a file under the package's
`bench/` directory. It takes one `b: @&Bencher` and returns nothing (an
integer is ignored):

```ritz
import ritzlib.span
import ritzlib.cpu { black_box }
import ritzunit.bench { Bencher, iter_batched }

fn sum_100()
    var total: i64 = 0
    for i in 0..100
        total += i
    black_box(total)

fn make_size() -> i64
    64

fn fill(n: i64)
    var total: i64 = 0
    for i in 0..n
        total += i
    black_box(total)

[[bench]]
fn sum_first_hundred(b: @&Bencher)
    b.iter(sum_100)

[[bench]]
fn fill_a_sized_buffer(b: @&Bencher)
    iter_batched<i64>(b, make_size, fill)
```

Ritz has no closures, so a routine is a named `fn()`. `b.iter(f)` times `f`
in batches; `iter_batched(setup, routine)` runs `setup` before each timed
call, outside the timed span, so making the input is not part of the
routine's cost. `black_box(x)` (`ritzlib.cpu`) passes a value through an inline-asm barrier
the optimiser cannot see through.

The driver warms up once, then sizes each sample from a probe call so it
takes about a millisecond, and samples until the timed work reaches the
budget (50 ms by default, `--time MS`). A sample's value is its batch's
elapsed time divided by the batch size, in nanoseconds per call. The report
gives median, p95, min, MAD and ops/s, all from the monotonic clock, or
with `--clock cpu` from the bench thread's CPU time; `--json` adds
`total_ns`, the timed calls together on the same clock. A figure checked
against a fixed floor uses the CPU clock: on a shared host the monotonic
clock also counts the time other processes hold the CPU, so the floor
would measure the host's load. The CPU clock does not count work a routine
hands to another thread.

```bash
./rz bench <project> [filter] [--time MS] [--clock wall|cpu]
./rz bench <project> --save v1
./rz bench <project> --compare v1 --threshold 10%
```

`--save NAME` writes `bench/NAME.json`; `--compare NAME` reads it and exits
non-zero when a bench's median is more than `--threshold` (default 10%)
slower. A bench new to the saved file is reported, not failed. The output
format is deterministic: `bench <file>/<name>: <median> ns/op ...` per line.

`./rz test <project>` compiles every bench and runs it once, untimed, as a
smoke test: a bench that no longer builds or traps fails the package.
Bench mode is ritz0's; a `[[bench]]` function is an ordinary function when
compiled any other way.

## Dependencies

- `ritzlib` - Standard library

## Status

Runs every `./rz test` of every package under ritz0. ritz1 does not emit the test table yet (tracked in AGAST).

## License

MIT License - see LICENSE file
