# Ritz 🎭

Ritz is a systems programming language and the ecosystem built with it: a
compiler, a standard library, an operating system, a desktop, servers and
applications. It compiles to LLVM IR and targets:

- **Linux** — direct syscalls, no libc
- **Harland** — a microkernel written in Ritz, in this repository

Everything here is both a usable system and a test case for the language.

## Status

The language works. The compiler has three stages: `ritz0` (Python, the
bootstrap), `ritz1_bootstrap` (built by ritz0) and `ritz1` (self-hosted,
built by ritz1_bootstrap). `rz` builds packages with **ritz1** by
default; `ritz0` is still required to produce the first stage.

The rest of the stack is at mixed maturity. Do not read a project table as a
promise: [`PROJECTS.md`](PROJECTS.md) is the measured per-project state, and
[`known-failures/`](known-failures/) is the one place that says which failures
a gate excuses and why.

## Prerequisites

- **clang** 20 or newer, and **lld** — LLVM is the backend. `lld` is needed
  only for Harland's UEFI bootloader (`bootx64`); every other target links
  with clang.
- **Python 3 with [llvmlite]** — `ritz0`, the bootstrap compiler.
- **make** and a POSIX shell.

```bash
sudo apt install clang lld python3 make
python3 -m pip install llvmlite    # or install it in a virtualenv
```

`./rz` sets `RITZ_PATH` for you; do not export it.

[llvmlite]: https://pypi.org/project/llvmlite/

## Quick start

Run commands from the workspace root:

```bash
./rz list                  # projects in the workspace (rz.toml members)
./rz build valet           # build one project
./rz test  valet           # run its tests
./rz build --all           # build every project
./rz new hello --lib       # scaffold a new package
```

`./rz` runs `rz`, the workspace CLI, written in Ritz (`projects/rz`). A
command `rz` does not implement yet falls to `rz0`, the Python bootstrap of
the build tool: [`tools/rz-routes`](tools/rz-routes) lists the commands `rz`
serves, and that list grows until `rz0` serves nothing. On a fresh clone the
first `./rz` command builds `rz` with `rz0` and caches it.
`--compiler {ritz0,ritz1_bootstrap,ritz1}` selects a compiler stage
explicitly.

`--all` sweeps exactly the `[workspace]` members of `rz.toml`. It does not
skip a failure silently: a tolerated failure is a
`known-failures/<agast>.toml` entry naming the ticket that explains it.

## Testing the compiler

`./rz test ritz` is **not** the compiler's test suite: it runs only the test
files that happen to sit under `projects/ritz/test/`, not the suite the
compiler is actually gated by. The real gates are:

```bash
make -C projects/ritz unit          # ritz0's Python unit tests
make -C projects/ritz matrix-full   # the language matrix on all three compilers
make -C projects/ritz ci-local      # the bootstrap chain CI runs
make -C projects/ritz ci-local ARGS="--list"   # the CI job list only
```

## Repository map

Each project keeps library code in `lib/` and binaries in `src/`, declared in
its `ritz.toml`. Any project can import from any other. `./rz list` is the
authoritative list; [`PROJECTS.md`](PROJECTS.md) describes each one.

| Area | Projects |
|---|---|
| Compiler and language | `ritz` (compiler + `ritzlib`), `ritzunit`, `ritz-lsp` |
| Workspace tooling | `rz` (native CLI), `builder` (builder image) |
| Native toolchain | `razm` (assembler), `rllvm` (IR), `rld` (linker), `rdb` (debugger) |
| Operating system | `harland` (microkernel), `indium` (distribution), `coreutils`, `ls`, `dash`, `rzsh` |
| Desktop and graphics | `prism` (display server), `iris` (UI toolkit: layout, paint, input), `angelo` (fonts), `imaging` (codecs), `audio` (decoding, resampling), `media` (containers), `richtext` (document model) |
| Web and network | `valet` (HTTP server), `zeus` (process runner), `spire` (framework), `http`, `dns`, `ssh`, `grab`, `fakelan` |
| Data and storage | `goliath` (filesystem), `mausoleum` (document DB), `tome` (in-memory store) |
| Cryptography and compression | `cryptosec`, `squeeze` |
| Applications | `tempest` (browser), `lexis` (HTML/CSS), `sage` (JavaScript), `buddhafinger` (editor), `nexus` (wiki) |
| In progress | `deckard` (git), `rythoz` (Python), `z8` (JavaScript) |
| Documentation only | `larb` — standards, RFCs and review notes; nothing to build |

## Where to read next

New to the language? Read in this order:

1. [`.claude/rules/ritz.md`](.claude/rules/ritz.md) — the syntax you will get
   wrong, and the shape of a module. The topic pages beside it
   ([`.claude/skills/ritz/`](.claude/skills/ritz/)) cover text, errors,
   ownership, types, numbers, design, performance, safety and async.
2. [`projects/ritz/docs/STANDARD.md`](projects/ritz/docs/STANDARD.md) — the
   rules, as `S-*` identifiers.
3. [`projects/ritz/docs/LANGUAGE_SPEC.md`](projects/ritz/docs/LANGUAGE_SPEC.md)
   — the language, by section.
4. [`projects/ritz/docs/RITZ_NOT_C.md`](projects/ritz/docs/RITZ_NOT_C.md) —
   each C habit and the Ritz form that replaces it.
5. [`projects/ritz/docs/ECOSYSTEM.md`](projects/ritz/docs/ECOSYSTEM.md) — how
   the projects fit together.
6. [`docs/STACK_MATRIX.md`](docs/STACK_MATRIX.md) — the three compiler stages
   and how to run each one.
7. [`projects/ritz/docs/ROADMAP.md`](projects/ritz/docs/ROADMAP.md) — where
   the work is going.

Every project has its own `README.md` and, where it matters, a `docs/`
directory with the design.

## How work is done

- **No concessions.** If Ritz cannot express something cleanly, the language
  is fixed — not the caller. "It compiles" is not the bar.
- **Tests first.** A change starts with a failing test; all tests are green
  before it lands.
- **Main is gated.** CI runs the build, the test sweep and the bootstrap
  chain. A red gate is a bug; a tolerated failure exists only as a
  `known-failures/<agast>.toml` entry.
- **Tracked in AGAST.** Work lives in tickets, not in `TODO.md` files.
- **Reviewed as Ritz.** A Ritz diff is reviewed against
  [`projects/ritz/docs/REVIEW.md`](projects/ritz/docs/REVIEW.md) before it is
  committed.

## License

MIT.
