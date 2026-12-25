# Validation Workflow

**How to verify a change without burning 5 minutes on every iteration.**

This document defines the canonical commands for validating Ritz changes at four
escalating levels of thoroughness, what each one actually checks, and which one
you should be running for any given task. It exists because previous debugging
sessions have spent **50+ minutes per iteration cycle** running redundant
full-bootstrap rebuilds when an incremental rebuild would have taken 30 seconds.

If you find yourself reaching for `make clean` to "make sure it works": stop.
Read the rules below first.

---

## The four validation levels

Pick the **lowest** level that actually exercises the surface you changed. Going
higher just wastes time.

| Level | Command (run from `projects/ritz/`) | Time | Use when |
|---|---|---|---|
| **1. Quick** | `make -C ritz1 ritz1_bootstrap && python3 tools/run_regression_matrix.py --compiler ritz1_bootstrap --tests <pattern>` | 5–15 s | Inner-loop iteration on a single failing test |
| **2. ritz1_bootstrap full** | `make matrix` | 30–60 s | Pre-commit, no self-hosting concerns |
| **3. Full matrix** | `make matrix-full` | 4–5 min | Pre-push, OR after touching anything that affects ritz1_bootstrap's own codegen |
| **4. Pristine** | `make -C ritz1 clean && make -C ritz1 bootstrap && python3 tools/run_regression_matrix.py` | ~5 min | Debugging "is this real or stale build?" — last resort |

Every `make ... ritz1-bootstrap` accepts `SEED=<toolchain key>`: stage 1 is
then built by the published compiler named by that key instead of ritz0, and
the stage-2 == stage-3 check follows (AGAST #5073). `SEED=auto` (the default)
uses the newest published seed the host can resolve, else ritz0;
`SEED=ritz0` is the recovery path when a published seed is bad. A seeded
build moves the toolchain key off ritz0, so an ritz0 edit no longer forces a
rebuild. `docs/TOOLCHAIN.md` has the resolution order and the release tier's
`seed-cross-check.sh`.

**Default cadence**: stay at level 1 until your change passes for the test you're
working on. Run level 2 once before committing. Run level 3 once before pushing
(or whenever you touch anything that shows up in `ritz1_bootstrap`'s own compiled output).
Level 4 is for genuine "I don't trust the build state" moments and should be
rare.

### What each level checks

- **Quick (level 1)** — Builds `ritz1_bootstrap` incrementally (only files whose
  source changed), then runs a regex-filtered subset of the regression matrix
  against `ritz1_bootstrap` only. Catches almost all regressions you'd care about during inner-loop
  work.
- **ritz1_bootstrap full (level 2)** — Same incremental `ritz1_bootstrap`
  build, then runs the full matrix (every `[[test]]` fn in `ritz0/test/`)
  against `ritz1_bootstrap`. Skips selfhost. Catches anything the filtered
  level 1 would miss.
- **Full matrix (level 3)** — Incremental `ritz1_bootstrap` rebuild **and**
  incremental `ritz1` rebuild, then runs every test fn against all three
  compilers (ritz0, ritz1_bootstrap, ritz1). Catches "ritz1_bootstrap itself
  miscompiles its own source" bugs.
- **Pristine (level 4)** — `make clean` + full bootstrap + matrix. Only useful
  when the build itself is the suspect.

---

## Hard rules

These are not suggestions:

1. **Never `make clean` to "make sure it works."** Make's dependency tracking
   is correct. If incremental gives different results from clean, that is a
   Makefile bug to file and fix, not paper over.
2. **Build `ritz1_bootstrap` with `make -C ritz1 ritz1_bootstrap`.** It is the only build path
   (`ritz1/compile.sh`, which recompiled every file each time, was deleted
   by AGAST #3912).
3. **Don't bootstrap selfhost unless you actually need to.** Self-hosting takes
   3+ minutes (ritz1 compiling itself is ~5× slower per file than ritz0). If
   your change can't possibly affect `ritz1_bootstrap`'s own compiled output (for
   example, you're only adding a grammar rule that the compiler's source doesn't use),
   skip it.
4. **Never hand-edit `ritz1/src/parser_gen.ritz`.** The grammar (in
   `grammars/ritz1.grammar`) is the source of truth. Edit the grammar, then
   regenerate by building `tools/ritzgen` and running it against the grammar
   (`make regen-check` builds it for you) and copying the output. `make
   matrix` and `make matrix-full` run `make regen-check` automatically and
   refuse to run the matrix if drift is detected — but you can also run `make
   regen-check` directly any time to verify.
5. **Never change documented syntax without running `make check-doc-examples`.**
   Every fenced ` ```ritz ` block in the four documents listed in the Makefile's
   `DOC_EXAMPLE_DOCS` is compiled by ritz0 on every build. This rule exists
   because we once shipped a *bespoke migration diagnostic* — "Legacy `&T`
   reference syntax is no longer supported" — while the document that taught
   `&T` sat unchanged for seven months (AGAST #1311). Changing a diagnostic is
   the moment to check what documents that construct.

---

## Reproducible builds

`make repro-check` proves the compiler is deterministic before M1.6 tries the
same build on Harland (AGAST #5187). It extracts the commit twice with
`git archive`, at two absolute paths of different lengths, and builds each
with a different `HOME`, `TMPDIR`, locale, `-j` and environment order, each
against a private artifact store so nothing is served from a warm cache. It
then compares, byte for byte:

- the compiler build (`make ritz1-bootstrap`): ritz0's `.ll`, the objects
  clang made from them, and the linked `ritz1_bootstrap` / `ritz1*` binaries;
- a freestanding Harland artifact (`./rz build projects/harland --compiler
  ritz1`), whose objects come from rllvm and whose binary is
  linked by rld: every kept `.ll` and `.o`, `harland.elf`, `BOOTX64.EFI`,
  `HWINV.EFI`.

Every difference is a compiler bug, not something the check skips. The
categories to expect are hash-map iteration order, timestamps, absolute
paths in symbols or debug info, and uninitialised padding. `tools/
repro_check.py`'s docstring lists exactly which paths are compared, and the
build metadata that is not (`*.d`, `*.manifest.json`: they record their
inputs by design).

It builds the compiler twice, so it is a **nightly** check, not a
`make ci-local` step. Run it before changing anything that emits IR, symbols
or debug info, or when a cross-host byte comparison (M1.6b) starts failing:
the Linux half should be clean first.

---

## Documentation examples

`make check-doc-examples` extracts every fenced ` ```ritz ` block from the
language documentation and compiles it with ritz0, the reference compiler. It
takes about 15 seconds and gates in CI's `compiler-suites` job.

"Compiles" means ritz0 exits 0 **and** the `.ll` it wrote parses and passes
LLVM's verifier (AGAST #1358). A block whose IR is invalid fails as a
compiler bug. Before this check the documented `token.kind == TokenKind.Ident`
idiom passed for seven months while emitting `icmp` on a struct, which only
clang rejected.

The fence info-string is the block's contract:

| Fence | Meaning |
|---|---|
| ` ```ritz ` | top-level items; must compile |
| ` ```ritz body ` | statements; wrapped in a function, then compiled |
| ` ```ritz expect-error="…" ` | must *fail*, with that text in the diagnostic |
| ` ```ritz no-compile="reason" ` | not compiled; reason mandatory and printed |

Two of those are load-bearing in a way worth spelling out:

- **`expect-error` does not skip.** A block that demonstrates a mistake asserts
  the mistake, including *which* diagnostic it produces. If the compiler ever
  starts accepting that block, the build goes red and someone reads the prose.
- **`no-compile` is deliberately awkward.** The reason is mandatory, must be a
  sentence, and every one is printed on every run — the set of exemptions is
  visible rather than filed away somewhere nobody opens. An opt-out that is easy
  and unlabelled becomes the next allowlist nobody prunes.

Adding a document to `DOC_EXAMPLE_DOCS` in the Makefile is how it becomes
load-bearing. There is deliberately no mechanism for exempting a whole file.

---

## Real measured timings (for reference)

A hand-copied snapshot from the green-matrix push, kept for its matrix rows
only. **Don't update the compiler rows by hand: measure.** `bench/compile.sh`
(see `bench/README.md`) times ritz1 from clean, the bootstrap, and cold and
warm project builds under each of ritz0, ritz1_bootstrap and ritz1, and
records the git HEAD and compiler hashes the numbers belong to:

```sh
bench/compile.sh --compiler ritz0,ritz1 --repeat 3 --json /tmp/compile.json
```

| Operation | Time |
|---|---|
| `make -C ritz1 ritz1_bootstrap` from clean | 42 s |
| `make -C ritz1 bootstrap` (ritz1 already built) | 3 m 6 s |
| One ritz1 source file via ritz0 (`emitter.ritz`, 1700 lines) | 2.4 s |
| One ritz1 source file via **ritz1** (same file) | 12.4 s |
| Full matrix (no rebuild) | 1 m 1 s |
| Matrix ritz0 only | 14 s |
| Matrix ritz1 only | 24 s |
| Matrix selfhost only | 33 s |
| `--rebuild --tests <pattern>` (nothing changed) | 6.4 s |

The 5× ritz1-vs-ritz0 per-file gap is the underlying bottleneck (the
"Cold ×ritz0" column of `bench/compile.sh` tracks it per project). Until that's
addressed the workflow optimisations above are the difference between "5 min
per cycle" and "30 s per cycle."

---

## Measuring the parse phase

`RITZ1_PARSE_ONLY=1` (or `--parse-only` on the command line) lexes and parses
the input and its imports, each file once, then stops before anything reads
the AST. It prints the wall time and the counts to stderr and exits 0, writing
no `.ll` and no sig:

```sh
RITZ1_PARSE_ONLY=1 ritz1/build/ritz1_bootstrap ritz1/src/main.ritz -o /tmp/parse-only.ll
# ritz1 parse-only: path=ritz1/src/main.ritz lex_ns=781827 parse_ns=497874162 files=179 lexes=179 parses=179
```

Both numbers come from `ritzlib.timer`'s `CLOCK_MONOTONIC` clock. `lex_ns` is
`tokenize` on the input file; `parse_ns` is `closure_scan`, which lexes the
imports, plus `parse_program`, so it covers the whole import closure. `files`
is the size of that closure, and `lexes` and `parses` how many files were lexed
and parsed: the three are equal, since each file is read once.

To reproduce a #4374-style before/after measurement:

```sh
cd projects/ritz
# Build ritz1 at the base commit and at the change (two worktrees, or
# `git checkout` one at a time), then run the same command under each:
for i in 1 2 3; do
  RITZ1_PARSE_ONLY=1 ritz1/build/ritz1_bootstrap ritz1/src/main.ritz -o /tmp/parse-only.ll
done
```

Compare the medians of `parse_ns`; `lex_ns` isolates the lexer. Because the
mode is off unless the variable or flag is set, it cannot affect a normal
build.

Two details make the measurement repeatable:

* The mode **skips the sig fast path** (`check_source_unchanged`), so an
  unchanged source is parsed rather than reported as `Skipped (unchanged)`.
  It writes no sig either, so measuring cannot perturb the next build.
* A source that parses but would be refused later (by a Sema check, say)
  exits 0 here. That is the point: the post-parse phases are not measured.
  The behaviour is pinned by `ritz0/test_ritz1_parse_only.py`.

---

## Common pitfalls

### "I added debug `eprint` statements and the matrix takes 50 minutes"

Don't `make clean`. After editing one source file (typically
`ast_helpers.ritz`), Make's incremental rebuild will only:

1. Recompile that file via ritz0 (~2 s)
2. Recompile via ritz1 for selfhost (~12 s)
3. Re-link both `ritz1_bootstrap` and `ritz1`

Total: ~30 s. The matrix run then adds ~1 minute. Five-minute total per
iteration, not fifty.

### "I edited a grammar rule. Do I need to regenerate the parser?"

If you edited `grammars/ritz1.grammar`, **yes**:

```
python3 build.py build tools/ritzgen
tools/ritzgen/build/debug/ritzgen grammars/ritz1.grammar \
    --output-dir /tmp/regen_test
cp /tmp/regen_test/parser.ritz ritz1/src/parser_gen.ritz
```

Make doesn't yet track `.grammar` → `parser_gen.ritz` as a dependency. (TODO:
add a `make regen-parser` target and a Makefile rule that triggers it
automatically when the `.grammar` is newer.)

### "I changed `ast_helpers.ritz` but selfhost still has old behavior"

You're running an old `ritz1` binary. Either:

- Run level 3 (`make matrix-full`) — rebuilds selfhost incrementally, or
- Manually: `make -C ritz1 bootstrap`

The selfhost binary doesn't auto-rebuild from `make -C ritz1 ritz1_bootstrap` (which only
rebuilds `ritz1`).

### "ritz0 fails on a file the rest of the build needs"

Almost always a regression in `tools/ritz_lint`, or a missing import in the
file. Run `python3 ritz0/ritz0.py <file>.ritz -o /tmp/x.ll --no-runtime` in
isolation and read the error. Don't escalate to level 3 or 4.

### "Clean and incremental give different matrix results"

This is always a bug, never something to work around by cleaning. Make's
dependency graph is correct and ritz1's caches are keyed to agree with it.

Historically (AGAST #1279) it meant ritz1's file-level fast path was serving
`.ll` output produced by a *previous* ritz1. The cache key was source hash +
`.ll` mtime, neither of which mentions the compiler, so rebuilding ritz1 left
every `<src>.ritz.sig` advertising IR from the binary that had just been
replaced. Symptoms were spectacular and entirely fictional — an incremental
`make matrix-full` failing with `PHI node entries do not match predecessors`
on a tree whose emitter bug was already fixed, and a `ritz1 0/50`
"NUL-byte miscompilation" that never reproduced from clean. Both were the
cache talking, not the compiler.

The sig now carries a `compiler_hash` (FNV1a-64 of `/proc/self/exe`, the
target OS and the import search path) and ritz1 refuses to reuse anything —
including the `module_ir` splice that re-materialises a deleted `.ll` — unless
it matches the running binary. Since AGAST #1807 it also records
`import_hashes` for every transitive import, so a struct change in an
imported module invalidates its importers, and sigs no longer live beside the
source: each compiler keeps its own under
`$RITZ_CACHE_DIR` (default `~/.cache/ritz`) `/<compiler>/<abs source path>.sig`,
so ritz0, ritz1_bootstrap and ritz1 stop evicting each other. The binary's
content hash is memoized beside them in `/<compiler>/exe-id/<dev>-<ino>`,
keyed by its size, mtime and ctime (AGAST #4851), so ritz1 hashes itself once
per build of ritz1 rather than on every run. A relink is a new inode, hence a
rehash; deleting `exe-id/` is always safe. If you
see clean and incremental disagree again, suspect a cache key before you
suspect codegen, and reach for the A/B in
`ritz0/test_fn_cache_compiler_identity.py` rather than `make clean`.

### "The matrix passes locally but fails in CI"

Check that your local `ritz1/build/ritz1_bootstrap` is from the **current** source tree
and not a stale copy. `ls -la ritz1/build/ritz1_bootstrap` and compare its mtime against
`ritz1/src/`. If `ritz1` is older than any source, your level 1/2/3 was lying
to you. Fix: `make -C ritz1 ritz1_bootstrap` again, then re-run.

---

## Integration with `tools/run_regression_matrix.py`

The matrix runner has flags for every level above:

| Flag | What it does |
|---|---|
| (no flags) | Run every `[[test]]` fn in every `ritz0/test/*.ritz` against all 3 compilers (~1 min at -j8) |
| `--compiler ritz1_bootstrap` | Skip ritz0 and selfhost (~24 s) |
| `--compiler ritz1` | Just selfhost (~33 s) |
| `--tests <regex>` | Filter test FILE names (every fn in a selected file runs) |
| `--jobs N / -j N` | Parallel (file, compiler) cells; default min(8, nproc) |
| `--rebuild` | `make -C ritz1 bootstrap` first (incremental — fast unless source changed) |
| `--verbose / -v` | Full diagnostic per failing fn |

What runs, and why it cannot quietly shrink (AGAST #1371): the runner used to
call only the FIRST `[[test]]` fn of each file in a hardcoded 53-name list — 53
of 560 fns. Now every `*.ritz` in `ritz0/test/` is discovered (minus
`NOT_TESTS`, files with nothing to execute), every `[[test]]` fn is its own
unit (`file::fn`, own process), a file with no tests but a `main` runs that
main, and the gate fails if any `[[test]]` line on disk did not become an
executed unit. A file may not have both: the harness strips `main` from a file
with `[[test]]` fns, so that main would be compiled by no gate (AGAST #4043).
Files using ISA extensions the host lacks (`REQUIRES_CPU`) are
reported as skipped, never as passes.

Known failures are `gate = "matrix"` entries in the workspace's
`known-failures/<agast>.toml`, classified by `tools/known_failures.py`. They
are strict-xpass and keyed by compiler and `unit = "file"` or `"file::fn"`. A file-level entry excuses only build failures
(compile/asm/link), which hit every fn at once; a runtime failure needs a
per-fn entry. Each entry cites the AGAST ticket for its root cause.

The `make matrix` and `make matrix-full` targets in the project Makefile wrap
the most common combinations.

---

## When to escalate

Decision tree:

1. **Did your change touch a `ritz1/src/*.ritz` file?**
   → Run level 1 first. Pass? Run level 2 before commit.
2. **Did your change touch the grammar, the parser, or anything `ritz1`'s own
   source uses (parser_gen, ast_helpers, monomorph)?**
   → Run level 3 before pushing.
3. **Did you only touch a `ritzlib/*.ritz` file or a test file?**
   → Level 1 + level 2 are sufficient. Selfhost compiles ritzlib too, but the
   `--rebuild` path picks that up automatically.
4. **Did you only touch ritz0 (Python)?**
   → `cd ritz0 && pytest` plus level 2.
