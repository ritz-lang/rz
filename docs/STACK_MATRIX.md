# Stack matrix — bootstrap layering

## The three compiler stages

| Stage | Binary | Built by | How to build it |
|---|---|---|---|
| **ritz0** | Python source (`projects/ritz/ritz0/`) | (interpreted — nothing to build) | n/a |
| **ritz1_bootstrap** | `projects/ritz/ritz1/build/ritz1_bootstrap` | ritz0 | `make -C projects/ritz/ritz1 ritz1_bootstrap` |
| **ritz1** | `projects/ritz/ritz1/build/ritz1` | ritz1_bootstrap | `make -C projects/ritz/ritz1 bootstrap` |

`make -C projects/ritz/ritz1 verify` checks that both Ritz-built binaries
compile a program. Verified exit 0 on 2026-09-12.

## The build tool

- **`rz`** — the workspace CLI, a Ritz program at `projects/rz/` (epic
  #5095). `./rz` runs it. It builds, tests, runs, lists and cleans packages
  itself, and selects the compiler with
  `--compiler {ritz0,ritz1_bootstrap,ritz1}` (default `ritz1`).
- **`rz0`** — the Python bootstrap of `rz`, at the workspace root. It builds
  `rz` on a fresh clone and serves the commands `rz` does not implement yet
  (those `tools/rz-routes` does not list: cache, pack, install, uninstall).
  That list shrinks to nothing, and `rz0` goes with it.

`rz` still runs Python in two places: `--compiler ritz0` is the Python
compiler, and `rz test` builds each test harness with `projects/ritz/build.py`
(`projects/rz/README.md`, "Native test").

## How to run the stack matrix

The `./rz clean` is **required** in columns 2 and 3 — see "The `--compiler`
cache defect" below. Without it the build is a no-op that still prints success.

```bash
# Column 1 — ritz0 (Python).
./rz clean <project> && ./rz build <project> --compiler ritz0

# Column 2 — ritz1_bootstrap (Ritz, compiled by ritz0).
./rz clean <project> && ./rz build <project> --compiler ritz1_bootstrap

# Column 3 — ritz1 (ritz1_bootstrap compiled by itself).
./rz clean <project> && ./rz build <project> --compiler ritz1
```

Confirm which compiler actually ran by checking that the matching per-compiler
dependency cache gained entries — this is the only reliable signal:

```bash
python3 - <<'EOF'
import json
for c in ('.ritz-cache', '.ritz-cache-ritz1_bootstrap', '.ritz-cache-ritz1'):
    d = json.load(open('projects/ritz/' + c + '/deps.json'))
    print(c, len([k for k in d if 'zeus' in k]))
EOF
```

Name the compiler in every column: the default is `ritz1`, so a bare
`./rz build <project>` is column 3, not column 1.

## The `--compiler` cache defect (AGAST #1360)

**`./rz build <project> --compiler ritz1_bootstrap` silently does nothing if the project
was last built with ritz0.** It exits 0 and prints the success tick for every
binary, but nothing is recompiled.

Reproduced 2026-09-12 on both the `rz` project (then named `rzrz`) and `zeus`.
To see it, start from a
ritz0-built state — that is the precondition, and it is the state you are in
after any ordinary `./rz build`:

```bash
./rz clean rz && ./rz build rz             # ritz0 build, exit 0
stat -c %Y projects/rz/build/debug/rz      # note the mtime

./rz build rz --compiler ritz1_bootstrap               # exit 0, prints "✓ .../rz"
stat -c %Y projects/rz/build/debug/rz      # UNCHANGED — nothing recompiled
python3 -c "import json; d=json.load(open('projects/ritz/.ritz-cache-ritz1_bootstrap/deps.json')); \
            print(len([k for k in d if 'rz' in k]))"   # 0
```

The per-compiler dependency cache (`.ritz-cache-ritz1_bootstrap/deps.json`) gains no
entries, proving ritz1_bootstrap never ran. The ritz0 cache (`.ritz-cache/deps.json`) has
the entries instead. The binary on disk is a ritz0 build wearing a ritz1_bootstrap label.

**Workaround:** `./rz clean <project>` first. With a clean, the compile really
happens and the cache fills in:

```bash
./rz clean zeus && ./rz build zeus --compiler ritz1_bootstrap     # exit 0
# .ritz-cache-ritz1_bootstrap zeus keys: 0 → 10
```

Until #1360 is fixed, **treat any `--compiler ritz1_bootstrap` or
`--compiler ritz1` result that was not preceded by `rz clean` as
meaningless**, including results recorded in this file's history.

## Language matrix (separate, runs per-test)

```bash
make -C projects/ritz matrix-full       # 53 tests × 3 compilers, ~35s
```

This runs `tools/run_regression_matrix.py`, which exercises ritz0, ritz1_bootstrap and
ritz1 on the language regression suite. It does **not** exercise the
application stack (valet, zeus, etc.).

Measured 2026-09-12, exit 0:

| Compiler | Result |
|---|---|
| ritz0 | 53/53 |
| ritz1_bootstrap | 52/53 |
| ritz1 | 52/53 |

The one failure is `test_issue_float_coercion` — the Ritz compilers have no float method
dispatch (**AGAST #1370**) — and it is explicitly excused for both ritz1_bootstrap and
ritz1, which is why the gate prints green. Exit 0 here does not mean
53/53 on every stage.

## Current state

Every cell below was measured on 2026-09-12 by running
`./rz clean <project>` immediately followed by
`./rz build <project> --compiler <stage>`, and the exit status of the build
command itself was checked. Without the `clean` these numbers are worthless —
see #1360 above.

On that date `./rz build` was the Python tool now named `rz0`, and its
`--compiler ritz1` was the column-three tool.

| Project | ritz0 | ritz1_bootstrap | ritz1 |
|---|---|---|---|
| zeus | ✅ exit 0 | ✅ exit 0 (10 cache entries written) | ✅ exit 0 (10 cache entries written) |
| rz | ✅ exit 0 | ✅ exit 0 | ✅ exit 0 |
| spire | ✅ exit 0 | ✅ exit 0 | ✅ exit 0 |
| valet | ✅ exit 0 | ❌ exit 1 | ❌ exit 1 |
| nexus | ✅ exit 0 | ❌ exit 1 | ❌ exit 1 |
| mausoleum | ✅ exit 0 | ❌ exit 1 | ❌ exit 1 |
| tome | ✅ exit 0 | ❌ exit 1 | ❌ exit 1 |

`spire` is `test_only = true` with no `[[bin]]`, so all three of its cells are
"nothing to build" — green, but not evidence of anything.

Failure causes, ritz1_bootstrap and ritz1 identically (the self-compiled
binary reproduces its parent's gaps, which is expected):

| Project | Failure |
|---|---|
| valet | ritz1's parser rejects 3 top-level `const` array items in `projects/cryptosec/lib/aes.ritz` (`cannot parse item starting at 'const SBOX'`), then refuses to emit a partial module. 7 source files fail. |
| nexus | `ritz1 cannot emit: cannot determine receiver type for method call` ×4, plus `unknown identifier 'scan_rebuild_callback'` (function pointer taken by name). |
| mausoleum | Same two classes: 4 unresolved method receivers, plus `unknown identifier 'handle_task_event'`. |
| tome | `unknown identifier 'handle_connection'` — function-pointer-by-name again. |

So the remaining blockers are three ritz1 gaps, not four project bugs:
top-level `const` array parsing, method-receiver type inference, and taking a
function's address by bare identifier.

An earlier revision of this table recorded `zeus: blocked — rz needs
Span$u8→i64 fix to build with ritz1` in the selfhosted column. That is
superseded: `rz` builds with ritz1_bootstrap *and* with ritz1 today
(exit 0 each, after `rz clean`), and zeus is green in all three columns. The
entry was also mis-framed — zeus's selfhosted column never depended on it,
because `./rz build --compiler ritz1` drives it directly.

## Why three columns matter

Each column proves a different invariant:

- **ritz0 column** — sanity baseline. The reference Python compiler must work;
  everything downstream depends on it.
- **ritz1_bootstrap column** — proves the self-hosted compiler is functionally correct.
  ritz1_bootstrap ≡ ritz0 on the application stack.
- **ritz1 column** — proves the bootstrap is closed. If ritz1_bootstrap can
  recompile itself and that binary (ritz1) in turn compiles the stack identically, we
  have a fixed point. This is the canonical "you can throw the Python away"
  milestone. "Throw the Python away" also needs `rz0` gone: `rz` still falls
  to it for the commands it does not implement yet, and builds test harnesses
  with `build.py` (epic #5095).

When a future task spec says "build the stack matrix", it means **all three
columns** for **all stack projects**, not just the language regression matrix.
Three things stand between here and there:

1. **AGAST #1360** — `--compiler` must invalidate the cache so results are
   trustworthy without a manual `rz clean`.
2. **Three ritz1 gaps** — top-level `const` array parsing, method-receiver type
   inference, and function-address-by-bare-identifier. These are what block
   valet, nexus, mausoleum and tome in columns 2 and 3.
3. **`rz` serving every command itself**, with no `rz0` and no `build.py`,
   if the goal is a Python-free build tool rather than just a Ritz-language one.
