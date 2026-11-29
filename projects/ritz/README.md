# Ritz

A minimalistic, type-safe systems programming language with ownership semantics and modern ergonomics.

**Part of the [Ritz Ecosystem](docs/ECOSYSTEM.md)**

## Overview

Ritz is a systems programming language designed to be used everywhere - from bare-metal kernel development to high-level web application code. It uses Python-style indentation with no semicolons or braces, static typing with extensive type inference, and Rust-inspired ownership semantics with a simpler surface syntax.

The compiler is developed in three stages: `ritz0` is a Python bootstrap compiler
that implements enough of the language to compile the self-hosted `ritz1`
compiler; `ritz1_selfhosted` is `ritz1` compiled by `ritz1`. All three exist and
are exercised by the regression matrix. `examples/` holds **82** example packages
(directories with a `ritz.toml`) across five tiers — not the "48 graduated
examples" this README claimed for months.

The standard library (`ritzlib`) is co-located with the compiler and provides system calls, I/O, string handling, memory management, collections, async I/O, JSON, and more.

## Features

- Indentation-based syntax - no semicolons, no braces
- Static types with extensive type inference
- Ownership and borrowing without verbose annotations
- One language from kernel to application code
- Self-hosting compiler written in Ritz
- 82 example packages across 5 tiers (`examples/tier1_basics` … `tier5_async`)
- LLVM backend for optimized native code generation
- Bootstrappable - compiler distributed as LLVM IR

## Installation

The compiler lives in the `rz` monorepo; there is no separate `ritz` repository.

```bash
git clone git@github.com:ritz-lang/rz.git
cd rz/projects/ritz
```

`ritz0` is interpreted Python — there is nothing to build, and **no `ritz0` make
target exists**. (`make ritz0` exits 0 printing
`make: Nothing to be done for 'ritz0'` because `make` matches the `ritz0/`
*directory*. That is a false success, not a build.)

```bash
# Build ritz1_bootstrap (self-hosted compiler, compiled by ritz0)
make -C ritz1 ritz1_bootstrap

# Build ritz1_selfhosted (ritz1 compiled by itself)
make -C ritz1 bootstrap

# Confirm both binaries compile a program
make -C ritz1 verify

# Regression matrix across all three compilers (~35s)
make matrix-full

# ritz0 Python unit tests, 58 pytest files (~2 min)
make unit

# Everything: doc examples, unit tests, language tests, every example.
# Slow, and NOT run as part of the 2026-09-12 verification pass — treat its
# outcome as unknown until you run it.
make test
```

`make ritz1_bootstrap` at this level builds the stage-1 compiler (it delegates to
`make -C ritz1 ritz1_bootstrap`). It used to run a `build.py ritz1-tests` lexer suite whose
files had all moved to `docs/archive/`, so it skipped everything and exited 0;
that command was deleted (AGAST #1485).

## Usage

There is no `ritz` executable. The tools are the workspace CLI `./rz` at the
monorepo root and `build.py` here; a project scaffolder (`ritz new`) does not
exist.

```bash
# From the monorepo root (cd ../.. if you followed Installation above)
# — build / test / run any workspace project
./rz list
./rz build ritz
./rz run sage        # `rz run` only works when a [[bin]] is named after the
                     # project; otherwise it exits 1 with
                     # "Could not find binary for '<project>'"

# From projects/ritz — build.py drives packages directly.
# It takes a PATH to the package, never a bare name:
export RITZ_PATH=$PWD
python3 build.py build examples/tier2_stdlib/12_tac   # exit 0
python3 build.py build 12_tac                         # exit 1: "Package '12_tac' not found"

# Test a single package
python3 build.py test examples/tier2_stdlib/12_tac

# Build and test every package (slow — this is what `make examples` runs)
python3 build.py test --all

# Compile and run one file
python3 build.py run examples/tier1_basics/01_hello/src/main.ritz

# Other subcommands
python3 build.py list
python3 build.py cache-status
```

```ritz
import ritzlib.io

fn main() -> i32
    print("Hello, Ritz\n")
    0
```

```ritz
import ritzlib.io

pub fn main(args: Span<StrView>) -> i32
    if args.len < 2
        return 1
    let name: StrView = args[1]
    print("Hello, {name}!\n")
    0
```

## Dependencies

- Python 3.10+ (for ritz0 bootstrap compiler)
- clang/LLVM 20 or newer (for code generation and linking)
- `ld` and `make` (for build orchestration and linking)
- `lld` — only needed for harland's UEFI bootloader, not for the compiler itself

## Status

**Active development.** The bootstrap is closed: `ritz1` builds, it recompiles
itself into `ritz1_selfhosted`, and the regression matrix runs all three stages.
`make -C ritz1 verify` confirms both Ritz-built binaries compile a program.

Don't trust a hardcoded table here — this one claimed "48/48 examples" and
"self-hosting blocked on one example" for months after the bootstrap closed.
Run the gate and read its output:

```bash
make matrix-full
```

Until AGAST #1371 the matrix reported "53/53": it ran only the FIRST
`[[test]]` fn of each of 53 hardcoded files — 53 of 560 test fns. It now runs
every `[[test]]` fn of every file in `ritz0/test/`. Measured 2026-10-04, exit 0:
`ritz0 550/564`, `ritz1 381/564`, `ritz1_selfhosted 381/564` (4 skipped on a
host without SHA-NI). Every failure is listed in `known-failures/<agast>.toml`
(`gate = "matrix"`) against its own AGAST ticket, and the list is
strict-xpass — *exit 0 means "nothing unexpected", not "everything passes"*;
read the gate's summary for the real counts.

`ritz2`, an optimizing compiler, is a future idea with no code.

## License

MIT License - see LICENSE file
