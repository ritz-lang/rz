# rythoz - a Python implementation in Ritz.

# Epic: AGAST #5182 ("EPIC: Rythoz, a Python implementation in Ritz (CPython
# as reference, CPython's test suite as the bar)"). The design lives in the
# epic and in docs/DESIGN.md; this package is the skeleton the other rooms
# fill in.
#
# This package is outside the workspace sweep (rz.toml [workspace.exclude]) so
# it cannot fail a multi-compiler build-all or test-all while it is being
# built. Its gate is the builder matrix after each merge, non-blocking: a
# failure prints a ready-to-file AGAST task tagged with the epic above.

## Build and test

    ./rz build rythoz
    ./rz test rythoz
    ./projects/rythoz/build/debug/rythoz --help
    ./projects/rythoz/build/debug/rythoz --version

## The pin

One CPython release is followed, 3.15.2. Its URL and SHA-256 are in
`vendor/cpython/PIN`, its version constant is `lib/compat.ritz`, and a test
fails if the two disagree.

    python3 projects/rythoz/tools/vendor_python.py fetch
    python3 projects/rythoz/tools/vendor_python.py check
    python3 projects/rythoz/tools/vendor_python.py interpreter

`fetch` verifies the tarball and unpacks `Lib/` (with `Lib/test`) under
`$RYTHOZ_CACHE`, else `~/.cache/rythoz/cpython`; `check` re-verifies the
cached tarball; `interpreter` finds a matching `python3` (or `build` compiles
one into the cache). No source tree is vendored into the repository.

The offline half is `tools/vendor_lib.py`. Given a tarball already on disk it
verifies the SHA-256 from `PIN` (or an explicit `--sha256`), extracts only
`Lib/`, and writes a sorted manifest of `sha256<TAB>size<TAB>path`. `check`
re-reads the manifest and exits nonzero on any drift, so a regenerated tree is
verified rather than trusted. Both tools run under `python3 -I`; the package
gate runs the tool's tests with the rest of `make -C projects/rythoz test`.

    python3 -I projects/rythoz/tools/vendor_lib.py extract \
        --tarball Python-3.15.2.tgz --dest "$RYTHOZ_CACHE/Lib" \
        --manifest "$RYTHOZ_CACHE/MANIFEST"
    python3 -I projects/rythoz/tools/vendor_lib.py check \
        --dest "$RYTHOZ_CACHE/Lib" --manifest "$RYTHOZ_CACHE/MANIFEST"

## The runner

`rythoz` also carries the three test lanes (`src/runner.ritz`).
Paths to the CPython and the rythoz binary are explicit; option values use
`--name=value`.

    # Differential: every test/diff/*.py under CPython and rythoz.
    ./projects/rythoz/build/debug/rythoz --diff \
        --python=/usr/bin/python3 \
        --ours=projects/rythoz/build/debug/rythoz

    # Lib/test: per-module pass/fail/skip, as JSON, diffed with a previous run.
    ./projects/rythoz/build/debug/rythoz --libtest \
        --python=/usr/bin/python3 \
        --lib=$HOME/.cache/rythoz/cpython/cpython-3.15.2/Lib \
        --json=/tmp/libtest.json test_math test_bisect

    # Reference: CPython against its own suite; each verdict is cross-checked
    # against regrtest's JUnit report.
    ./projects/rythoz/build/debug/rythoz --reference \
        --python=/usr/bin/python3 --lib=$HOME/.cache/rythoz/cpython/cpython-3.15.2/Lib

A differential case compares stdout byte for byte, the final non-empty stderr
line (CPython's exception line) and the exit status, under a deadline and a
memory cap. `test/diff/known-failures.toml` lists the programs expected to
differ today, one entry per program with the AGAST ticket; an entry that
starts matching is an unexpected pass and fails the run.
