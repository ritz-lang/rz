# rz

The workspace CLI, written in Ritz — the Ritz-native port of `./rz`.
("rz in rz", like "bash in bash" but better.)

The root `./rz` is a thin POSIX-sh dispatcher (epic #5095, R3 #5101). It
reads `tools/rz-routes` and, per command, runs either this binary (`native`)
or the Python `rz0` at the workspace root. Today `list`, `clean`, `--help`
and `--version` are native; `build`, `test` and `run` still run `rz0` and
will flip to native as the parity harness (`test/`, R2 #5100) passes for
them. An unlisted command defaults to `rz0`.

This project was named `projects/rzrz` until the Ritz one took the `rz`
name. The `rzrz` binary in this package is a one-release alias for the old
name and goes away after this release.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

The workspace CLI at the monorepo root (`./rz`) used to be a Python script.
Ritz now has its own `rz` for the commands whose parity is proven, so that
the tool which builds the ecosystem is itself built by the ecosystem.
It is the subject of
[`docs/STACK_MATRIX.md`](../../docs/STACK_MATRIX.md), which tracks the
compiler bootstrap layering.

The project is deliberately small: two source files (`src/main.ritz`, the
commands; `src/args.ritz`, `parse_args`), one test file
(`test/test_args.ritz`, which calls `parse_args` on real argv vectors),
`test.sh`, and `ritzlib` as its only dependency.

## Parity harness

`test/parity.py` (AGAST #5100, epic #5095) is the gate on the routing flip:
it runs a command through the Python `rz0` and the Ritz `rz`, each in a fresh
copy of a tiny workspace from `testdata/fixtures/`, and compares exit status,
normalised stdout/stderr and the files produced. `test/parity-cases.txt` lists
the cases; a slice appends the command it is about to flip from `rz0` to the
Ritz `rz`, and `tools/rz-routes` flips it once the harness passes. From the
repository root:

```bash
python3 projects/rz/test/parity.py ./rz0 projects/rz/build/debug/rz --list
python3 projects/rz/test/parity.py ./rz0 projects/rz/build/debug/rz
```

## Build

```bash
# From the monorepo root. `./rz` sets RITZ_PATH itself; build runs rz0,
# which sees the project as `rz`.
./rz build rz
# Produces projects/rz/build/debug/rz (and the rzrz alias)

# Build it with the self-hosted compiler. The `clean` is REQUIRED —
# without it `--compiler` silently reuses the ritz0 build (AGAST #1360).
./rz clean rz && ./rz build rz --compiler ritz1

# Or with ritz1 compiled by itself
./rz clean rz && ./rz build rz --compiler ritz1_selfhosted

# Tests
./rz test rz             # test/test_args.ritz, then test.sh (CLI + dispatcher)
```

All four commands above were measured at exit 0 on 2026-09-12 (as `rzrz`);
they are re-measured for `rz` when the project is smoke-checked.

## Usage

You do not run this binary by hand: `./rz` runs it for the native routes.

```bash
./rz list                  # native
./rz --help                # native
./rz --version             # native
./rz build <project>       # rz0
./rz test <project>        # rz0
./rz run <project> -- args # rz0
./rz clean <project>       # native
```

`--help` reports:

```
rz - Unified workspace CLI for the Ritz ecosystem

Usage:
    rz build [PROJECT]          Build a project (or all with --all)
    rz test [PROJECT]           Test a project (or all with --all)
    rz run PROJECT [-- ARGS]    Build and run a project
    rz list                     List all projects in workspace
    rz clean [PROJECT]          Remove build artifacts (or all with --all)

Options:
    --all                       Apply to all projects
    --release                   Build with release profile
    --help, -h                  Show this help message
    --version, -V               Show version information

build/test/run run `python3 ./rz0` (with --compiler ritz1) from
the workspace root; clean runs natively.
```

## Remaining limitation: some commands re-enter Python

This binary does **not** compile anything yet. `build`, `test` and `run`
each run `python3 ./rz0` with the child on its own stdin/stdout/stderr, and
exit with the child's status. `clean` no longer does: it reads only
`rz.toml`'s `[workspace].members`/`[workspace].exclude` and removes
`projects/<id>/build` itself (AGAST #5102, `src/workspace.ritz`).

| native rz                          | runs                                                 |
|------------------------------------|------------------------------------------------------|
| `build <p> [--release]`            | `./rz0 build <p> --compiler ritz1 [--release]`       |
| `build --all`                      | the above, once per `projects/*/ritz.toml`           |
| `test <p>` / `test --all`          | `./rz0 test <p>\|--all --compiler ritz1`             |
| `run <p> [--release] [-- ARGS]`    | `./rz0 run <p> --compiler ritz1 [--release] [-- ARGS]` |
| `clean <p>` / `clean --all`        | nothing: native (removes `projects/<id>/build`)      |

Before #2790 `build` read the child's stdout to EOF and only then its
stderr, through pipes: a child writing more than a pipe's worth (64 KiB) to
stderr hung it. Inherited stdio can't; `test.sh` pins it with 1 MiB.

`build`, `test` and `run` without a project (`run` takes no `--all`) are an
error and spawn nothing; `clean` without a project or `--all` is an error too.

So two things that are easy to assume are not true:

1. **It is not fully Python-free yet.** `build`, `test` and `run` require
   `python3` and `rz0` to be present, and must be run from the workspace
   root so `./rz0` resolves. `clean` needs neither.
2. **It does not drive `ritz1_selfhosted`.** It hardcodes `--compiler ritz1`.
   Running `./rz build <project>` measures the ritz1 column a second time.
   For the self-hosted column use
   `./rz clean <project> && ./rz build <project> --compiler ritz1_selfhosted`.

`test`, `run`, `clean` and `compare` used to print "Testing project: X" (and
so on) and exit 0 having done nothing; #2460 made them exit 1, #2790
implemented them by delegation, and #5102 made `clean` native. `compare` went
with `./rz compare` (AGAST #1836), which was dead code. `test.sh` pins every
exit code, clean's output and removed paths against a fixture workspace, the
exact argv each delegating command hands `./rz0`, the parity harness, and the
root dispatcher's routing, caching and no-fallback.

## Dependencies

- `ritzlib` (`../ritz/ritzlib`)
- `python3` and `rz0`, at runtime for `build`/`test`/`run`; `clean` needs
  neither (see above)

## Status

**Working as a CLI front-end, not yet as a compiler driver.** It builds with all
three compiler stages and its tests pass. Making it a genuine third orchestrator
means compiling directly instead of spawning `python3 ./rz0`, and accepting a
compiler selection rather than hardcoding ritz1 — that is the rest of epic
#5095 (R5–R11).

## License

MIT License - see LICENSE file
