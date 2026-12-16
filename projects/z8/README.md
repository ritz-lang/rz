# z8 - a JavaScript engine in Ritz.
#
# Epic: AGAST #5183 ("EPIC: z8, a JavaScript engine in Ritz (rewrite of sage;
# test262 as the bar; Tempest cuts over later)"). The design lives in the epic
# and in docs/DESIGN.md (written by the Z0 room); this package is the skeleton
# the other rooms fill in.
#
# This package is outside the workspace sweep (rz.toml [workspace.exclude]) so
# it cannot fail a multi-compiler build-all or test-all while it is being
# built. Its gate is the builder matrix after each merge, non-blocking: a
# failure prints a ready-to-file AGAST task tagged with the epic above.
#
# Build and test it by name:
#
#     ./rz build z8
#     ./rz test z8
#     ./projects/z8/z8 --help
#     ./projects/z8/z8 --version

## test262 runner

`z8 --test262` runs the pinned test262 suite through an engine. Fetch the
pin once (the suite is never vendored; `test262.lock` names the commit and the
tarball's sha256). The commit is the one V8 12.4 pins for Node 22 LTS, so the
reference engine and the suite agree on the edition:

    TEST262_DIR=$(projects/z8/tools/fetch-test262.sh)

Then, with the engine built:

    projects/z8/z8 --test262 --engine projects/z8/z8 --jobs 8 \
        --json report.json --baseline previous.json

The suite root defaults to `--test262-dir`, else `$TEST262_DIR`, else the
pinned cache entry under `~/.cache/z8/test262/<commit>`. Every option has a
one-line description in `--test262 --help`.

A file z8 runs under the runner's engine contract (`z8 FILE SOURCE GOAL`)
gets test262's host object, `$262`, with `global` and `evalScript`; a script
run as `z8 FILE.js` does not.

Reference mode runs the same composed tests under pinned Node 22
(`node.lock`, `tools/fetch-node.sh`), which validates the runner itself:
Node's pass rate should be near-total, so a mismatch is a runner bug, not a
z8 result. The pin is 22.11 (the first 22 LTS, Unicode 15.1), the V8 data the
test262 pin's generated tables use.

    RITZ_REF_NODE=$(projects/z8/tools/fetch-node.sh) \
        projects/z8/z8 --test262 --reference --memory-mb 0 --jobs 8 \
        --json node-report.json

`--memory-mb 0` for the reference: V8 reserves more address space than the
engine's default 1 GiB cap, and the suite's generated RegExp tests allocate
past it.

The runner starts the engine as

    ENGINE <composed.js|.mjs> <test source> <script|module>

with stdout and stderr merged, a per-test `--timeout-ms` (default 10000) and
`--memory-mb` cap (default 1024, 0 disables). The third argument is the
original test file so a module loader resolves its relative imports; the
composed program itself lives in a scratch directory. `tools/node-reference.mjs`
is that contract for Node (`$262`, `print`, a script or module realm).

`test262-exclusions.txt` is the skip list, one line per exclusion:

    feature Temporal | not in ECMAScript 2024 | #5183
    dir intl402 | ECMA-402 is out of scope until after ZM5 | #5183

A test whose `features` list one, or whose path is under a listed directory,
is a skip with that reason — never a pass. An entry without a reason or a
`#ticket` is refused.
