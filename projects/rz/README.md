# rz

The workspace CLI of the Ritz ecosystem, written in Ritz (epic #5095).
("rz in rz", like "bash in bash" but better.)

`./rz` at the workspace root runs it. `rz0`, the Python bootstrap of the
build tool, builds it on a fresh clone and serves the commands it does not
implement yet: `tools/rz-routes` lists the commands `rz` serves (`list`,
`clean`, `build`, `test`, `run`, `new`, `--help` and `--version`), and any
other (today `cache` and `lib`) falls to `rz0`.
That list grows until `rz0` serves nothing and goes away. A command `rz`
fails is never retried on `rz0`. The project was named `projects/rzrz` until
#5101.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

The workspace CLI at the monorepo root (`./rz`) began as a Python script,
now `rz0`. `rz` takes over each command once its parity with `rz0` is
proven, so that the tool which builds the ecosystem is itself built by the
ecosystem.
It is the subject of
[`docs/STACK_MATRIX.md`](../../docs/STACK_MATRIX.md), which tracks the
compiler bootstrap layering.

The project is deliberately small: `src/cli.ritz` (the commands every target
shares: list, help, version, and the "not available" line), `src/main.ritz`
(the Linux entry point: the native commands),
`src/testrun.ritz` (the native test command and its R7 seam),
`src/test_discovery.ritz`, `src/test_report.ritz`,
`src/known_failures.ritz` and `src/listing.ritz` (the runner's parts),
`src/proc.ritz` (inherited child exec shared by `run` and the runner),
`src/main_harland.ritz`
(the Harland entry point, which runs only the native commands), `src/args.ritz`
(`parse_args`), `src/workspace.ritz` (workspace discovery for `clean` and
`test --all`), `lib/manifest.ritz` (the typed `ritz.toml` model), `src/deps.ritz`
and `src/env.ritz` (dependency resolution), the `build --all` scheduler
(`src/schedule.ritz`, `src/graph.ritz`, `src/jobs.ritz`, `src/build_all.ritz`)
and its per-package pipeline (`src/build_one.ritz` and the `build_*.ritz`
modules), `lib/cache.ritz` and `lib/cache_key.ritz` (the shared build cache),
the tests under `test/`, `test.sh`, and `ritzlib` and `cryptosec` as its
dependencies.

## The manifest model

`lib/manifest.ritz` (with `manifest_types`, `manifest_extract`,
`manifest_lines`, `manifest_validate`, `manifest_plan`, `manifest_sources`,
`manifest_dump` and `manifest_repr`) is the typed `ritz.toml` model —
`Package`, `Bin`, `Lib`, `Profile` — matching the Python reader's defaults,
source discovery, target planning and `file:line` validation errors. `rz list`
prints the metadata table from it; `test/` pins every field, every error, every
plan bucket and a frozen corpus of every `ritz.toml` the tree held, compared
against the Python reader. `test.sh` covers the CLI; the dependencies are
`ritzlib` and `cryptosec` (SHA-256 for the cache key).

## The native build

`src/build_one.ritz` is `rz build <one package>`: the single-package path of
`build_pipeline.build_package` (AGAST #5105). It plans the declared `[[bin]]`
and `[[lib]]` targets with the typed manifest model, discovers each entry's
import closure with `ritz0/list_deps.py` (the same resolver rz0 uses), emits
LLVM IR with the selected compiler, `clang -c`s each module, links with
`rld`, archives a `[[lib]]` with `llvm-ar`/`ar`, writes each binary's
`<name>.manifest.json` provenance, and links `./<name>` to the profile
binary. Every child is a `ritzlib.process` spawn with a `Result`; nothing
goes through a shell.

A freestanding `[[bin]]` (a Harland kernel, a UEFI application) compiles its
modules for the bin's own triple and flags, assembles its `.s` files (razm,
or `as`), links the runtime shim first when `link_runtime` is set, and links
with `rld` (ELF; `ld.lld` under `RITZ_LINK_PRODUCER=ld`) or `lld-link`
(UEFI), with the same provenance record rz0 writes.

`src/build_step.ritz` owns the steps, `src/build_proc.ritz` the spawn and
environment, `src/build_closure.ritz` the ritz0 import-closure fingerprint
for the provenance record, and `src/build_hash.ritz` the MD5 the reference
uses in intermediate file names. Compiler and producer names are chosen in
one place, `src/build_one.ritz`. The compiler is `--compiler ritz0` (the
reference default) or a ritz1-family binary; `--release` selects the release
profile.

It always rebuilds: the cache is `lib/cache.ritz` below, and the pipeline
does not consult it yet. The parity harness's `build` cases compare it with
rz0 on the fixture packages and on real projects (a binary, a library, one
with a workspace dependency, a freestanding ELF+UEFI package and an
assembly fixture).

## Files a package generates

A `[[generate]]` table names a program of the package, one of its `[[bin]]`s,
that `rz build` runs to make files: shaders, tables, a source another target
compiles (`src/generate.ritz`; the keys are in
[`RITZ_TOML_SPEC.md`](../ritz/docs/RITZ_TOML_SPEC.md)).

```toml
[[bin]]
name = "shade"

[[generate]]
name = "shaders"
bin = "shade"
args = ["-O"]
inputs = ["shaders"]
outputs = ["build/shaders"]
```

- **Order.** For each table in manifest order, the build links its `bin` and
  runs it in the package's directory. Only then does it plan and compile the
  other targets, so they see what was made. The `bin` itself can't import a
  file it generates.
- **Failure.** A program that exits with anything but 0, or leaves an output
  unmade, fails `rz build` before the other targets are built.
- **When it runs.** Again when the program, `args`, a file in `inputs` or a
  file in `outputs` differs from the last good run's, which
  `build/<profile>/<name>.generated` records. That record goes before a run
  and comes back only after a good one. Without `inputs` the program runs in
  every build, as it does under `--no-cache`. Two tables that write the same
  directory run each other again: give each its own.
- **Which system.** It runs on the system that builds, whatever is built:
  `--bin` and `--target-os` leave it in. A `bin` for another system is
  compiled again from the same source for this one, into
  `build/<profile>/host/`. When that does not build, the build fails and
  names it, unless the outputs are already current.
- **Paths** are relative to the package and stay inside it: an absolute path,
  a `.` or `..`, and a symbolic link that leads out are refused before
  anything runs. So are a link to a directory below a path given, and a
  directory that holds the build's own `build/<profile>`. `rz` deletes no
  output, stale or not.
- **Whose.** The program has the rights of whoever builds, so a package runs
  one when it is the workspace's own, or when it is in no workspace (no
  `rz.toml` at or above it) and is itself what was asked for. Refused are an
  installed package (`rz install`), one reached by a link from another
  workspace's tree, and a standalone one that only another package's
  `[test] needs` names. Building a package does not run its dependencies'
  generators: build those packages themselves, as `rz build --all` does.

`build.py` and `rz0` refuse to build a package that has one.

## Dependencies and the child environment

`src/deps.ritz` and `src/env.ritz` (AGAST #5104) are the Ritz port of
`projects/ritz/resolve.py` and the child environment `rz0` builds, stage 1's
groundwork for a native `build`/`test`/`run`:

| module | mirrors | gives |
|---|---|---|
| `src/deps.ritz` | `resolve.parse_dependencies` / `dependency_package_dirs` / `package_import_namespaces` | `[dependencies]` as import namespaces; the depth-first dependency order, each package once; a cycle error |
| `src/env.ritz` | `rz0.child_env` / `build_pipeline.ritz1_env` | `RITZ_PATH` (the dependency order, deduplicated, plus the compiler root) and `PYTHONUNBUFFERED`, and the compiler's search path |

`RITZ_PATH` is why the two import prefixes work: with the compiler root on it,
`ritzlib.sys` resolves to `projects/ritz/ritzlib/sys.ritz`; with the package's
own directory on it, `src.args` and `lib.gzip` resolve to `<pkg>/src/` and
`<pkg>/lib/`.

`testdata/deps_env_corpus.json` is the Python's answer for every workspace
project: the dependency order, each project's import namespaces, and its
child `RITZ_PATH`. It is generated by
`tools/deps_env_corpus.py` from `resolve.py` and `rz0.child_env`;
`test/test_deps_env_corpus.ritz` computes the same with the Ritz modules and
compares, and `test.sh` runs the tool's `--check` so the reference stays in
step with the tree. Regenerate it after changing a manifest's dependencies:

```bash
python3 tools/deps_env_corpus.py --write
```

## Signing keys

`rz key init` makes a developer's own signing root and a release key it
certifies for a year, in `~/.config/rz/keys/`, readable by their owner alone
(`src/signing_keys.ritz`). It never replaces a key. `rz key show` prints the
root's fingerprint, the SHA-256 of its public key, which the trusted prompt
shows when a machine is asked to trust it
([PACKAGES.md](../indium/docs/PACKAGES.md) section 3.2).

## The shared build cache

`lib/cache.ritz` and `lib/cache_key.ritz` (AGAST #5107) are the Ritz port of
rz0's `cas.py`: one machine-wide content-addressed store, keyed identically,
so a module built by one CLI is a hit for the other. The store keeps immutable
files under `$RITZ_CACHE_DIR` (default `~/.cache/ritz/cas`, or
`/var/cache/ritz/cas` with no `$HOME`, as on Harland) at
`objects/<k[:2]>/<k>.<ext>`, a `<key>.lock` dotfile for single-flight misses,
and `meta/<k[:2]>/<k>.json`; writes go through a private temp file and
`rename(2)`. A key is the sha256 of the module's canonical material — compiler
codegen fingerprint, target, object flags, worktree-relative module identity
and source digest, and the sorted import digests — which `cache_key` emits as
the same compact, key-sorted JSON `cas.py` hashes. Imports may be digested by
source (`material_from_source`) or by interface hash
(`material_from_interface`); the interface hash itself comes from the front
end that reads the import.

`test/test_cache_key.ritz` runs `tools/cache_key_reference.py`, which computes
every project's key with rz0's own `cas.py`, and compares both the canonical
material and the key; it also checks the interface-digest assembly.
`test/test_cache_store.ritz` checks the layout, atomic writes and the blocking
lock, and drives `tools/cache_store_peer.py` to prove a hit in both directions
between `cas.py` and the native store.

Both native builds compile through it (`lib/object_cache.ritz`, AGAST #6091):
the host pipeline (`src/build_compile.ritz`, glue in `src/build_cache.ritz`)
and the Harland dev box's (`src/guest_build.ritz`, `Plan.run_through`). A
module's key covers the compiler's bytes, the object producer, the flags and
target, the source digest of the module and a digest of every file of its
import closure, so ritzlib's objects are built once per machine and every
package and worktree after the first links them from the store. It names each
file as the compiler names it in the file's private symbols: below its package
or checkout, else below the longest import search path entry holding it. Two
packages that reach one ritzlib by search paths that name it differently
therefore keep separate objects, which would not link together. A build that
reuses any says `♻ <n> of <m> module object(s) from the shared cache`. Their keys
are not cas.py's (`emit` names the native producer, and imports may be
digested by interface text), so neither CLI is handed an object the other
built another way.

Under ritz1 an import's digest is of its interface text (`ritz1 --iface-text`,
the source with the bodies no importer compiles left out), which is all of it
an importer's object depends on: an edit inside such a body recompiles its own
module only. `lib/interface_digest.ritz` asks the compiler once per source and
records the answer in the store. Under any other compiler the digest is of the
source.

On the host a target keys all its modules before a worker starts, reading each
source once (`src/import_resolver.ritz`'s `ClosureFinder`), copies the stored
objects itself and forks a worker only for a miss. A worker stores its object
only if the module's sources, read again, still give its key. It holds the
key's lock while it compiles, so concurrent builds that miss together compile
once. A worker waits on another's lock for
at most two minutes, then compiles the module itself: a holder stalled on its
cgroup's memory limit must not stall every build that shares the store.
`--no-cache` bypasses the store.

## Native test (AGAST #5108)

`src/testrun.ritz` is `rz test`'s native runner. It discovers test files as
`build_testrun.discover_test_files` does (`test/*.ritz`, a test-only package's
`test_*.ritz`, and the `[[test]]` modules under `src/` and `[test] sources`,
with a stray `tests/*.ritz` an error), runs each file once, prints the Σ
summary line, and applies the known-failures gate to `--all`: an excused
failure is advisory, an excused package that now passes fails the gate
(strict xpass), and a malformed entry is refused with exit 2.

A package and its `[test] needs` are built by rz's own pipeline
(`src/build_one.ritz`), except under `--debug`, whose kept artifacts are
`build.py`'s. Building a test file's harness is not exposed in Ritz yet, so
the Python build system does that and prints the per-file verdicts. `test --all` with
`-j 1` runs the projects serially; with more it plans every package's build
and test files as units of one worker pool (`src/test_sweep.ritz`), the
same `PKG` lines in plan order. `test --all --only a,b` sweeps only the
packages listed, refusing a name that is not one: the way to run one
package's files on the pool. `test --all --except a/test/test_x.ritz` leaves
those test files out, each named by its path under `projects/`; a path that is
no file is refused. `--update-snapshots` is parsed and forwarded to
the test path (ritzunit's snapshot switch, #5232).

## Parity harness

`test/parity.py` (AGAST #5100, epic #5095) is the gate on the routing flip:
it runs a command through `rz0` and `rz`, each in a fresh
copy of a tiny workspace from `testdata/fixtures/`, and compares exit status,
normalised stdout/stderr and the files produced. A `build` case runs both
implementations at the same workspace path (copied, run, deleted, copied
again), so the bytes they produce — a binary, its provenance manifest, an
archive member name — are comparable too. `test/parity-cases.txt` lists
the cases; a slice appends the command it is about to move from `rz0` to
`rz`, and `tools/rz-routes` routes it to `rz` once the harness passes. `list` is
compared exactly, byte for byte, now that the manifest model prints rz0's
metadata table. `test` is compared in `summary` mode: exit status and the
lines CI and the gate tools parse (the per-file ✓/✗ verdicts, Σ, the `PKG`
known-failures lines and the final passed/failed line), not build chatter or
timings. Its cases cover the four `test` outcomes (pass, fail, known failure,
unexpected pass) and a real project is compared in `test.sh`. Every case has
its own temporary directories, so `-j N` runs N at once; each report carries
the case's wall time. From the repository root:

```bash
python3 projects/rz/test/parity.py ./rz0 projects/rz/build/debug/rz --list
python3 projects/rz/test/parity.py ./rz0 projects/rz/build/debug/rz -j 4
```

`test.sh` is split into independent parts (`cli`, `run`, `test-runner`,
`clean`, `jobs`, `new`, `dispatch`, `parity`, `plan`, `real`) that run at
once. Each part's output prints whole when it finishes, and a table of part
times closes the run. `bash projects/rz/test.sh parity real` runs only those
parts; `RZ_TEST_SH_JOBS=1` runs one part at a time; `RZ_PARITY_JOBS` sets the
parity part's `-j` (default 4).

## Build

```bash
# From the monorepo root. `./rz` sets RITZ_PATH itself; this binary builds
# the package (and `./rz` rebuilds this binary with rz0 when its sources move).
./rz build rz
# Produces projects/rz/build/debug/rz

# Build it with the self-hosted compiler. The `clean` is REQUIRED —
# without it `--compiler` silently reuses the ritz0 build (AGAST #1360).
./rz clean rz && ./rz build rz --compiler ritz1_bootstrap

# Or with ritz1_bootstrap compiled by itself
./rz clean rz && ./rz build rz --compiler ritz1

# Tests
./rz test rz             # test/test_args.ritz, then test.sh (CLI + ./rz)
```

All four commands above were measured at exit 0 on 2026-09-12; they are
re-measured when the project is smoke-checked.

## Harland

`rz` also ships as `/bin/rz` in the indium shell and Prism images: Indium
ships every Harland `[[bin]]` by rule (`projects/indium/tools/indium_build.py`;
indium `docs/DISTRIBUTION.md` section 5). The Harland build
(`rz.harland`, entry `main_harland::main`) runs `list`, `--help`,
`--version`, `new`, `build`, `run`, `test` and `clean` natively. On the dev box
(`make -C projects/indium shell`):

```
~> cd /home
/home> rz new hello              # ./hello for Harland; --lib for a library
Created hello (bin)
/home> cd hello
/home/hello> rz build            # ritz1_bootstrap -> rllvm -> rld
Building hello
  compile src.main
  assemble src.main
  ...
  link hello
Built /home/hello/build/debug/hello
/home/hello> rz run -- ritz
...
Hello, ritz!
```

Outside a workspace `rz new` writes `./<name>`, a package of its own; inside
one (an `rz.toml` in the working directory) it writes `projects/<name>`.
`build` and `run` take the package in the working directory, or the one
named. The build (`src/guest_build.ritz`) uses the image's tools in `/bin`,
the runtime's start object and linker script in `/lib`
(`/lib/ritz_start.o`, `/lib/linker_pie.ld`) and ritzlib's sources under
`/share`, hard links into the monorepo the image ships at `/src/rz`; a
`[[lib]]` builds an object per module. `build`, `test` and `clean` also take
`--all`. A rebuild runs the steps whose inputs' content changed, whatever the
files' times say (an image's all have one): `<output>.inputs` beside each
output records what it was made from, the step's flags included, and
`<program>.manifest.json` beside each program its compiler and sources, as a
Linux build's does. A kernel (a
freestanding `[[bin]]` with no `link_runtime`) builds as it does on Linux: its
own flags and linker script, no start object, and `<name>.elf`. The modules it
shares with a program are compiled again for it, as `<module>@<name>.o`.
`clean` removes `build/`. `test` builds the package, then builds and runs each
of its test files, in the debug profile only: `test --release` is refused.
There is no silent fallback and no hang, and the routing is in the binary.

On Linux, `rz build --image-root DIR PACKAGE` runs that same guest build,
with the tools of an image laid out at `DIR` (`DIR/bin`, `DIR/lib`,
`DIR/share`). With the Linux `ritz1_bootstrap`, `rllvm` and `rld` there, it
makes the program the guest makes: harland's `test_selfbuild_boot.sh`
compares the guest's self-built `ritz1.harland` with it by sha256.

## Usage

You do not run this binary by hand: `./rz` runs it.

```bash
./rz list
./rz --help
./rz --version
./rz build <project>
./rz test <project>
./rz run <project> -- args
./rz clean <project>
./rz package <project> [--sign file:KEY --cert CERT] [-o DIR]
./rz package <project> --describe
rz install <project> [--sign file:KEY --cert CERT] [-o DIR]   # on Indium
rz uninstall <package>                                        # on Indium
```

`--help` reports:

```
rz - Unified workspace CLI for the Ritz ecosystem

Usage:
    rz build [PROJECT]          Build a project (or all with --all)
    rz test [PROJECT]           Test a project (or all with --all)
    rz test PROJECT PATTERN...  Run only the test files PATTERN names
    rz run PROJECT [-- ARGS]    Build and run a project
    rz new NAME [--lib]         Scaffold a new project (alias: create)
    rz list                     List all projects in workspace
    rz clean [PROJECT]          Remove build artifacts (or all with --all)
    rz package PROJECT          Write PROJECT's Indium package, a .rzpkg
    rz install PROJECT          Indium: build PROJECT and install its package
    rz uninstall PACKAGE        Indium: remove an installed package

Options:
    --all                       Apply to all projects
    --lib                       new: scaffold a library, not a binary
    -k EXPR                     test: run only the tests EXPR names
    --only LIST                 test --all: only the packages LIST names (a,b)
    --except LIST               test --all: all but the test files LIST names
    --release                   Build with release profile
    --no-cache                  build: rebuild every target
    --target-os OS              build: only the [[bin]]s for OS (linux, harland)
    --bin LIST                  build: only the [[bin]]s LIST names (a,b)
    --image-root DIR            build: as the guest does, with DIR's tools
    --sign file:KEY --cert CERT package, install: sign with that release key
    -o DIR                      package, install: write it into DIR
    --describe                  package: print its unsigned index, build nothing
    --help, -h                  Show this help message
    --version, -V               Show version information

cache and lib (pack, install and uninstall library packages) are not
in rz yet: ./rz runs them on rz0, the Python bootstrap of rz.
```

## Packages

`rz package <project>` writes the project's Indium package,
`<name>-<version>.rzpkg`, into its `build/release` (or `-o DIR`). The
project is a name or a path; its workspace is the nearest directory at or
above it with an `rz.toml`, wherever rz is run from. The
format, the index's build record and the version and sequence rules are
[`projects/indium/docs/PACKAGES.md`](../indium/docs/PACKAGES.md) sections 2
and 3. It builds the release of the `[[bin]]`s the package ships in Indium
(`src/ship_rule.ritz`, DISTRIBUTION.md section 5), strips each `/bin`
program as the image does (`src/elf_strip.ritz`, byte for byte
`indium/tools/elf_strip.py`), and archives harland svc's format 1 index
(`svc/src/pkg_index.ritz`) with the files under `files/` (`src/ustar.ritz`).
The same tree packs to the same bytes.

- On Linux the tree's facts come from git and
  `projects/ritz/tools/builder_src_key.py --toolchain`; on Indium from the
  image's `/src/rz/SOURCE_COMMIT` and `MANIFEST.sha256`
  (`indium/tools/src_layer.py`), a source edited since being a dirty build.
- `--sign file:KEY --cert CERT` signs the index with that release key, in
  Ritz (`svc/src/pkg_chain.ritz`), as `index.signed`, what `pkg_install`
  installs. A signed build is a local one: its sequence's low 16 bits come
  from `local-builds`, a counter beside the key. Without `--sign` the
  index is `index.toml`, for a publisher to sign.
- `--describe` builds nothing and prints the `index.toml` an unsigned
  package of this tree carries, each `sha256` as 64 zeros: the name,
  version, sequence, paths, modes and `unit` keys a builder's package must
  have. The publisher (`indium/tools/indium_repo.py`) holds packages to it.

`rz install <project>` (`src/install_cmd.ritz`), on Indium, makes the signed
package with the developer's local key (`src/signing_keys.ritz`) unless
`--sign` names another, then runs `sudo --service updated -- update install
FILE`: the trusted prompt comes once the package is finished, and only the
updater's client gets the right to change the system. The next exec of a
program runs the new build, with no reboot. `rz uninstall <package>` runs
`update uninstall` the same way. rz exits with the client's status: 0 done,
1 failed or refused, 2 usage, 3 no answer. On Linux both refuse and exit 2;
library packages are `rz lib install`.

## Remaining limitation: build and test still reach Python

`./rz` starts no `rz0` for `build`, `test`, `run` or `clean` (AGAST
#5109); `rz` serves each itself. What still reaches Python is below that
layer. `build` compiles a package natively (`src/build_one.ritz`, above) and
`build --all` is the native scheduler (AGAST #5106), but they run the
selected compiler, and `--compiler ritz0` is `python3`. `run` builds through the same pipeline, then execs the program
it built with inherited stdio and exits with its status. `clean` reads only
`rz.toml`'s `[workspace].members`/`[workspace].exclude` and removes
`projects/<id>/build` itself (`src/workspace.ritz`); `test` discovers, runs
and summarizes itself (`src/testrun.ritz`) and builds a package through the
same pipeline, but builds test harnesses through the Python build system:
building the harness in Ritz is not exposed yet.

`build --all` is native (AGAST #5106): it discovers the workspace, builds
the dependency graph, and schedules the packages on `-j N` workers (default
`rz.toml` `[build]`'s `parallel`/`max_jobs`, else the CPU count, capped at
one per 512 MiB of the cgroup's `memory.high`/`memory.max` or the host's
`MemAvailable`, whichever is lower), starting a package only after its
workspace dependencies finish. Each package's output
is captured and released in project order, so `-j1` and `-jN` print the same
lines. Each package's build is `src/build_one.ritz`
(`build_one(BuildRequest) -> i32`), the native pipeline of #5105. #5109
routed `./rz build` to it. One package's build compiles
its modules on the same `-j` ceiling (`src/build_compile.ritz`), with each
worker's output replayed in module order.

Under `build --all` and `test --all` the packages share the sweep's `-j`
(`src/sweep_slots.ritz`): each is started on a slot and compiles one module on
it, and takes a slot no other package needs for each further one. So `-j` stays
the ceiling, and the last big package left compiles on all of it. A slot is a
byte of a memfd the builds inherit, held by locking it: a build that is killed
leaks none, for the kernel unlocks what it held. With `--jobs-file F` the
count is re-read from F as the sweep runs, and packages already building
widen or narrow with it.

A package with two or more targets builds them side by side
(`src/build_targets.ritz`), each `[[bin]]` and `[[lib]]` in a process of its
own, and `-j` bounds the compilers of all of them together: the targets share
`-j` − 1 such slots of its own, as separate builds share `$RZ_JOB_SLOTS` below. Each
target's output is printed whole, in manifest order.

Separate `rz build` runs side by side share one ceiling through
`$RZ_JOB_SLOTS`, a FIFO holding one byte per unused compile slot
(`lib/job_slots.ritz`). Each build compiles one module on the slot it was
started with, takes a byte for each further one, and puts it back when that
module ends; `-j` still bounds it. A package's targets share through the same
FIFO: the package takes a byte for each target beside its first, and `-j`
then bounds each target and how many build at once. The OS image build starts
its packages this way (`projects/indium/tools/package_pool.py`).

`test` resolves the same count and hands it to every `build.py` run as
`RITZ_BUILD_JOBS`, and to its own builds of the package and its `[test]
needs`. An exported `RITZ_BUILD_JOBS` outranks `-j` there. Under `test --all -j N` with N above 1
each unit gets 1, exported or not.

| rz                                 | runs                                                 |
|------------------------------------|------------------------------------------------------|
| `build <p> [-j N] [--release]`     | the native pipeline (`src/build_one.ritz`)           |
| `build --all [-j N] [--jobs-file F]` | the native scheduler; each package through `build_one`; F as for `test --all` |
| `test <p> [-j N]` / `test --all`   | native: discovery, per-file runs, Σ, known-failures; each file's harness through `projects/ritz/build.py` (the R7 seam) |
| `test --all [-j N] [--jobs-file F]` | the sweep on `-j N` workers; with `--jobs-file`, the worker count is re-read from F (a decimal, at most once a second), so the gate can widen it as its other jobs exit |
| `run <p> [--release] [-- ARGS]`    | the native pipeline, then exec the program it built  |
| `clean <p>` / `clean --all`        | nothing: native (removes `projects/<id>/build`)      |

Before #2790 `build` read the child's stdout to EOF and only then its
stderr, through pipes: a child writing more than a pipe's worth (64 KiB) to
stderr hung it. Inherited stdio can't; `test.sh` pins it with 1 MiB.

`build` and `run` without a project (`run` takes no `--all`) are an error and
spawn nothing; `test` and `clean` without a project or `--all` are an error
too.

So one thing that is easy to assume is not true:

1. **The command layer is Python-free; the compiler layer is not.** `./rz`
   starts no `rz0` for `build`, `test`, `run` or `clean`. `build` and `run`
   still run the selected compiler, and `--compiler ritz0` is `python3`;
   `test` drives `projects/ritz/build.py` for harness builds (the R7
   seam). `clean` needs neither. `build`, `run` and `test`
   must run from the workspace root: the binary reads `./rz.toml`,
   `./projects` and `./known-failures` from the cwd (`./rz` guarantees it;
   running the binary by hand does not).

`build` and `run` take `--compiler ritz0`, `ritz1_bootstrap` or `ritz1`
(the default, AGAST #5069). Before a command that compiles (`build`, `test`,
`run`, and rz0's `fuzz`, `bench` and `pack`), `./rz` brings the
ritz1-family binary it names up to date through ritz1's Makefile: it
bootstraps a missing ritz1, rebuilds one older than its sources (a no-op
costs ~0.1 s), and fails the command if the rebuild fails, rather than run
the old binary. Running `build/debug/rz` by hand skips that check.

`test`, `run`, `clean` and `compare` used to print "Testing project: X" (and
so on) and exit 0 having done nothing; #2460 made them exit 1, #2790
implemented them by delegation, #5102 made `clean` native, #5108 made `test`
native, and #5109 made `run` native and routed all four to `rz`. `compare`
went with `./rz compare` (AGAST #1836), which was dead code. `test.sh` pins
every exit code, clean's output and removed paths against a fixture
workspace, run's build-exec-exit path, the native test runner's verdicts and
known-failures gate, the parity harness, and `./rz`'s routing, caching,
no-fallback and no-Python-for-`rz` commands.

## Dependencies

- `ritzlib` (`../ritz/ritzlib`), including `ritzlib.sha256` for provenance
- `cryptosec` (`../cryptosec`), for the cache key's SHA-256
- `svc` (`../harland/svc`), for `rz package`'s index, its signature and, in
  the tests, the install that takes it; `squeeze` (`../squeeze`), whose tar
  reader the tests read packages back with
- `python3` while the `ritz0` compiler is selected, and for `test`
  (it drives `projects/ritz/build.py` for harness builds).
  `rz0` is needed only by the routes that still use it (cache, lib).
  `clean` needs none of these (see above)

## Status

**Working as the workspace CLI.** It builds with all three compiler stages
and its tests pass. `build` compiles and links in Ritz; `test` runs natively
but its package and harness compile/link go through the Python build system
(the R7 seam); `run` builds on the native pipeline and execs the program.
`./rz` runs it for build, test, run, new, list, clean, package, help and version
(AGAST #5109); the Harland target builds and runs packages on the guest
(AGAST #5110).

## License

MIT License - see LICENSE file
