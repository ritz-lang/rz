#!/usr/bin/env bash
#
# Subsystem smoke check: what a room runs before it REAPs (Aaron,
# 2026-11-23: "Instead of completely ungated, we should smoke test
# the subsystems we've changed.  The whole gate gets run on the whole train
# before merging, to keep the main branch stable.").  One script, so a room
# and rz agree on what "the subsystems changed" means.
#
#   smoke-plan.sh plan [<rev-range>] [+<target>...]
#                                       the targets for the diff, one per
#                                       line: `<target>\t<command>`; each
#                                       +<target> is an extra the room adds
#                                       (ROOM.md step 6), after the plan's
#   smoke-plan.sh run [--resume] [<rev-range>] [+<target>...]
#                                       run them, every one in full (not a
#                                       fail-fast subset: one ran 59 files
#                                       of ~24k tests and cost two trains),
#                                       then print the REAP quote as the
#                                       last line; exits 0 only if all pass.
#                                       --resume: only those without an
#                                       EXIT=0 from an earlier run of this
#                                       commit and plan; one quote for all
#   smoke-plan.sh check <sha> <quote>   rz's REAP check (trains.md
#                                       step 2): 0 if <quote> covers <sha>'s
#                                       car: its commits that are on neither
#                                       origin/main nor a train (car_range).
#                                       <base>..<sha> names them instead
#
# <rev-range> defaults to HEAD^..HEAD: a room's one squashed commit.  A
# range is anything `git diff --name-only` takes (A..B, A B, <sha>^!).
#
# The REAP quote (machine-checkable):
#   smoke <sha12> [<target> <target> ...] EXIT=<rc>
# <sha12> is HEAD when the first target starts; `run` refuses a dirty tree and
# reports EXIT=99 if HEAD moved, as run-gate.sh does.  `check` also accepts
# a full gate quote, `gate <log> SHA=<12> [TIER=train|release] EXIT=0` (or
# the terminal `EXIT=2 budget-only: ...` verdict), since a full gate covers
# any diff; a spec-tier gate quote, `gate <log> SHA=<12> TIER=spec
# FULL=[<pkg> ...] EXIT=0`, only when the spec tier ran every planned target
# (spec_covers: a pkg: target only if FULL names it); and
# rz's interim hand-written form of 2026-11-23, `verified
# <t1>+<t2>+... on <base12> (unit: <N> passed, 0 failed)`: it names no SHA
# or exit, so only its targets (and any "N failed" being 0) are checked.
#
# Paths -> targets (first match per path; every diff also runs `smoke` and
# `tools-ratchets`, and every diff that plans unit runs `suite-count`, below):
#   *.md, docs/**                        doc-only: no target of its own,
#     except projects/ritz/**.md         doc-examples
#     and docs/LANGUAGE_SPEC.md          doc-examples build-all-ritz1
#   projects/ritz/ritz0/**, grammars/**,
#     runtime/**                         ritz1-bootstrap unit matrix (the
#                                        compiler set rz briefs, 2026-11-23)
#                                        build-all-ritz1
#     ritz0/** but ritz0/tests/**        and pkg:rz, as parity:rz (rz's
#                                        tests read ritz0: RITZ0_HASH in
#                                        test_build_closure.ritz)
#   projects/ritz/ritz1/test/**          the compiler set, ritz1-unit
#   projects/ritz/ritz1/** (the rest)    the compiler set, ritz1-unit,
#                                        build-all-ritz1
#   projects/ritz/ritzlib/**             ritzlib ritzlib-ritz1 matrix
#                                        build-all-ritz1 (ritzlib's tests
#                                        also run under ritz1_bootstrap
#                                        and ritz1: a
#                                        test_temp.ritz broke only there)
#   projects/ritz/test/**                ritz-tests matrix
#   projects/ritz/examples/**            examples
#   projects/ritz/tools/**               tools-unit, plus ritz1-bootstrap
#                                        pkg:ritz/tools/<p> under a nested
#                                        package (ritzgen: its test/ suites
#                                        ran only by hand otherwise)
#   projects/ritz/scripts/**             harness-selftest
#   projects/ritz/<anything else>        unit tools-unit (build.py & co.),
#                                        plus ritz1-bootstrap (needs_ritz1)
#     a file ritz0 imports (cas.py,      and pkg:rz, as parity:rz: RITZ0_HASH
#     manifest.py; compiler_closure.py   covers it as it does ritz0/ (a cas.py
#     ritz0-outside asks ritz0)          car turned a train red on the pin)
#   projects/builder/**                  builder (projects/builder/test.sh:
#                                        the image build and its in-container
#                                        checks; no ritz.toml)
#   projects/rosetta/**                  ritz1-bootstrap pkg:wx (the Wine
#                                        fork wx builds; no ritz.toml)
#   projects/harland/**                  unit as well as the package rule
#                                        below (train 0000283f went red
#                                        after a car changed
#                                        kernel/src/drivers/virtio/blk.ritz,
#                                        which ritz0/tests/test_harland_*.py
#                                        compile; they read kernel/src, boot,
#                                        the *_abi trees, tools, build.py and
#                                        ritz.toml, so every harland path)
#   projects/<pkg>/**                    ritz1-bootstrap pkg:<pkg>  (./rz
#                                        build and ./rz test under ritz1,
#                                        the gate's sweep), plus
#                                        pkg:<pkg>/<sub> for a nested
#                                        package (its own ritz.toml, not in
#                                        rz.toml's [workspace.exclude]);
#     in a diff that also touches the    parity:<pkg> instead (./rz build
#     language (moves ritz1's build      under ritz0, ritz1_bootstrap and
#     closure: tools/compiler_closure.py ritz1, then ./rz test under ritz1
#     the gate's rule)                   and ritz1_bootstrap)
#     but a top-level package that       ritz1-bootstrap entry:<pkg>  (`make
#     [workspace.exclude] names          -C projects/<pkg> test`, its
#                                        dedicated entry: buddhafinger is
#                                        ritz1 only)
#     one whose exclusion reason starts  nothing: the package is suspended
#     "on hold" (rythoz, Aaron,          and no smoke builds or tests it
#     2026-12-08)
#     a change there that importers can    build:<pkg> for each package that
#     see (a declaration, not a fn's       imports it, directly or through
#     body: tools/api_importers.py)        another: its build under ritz1, not
#                                          its tests, unless the plan already
#                                          builds it (a variant added to rld's
#                                          LinkError broke ritz-c's match, and
#                                          the car's smoke built rld alone);
#                                          build-all if the tool fails
#   a projects/**/ritz.toml added        pkg:rz, as well as the package
#     or removed (a workspace             rule above: `./rz test rz` holds
#     member change)                      the deps-env corpus for every
#                                         member, which a new
#                                         harland/hda_abi staled and the
#                                         train gate caught)
#   a projects/**/ritz.toml modified,    deps-env (deps_env_corpus.py
#     rz.toml, rz0,                       --check, the corpus alone),
#     projects/ritz/resolve.py            as well as the above; pkg:rz
#                                         subsumes it
#   .claude/**                           tools-unit (tools/ tests read
#                                        SKILL.md, hooks and settings), plus:
#   .claude/skills/<skill>/**            skill:<skill> (shellcheck -S error,
#                                        then every test-*.sh in it; a
#                                        test-*-systemd.sh through
#                                        .claude/room-unit.sh)
#   .claude/host-env.sh                  skill:rz-iterate (train.sh sources it)
#   any path a projects/ritz/tools/      ci:<file>, as well as the above
#     test_ci_*.py names (outside        (that one pin under xdist; train
#     projects/ritz/tools/)              e0f78f1e went red on
#                                        test_ci_msix_boot.py after a car
#                                        changed test_msix_boot.sh, which
#                                        planned pkg:harland alone)
#   a projects/**/test_*_boot.sh added,  ci:test_harland_suite_drivers.py,
#     removed or renamed                 as well as the above (boot_suites.md
#                                        must name every boot script)
#   projects/harland/**/*.s,             pkg:razm, pkg:rld, as well as the
#     projects/harland/kernel/linker.ld  above (razm's tests hold a copy of
#                                        each; rld's link them against its
#                                        kernel_stubs.s)
#   projects/harland/libvm/**            pkg:lx, pkg:wx, as well as the above
#                                        (both import libvm and size things
#                                        from its constants)
#   rz                                   build-all, pkg:rz (the `./rz` entry
#                                        point, and the tests that pin it)
#   rz0                                  tools-unit, build-all (rz's Python
#                                        bootstrap; tools/ tests load it)
#   tools/rz-routes                      pkg:rz (the routing table)
#   rz.toml                              build-all
#   anything else (.github, known-failures)  nothing of its own; the
#                                        train's full gate covers it
# tools-ratchets, every diff: the guards and ratchets, `make
# tools-ratchets` (the tools/ tests that read compiler sources plus ritz0's
# in-process tests, `-m inproc`), ~15 s.  Trains went red on ratchets a car's
# smoke never ran: twice for compiler changes, then twice on
# test_standard_callers.py, whose cars ran tools-ratchets without it, nor
# test_standard_pins/ (a car breached two test_cshape_* pins and only
# tools-unit saw it).  The train conductor runs the same
# target on the train tip before it gates (train.sh precheck: `make
# train-precheck`, which adds suite-count, below).  tools-unit and unit together subsume it
# (tools/ and all of ritz0): a diff that plans both runs only those; either
# alone does not.  So every plan holds tools-ratchets or tools-unit, and both
# run the tree guards
# (projects/ritz/Makefile's TOOLS_RATCHETS_NODES): tracked *.orig/*.rej/*.old
# leftovers and the rest of test_project_root_hygiene.py's repo-wide checks
# (tracked ELF/IR, a symlink into a build dir), ritz0/ritzlib orphans
# (test_check_liveness.py::test_real_tree_is_live), every [[bin]] and
# convenience link git-ignored, no fixed /tmp path in a test or a package's tools/*.sh, and the
# manifest/syscall/stray-tests/repo-cleanup/account-name checks.  A car that
# tracked ritz1/src/monomorph.ritz.orig ran a ritz1-only smoke with no
# tools-unit, and the train gate was first to see it; a projects/buddhafinger
# car hit the same gap on the bin-link and /tmp-path guards: a package-only
# diff plans tools-ratchets, not tools-unit.  All together are well under 5 s
# of work in tools-ratchets' faster half.
#
# suite-count, every diff that plans unit: `make suite-count`,
# the ritz0 suite's test-count cap ([suite] tests, tools/test_budget.toml)
# from a collect-only run, ~10-20 s.  Neither unit nor tools-ratchets checks
# the cap, and otherwise only `train.sh precheck` does: on 2026-11-28 three
# trains' cars passed smoke over it (at 26,808, 26,810 and 26,818), each a
# fix-forward round trip.  Tied to
# unit, not to ritz0/tests/: the count moves with whatever the suite reads at
# collection (runtime/*.ll parametrizes test_os_env_start_envp.py), and every
# such tree already plans unit.  Not subsumed by tools-unit and unit.
#
# The floor, not the whole check (ROOM.md step 6): a room adds
# targets for what its change can break beyond the files it touched, and
# `check` accepts the extras.  Two trains went red on cars whose smoke
# passed: one changed ritz1/src and broke a ritz1/test suite (ritz1-unit,
# `make ritz1-unit`, planned by nothing), and one changed a package only
# ritz1 refused (pkg: built it with ritz0 alone).  Hence ritz1-unit for
# ritz1/**, a package under all three compilers (parity:, for a diff that
# touches the language), and build-all-ritz1 (`make
# build-all-ritz1`: every package under ritz1_bootstrap and ritz1, the
# gate's step) for a compiler or language change.  Measured on starbux
# (2026-11-26; the ticket named omegalisk, this room ran on starbux), ritz1
# already bootstrapped (~2 min cold): ritz1-unit ~5 s; build-all-ritz1
# ~142 s first, ~49 s warm; pkg:harland ~11 s and pkg:harland/netstack ~6 s
# under all three compilers.  Each was red on its failure and green on its
# fix: ritz1-unit on e0310a8e5 / e61f32567, and pkg:harland/netstack and
# build-all-ritz1 on 25d60cd90 / 67c23c597ea6 (an arp.ritz broke only with
# another car's ritz1 on the train: its own car built clean under ritz1, so
# the other car is the one build-all-ritz1 flags).
#
# Smoke slots: at most RZ_SMOKE_SLOTS runs (default: a tenth of the cores,
# rounded, at least 1) work at once on a host, whatever tree they are in; the
# rest wait before their first target, saying so once a minute.  Train gates
# have their own (run-gate.sh, RZ_GATE_SLOTS).
#
# Resuming: `run` records each target that passes in the worktree's git dir
# (smoke-plan.passed), under the full SHA and the target list, extras included.
# `run --resume` with another SHA or list ignores the record and runs
# everything; `run` without --resume starts it afresh.  A target that passes
# after ritz1-bootstrap failed is not recorded: it ran on old binaries.
#
# Cache trim: every run, red or green, ends by trimming the shared compiler
# cache with the tree's own `cas.py gc` (cap $RITZ_CACHE_MAX_BYTES, default
# 4 GiB of objects), as every full gate does, before it prints the quote.
# ~3 s on toffee's 264k-file store (2.6 s with nothing to free, 6.6 s freeing
# 4 GiB), so every run trims.  A trim held by another run is skipped, and a
# failed one is a warning: neither changes EXIT.
#
# Env (tests): RZ_SMOKE_RUNNER, a program run as `<runner> <target>
# <command>` instead of `bash -c <command>`; RZ_SMOKE_SLOT_DIR, where the slot
# locks go (default /tmp/rz-smoke-slots); RZ_SMOKE_POLL, seconds between tries
# for a slot (default 5).
set -uo pipefail

die() { echo "error: $*" >&2; exit 2; }

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die "not in a git tree"

# cmd_of <target>: the command, run from the repo root.
cmd_of() {
    case "$1" in
        smoke)            echo "make -C projects/ritz smoke" ;;
        unit)             echo "make -C projects/ritz unit" ;;
        ritz1-bootstrap)  echo "make -C projects/ritz ritz1-bootstrap" ;;
        matrix)           echo "make -C projects/ritz matrix-full" ;;
        tools-unit)       echo "make -C projects/ritz tools-unit" ;;
        tools-ratchets)   echo "make -C projects/ritz tools-ratchets" ;;
        suite-count)      echo "make -C projects/ritz suite-count" ;;
        deps-env)         echo "python3 projects/rz/tools/deps_env_corpus.py --check" ;;
        harness-selftest) echo "make -C projects/ritz harness-selftest" ;;
        doc-examples)     echo "make -C projects/ritz check-doc-examples" ;;
        ritzlib)          echo "./rz test ritz/ritzlib/tests" ;;
        ritz-tests)       echo "make -C projects/ritz ritz" ;;
        examples)         echo "make -C projects/ritz examples" ;;
        ritz1-unit)       echo "make -C projects/ritz ritz1-unit" ;;
        # The monomorphisation baseline, which ritz1-unit includes
        # but a package or ritzlib diff does not plan on its own.
        ritz1-tools-unit) echo "make -C projects/ritz ritz1-tools-unit" ;;
        ritzlib-ritz1)    echo "make -C projects/ritz ritzlib-tests-ritz1" ;;
        build-all)        echo "./rz build --all" ;;
        build-all-ritz1)  echo "make -C projects/ritz build-all-ritz1" ;;
        builder)          echo "bash projects/builder/test.sh" ;;
        # One CI pin: tools-unit's invocation, on that file alone.
        ci:*)             echo "cd projects/ritz && python3 -m pytest -q -n 8 --dist loadgroup tools/${1#ci:}" ;;
        # An excluded top-level package's own gate: pkg:'s and
        # parity:'s sweeps are the ones its exclusion keeps it out of.
        entry:*)          echo "make -C projects/${1#entry:} test" ;;
        # The package under ritz1, the compiler the gate tests every package
        # with (`rz test --all --compiler ritz1`): its build, then its tests,
        # both in full (ritz0 and ritz1 are at parity, so a diff that
        # does not touch the language needs no ritz0 build).  A
        # known-failures/ `build` entry naming ritz1 excuses both, as `rz
        # build --all` does; a `parity` entry excuses the tests, as the
        # gate's sweep does.  The plan's ritz1-bootstrap built the compiler
        # first.
        pkg:*)            local p="${1#pkg:}"
                          echo "rc=0; kf() { python3 projects/ritz/tools/known_failures.py list --gate \$1 --compiler ritz1 | cut -f1 | grep -qxF '$p'; }; if kf build; then echo \"$p: build under ritz1 excused by known-failures/\"; exit 0; fi; ./rz build $p --compiler ritz1 || rc=1; if kf parity; then echo \"$p: tests under ritz1 excused by known-failures/\"; else ./rz test $p --compiler ritz1 || rc=1; fi; exit \$rc" ;;
        # An importer of a changed interface: pkg:'s build, excused as it is.
        build:*)          local p="${1#build:}"
                          echo "if python3 projects/ritz/tools/known_failures.py list --gate build --compiler ritz1 | cut -f1 | grep -qxF '$p'; then echo \"$p: build under ritz1 excused by known-failures/\"; else ./rz build $p --compiler ritz1; fi" ;;
        # A language diff's package (see plan_targets): built under every
        # compiler the gate builds it with, all three in full (a package can
        # build under ritz0 while ritz1 refuses it), then tested under ritz1,
        # the gate's sweep, and ritz1_bootstrap.
        # Excused per compiler as pkg: is.
        parity:*)         local p="${1#parity:}"
                          echo "rc=0; for c in ritz0 ritz1_bootstrap ritz1; do if python3 projects/ritz/tools/known_failures.py list --gate build --compiler \$c | cut -f1 | grep -qxF '$p'; then echo \"$p: build under \$c excused by known-failures/\"; else ./rz build $p --compiler \$c || rc=1; fi; done; ./rz test $p || rc=1; if { python3 projects/ritz/tools/known_failures.py list --gate build --compiler ritz1_bootstrap; python3 projects/ritz/tools/known_failures.py list --gate parity --compiler ritz1_bootstrap; } | cut -f1 | grep -qxF '$p'; then echo \"$p: tests under ritz1_bootstrap excused by known-failures/\"; else ./rz test $p --compiler ritz1_bootstrap || rc=1; fi; exit \$rc" ;;
        skill:*)          local d=".claude/skills/${1#skill:}"
                          # A test that starts real units (test-*-systemd.sh)
                          # runs through room-unit.sh: rooms may not call
                          # systemd-run directly.  TMPDIR goes
                          # with it: the units it starts don't share the
                          # room's private /tmp, so its mktemp must not use it.
                          # A skill of pages alone (agast) has no *.sh, and
                          # the linter fails on the unmatched glob.
                          echo "{ ! compgen -G '$d/*.sh' >/dev/null || shellcheck -S error -x $d/*.sh; } && rc=0 && for t in $d/test-*.sh; do [ -e \"\$t\" ] || continue; case \"\$t\" in *-systemd.sh) bash .claude/room-unit.sh --pipe \${TMPDIR:+--setenv=TMPDIR=\$TMPDIR} -- bash \"\$PWD/\$t\" || rc=1 ;; *) bash \"\$t\" || rc=1 ;; esac; done && exit \$rc" ;;
        *)                die "unknown target $1" ;;
    esac
}

# pkg_of <path>: `pkg:<id>` for the nearest package below projects/<top>/
# that holds <path>, if it is not <top> itself (harland's build never
# compiles harland/netstack, for one).  A package is a
# dir with a ritz.toml in plan_targets' MANIFESTS, not one rz.toml excludes
# (harland/boot: harland builds it), or anything under one.
pkg_of() {
    local d="${1%/*}" rest="${1#projects/}" top e
    top="projects/${rest%%/*}"
    while [[ "$d" == "$top"/* ]]; do
        if grep -qxF -- "$d" <<<"$MANIFESTS"; then
            while IFS= read -r e; do
                [[ -n "$e" && ( "$d" == "$e" || "$d" == "$e"/* ) ]] && return 0
            done <<<"$EXCLUDED"
            echo "pkg:${d#projects/}"; return 0
        fi
        d="${d%/*}"
    done
}

# is_container <projects/top>: true when <top> has no ritz.toml of its own
# but packages below it (larb), so it is no package itself and only those
# nested packages build.  A dir with no manifest anywhere is still planned
# as a package: the planner's own tests use packages with no manifest.
is_container() {
    ! grep -qxF -- "$1" <<<"$MANIFESTS" && grep -q -- "^$1/" <<<"$MANIFESTS"
}

# is_added_or_deleted <path>: true when the planned diff adds or removes it.
is_added_or_deleted() { grep -qxF -- "$1" <<<"$ADDED_DELETED"; }

# pins_of <path>: `ci:<file>` for each projects/ritz/tools/test_ci_*.py in
# the planned tree that names <path> (a tools/ path is tools-unit's, which
# runs every pin).
pins_of() {
    local f
    [[ "$1" != projects/ritz/tools/* ]] || return 0
    git -C "$ROOT" grep -lF -- "$1" "$TIP" -- 'projects/ritz/tools/test_ci_*.py' 2>/dev/null \
        | while IFS= read -r f; do echo "ci:${f##*/}"; done
}

# targets_of <path>: the targets one changed path needs (see the header).
targets_of() {
    local p="$1" rest t
    pins_of "$p"
    # A workspace member change: adding or removing a ritz.toml under
    # projects/ moves the deps-env corpus every project is pinned against,
    # which pkg:rz runs (`./rz test rz`).  Modifying one leaves the member
    # set alone (a new harland/hda_abi skipped pkg:rz and the train gate was
    # the first to see the stale corpus).
    # Its contents move the corpus too, as do the Python references
    # it is rendered from: deps-env, the corpus check alone.
    case "$p" in
        projects/*/ritz.toml) if is_added_or_deleted "$p"; then echo pkg:rz; else echo deps-env; fi ;;
        rz.toml|rz0|projects/ritz/resolve.py) echo deps-env ;;
    esac
    # What ritz0 imports from outside ritz0/ is in RITZ0_HASH too (see the
    # ritz0/ rule below).
    if grep -qxF -- "$p" <<<"$RITZ0_OUTSIDE"; then echo pkg:rz; fi
    # A boot script added, removed or renamed: boot_suites.md must name it,
    # which test_harland_suite_drivers.py checks (a car added
    # test_adele_boot.sh, planned no tools test, and only the train saw it).
    case "$p" in
        projects/*/test_*_boot.sh)
            if is_added_or_deleted "$p"; then echo ci:test_harland_suite_drivers.py; fi ;;
    esac
    # razm's tests hold a copy of harland's .s files and its kernel linker
    # script (projects/razm/tests/corpus) and fail on a stale one.  rld's
    # test_script.py links those same files through linker.ld against stubs
    # for the kernel's Ritz symbols (tests/corpus/kernel_stubs.s), and fails
    # when a .s calls a symbol the stubs lack (train 08cc4c5b63c3).
    case "$p" in
        projects/harland/*.s|projects/harland/kernel/linker.ld) echo pkg:razm; echo pkg:rld ;;
    esac
    # lx and wx (ntk) import libvm and size things from its constants: a car
    # raised GUEST_BYTES_MAX, planned pkg:harland/libvm and pkg:lx, and ntk's
    # PE image cap, a quarter of it, moved with it (train 03796e6759d1).
    case "$p" in
        projects/harland/libvm/*) echo pkg:lx; echo pkg:wx ;;
    esac
    # Anything under .claude/ (markdown too) runs tools-unit: tools/ tests
    # read SKILL.md, the hooks and settings (some assert the briefing's
    # text).  Checked before the
    # *.md rule below, which would otherwise make SKILL.md smoke-only.
    case "$p" in
        .claude/*) echo tools-unit ;;
    esac
    case "$p" in
        projects/ritz/docs/LANGUAGE_SPEC.md)
            echo doc-examples; echo build-all-ritz1; return ;;
        projects/ritz/*.md|projects/ritz/docs/*)     # case globs: * crosses /
            echo doc-examples; return ;;
        .claude/skills/*/*)       rest="${p#.claude/skills/}"; echo "skill:${rest%%/*}" ;;
        .claude/host-env.sh)      echo skill:rz-iterate ;;
        *.md|docs/*) return ;;
        projects/ritz/ritz1/test/*)
                                  echo unit; echo ritz1-bootstrap; echo ritz1-unit; echo matrix ;;
        projects/ritz/ritz1/*)    echo unit; echo ritz1-bootstrap; echo ritz1-unit; echo matrix; echo build-all-ritz1 ;;
        projects/ritz/ritz0/tests/*|projects/ritz/grammars/*|projects/ritz/runtime/*)
                                  echo unit; echo ritz1-bootstrap; echo matrix; echo build-all-ritz1 ;;
        # rz's tests read ritz0's sources: test_build_closure.ritz pins
        # their hash, RITZ0_HASH.
        projects/ritz/ritz0/*)    echo unit; echo ritz1-bootstrap; echo matrix; echo build-all-ritz1; echo pkg:rz ;;
        projects/ritz/ritzlib/*)  echo ritzlib; echo ritzlib-ritz1; echo matrix; echo build-all-ritz1 ;;
        projects/ritz/test/*)     echo ritz-tests; echo matrix ;;
        projects/ritz/examples/*) echo examples ;;
        projects/ritz/tools/*)    echo tools-unit
                                  # A workspace member under tools/
                                  # (ritzgen, crc32-gen) is a package: its
                                  # build and test/ suites.
                                  t="$(pkg_of "$p")"
                                  [[ -z "$t" ]] || { echo ritz1-bootstrap; echo "$t"; } ;;
        projects/ritz/scripts/*)  echo harness-selftest ;;
        projects/ritz/*)          echo unit; echo tools-unit ;;
        projects/builder/*)       echo builder ;;
        projects/rosetta/*)       echo ritz1-bootstrap; echo pkg:wx ;;
        projects/*/*)             rest="${p#projects/}"
                                  ! grep -qxF -- "projects/${rest%%/*}" <<<"$ON_HOLD" || return 0
                                  echo ritz1-bootstrap
                                  # ritz0's test_harland_*.py compile and
                                  # read harland's trees.
                                  [[ "$p" != projects/harland/* ]] || echo unit
                                  if grep -qxF -- "projects/${rest%%/*}" <<<"$EXCLUDED"; then
                                      echo "entry:${rest%%/*}"; return
                                  fi
                                  is_container "projects/${rest%%/*}" || echo "pkg:${rest%%/*}"
                                  pkg_of "$p" ;;
        rz)                       echo build-all; echo pkg:rz ;;
        rz0)                      echo tools-unit; echo build-all ;;
        tools/rz-routes)          echo pkg:rz ;;
        rz.toml)                  echo build-all ;;
    esac
}

# The language: a diff that moves ritz1's build closure (the compilers,
# their grammar and runtime, the ritzlib modules ritz1 imports) plans
# parity:<pkg> where any other plans pkg:<pkg>.  The rule is the gate's
# own, tools/compiler_closure.py, run from this script's
# tree against $ROOT so a scratch repo is judged by today's rule; a missing
# tool or any failure counts as a change.  --proven: a closure a gate has
# already proven (tools/compiler_ledger.py) is no language change.
TOOLS="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd -P)/projects/ritz/tools"
CLOSURE="$TOOLS/compiler_closure.py"

# base_of <range...>: the range's near end (X^! -> X^, A..B -> A, A B -> A).
base_of() {
    case "$1" in
        *^!)  echo "${1%^!}^" ;;
        *..*) local base="${1%%..*}"; echo "${base:-HEAD}" ;;
        *)    echo "$1" ;;
    esac
}

# touches_language <range...>: whether the range moves the compiler closure,
# from its base to $TIP, its far end (plan_targets).
touches_language() {
    [[ -f "$CLOSURE" ]] || return 0
    ! python3 "$CLOSURE" --repo "$ROOT" --tip "$TIP" --proven "$(base_of "$@")" >/dev/null 2>&1
}

# ritz0_outside <files> <range...>: the files ritz0 imports from outside
# ritz0/, at the range's base or $TIP (deleting one moves RITZ0_HASH too).
# Asked only when <files>, the diff, has a candidate; if the tool fails, every
# candidate counts.
ritz0_outside() {
    local candidates
    candidates="$(grep -E '^projects/ritz/.*\.py$' <<<"$1" | grep -v '^projects/ritz/ritz0/')" || return 0
    shift
    python3 "$CLOSURE" --repo "$ROOT" ritz0-outside "$(base_of "$@")" "$TIP" 2>/dev/null \
        || echo "$candidates"
}

# importers_of <files> <range...>: the packages that import what the range
# changed of a package's interface, one per line (tools/api_importers.py, run
# as $CLOSURE is).  Fails when they can't be told.  Asked only when <files>,
# the diff, has a package's module or manifest.
importers_of() {
    grep -E '^projects/.*(\.ritz|/ritz\.toml)$' <<<"$1" | grep -qv '^projects/ritz/' || return 0
    shift
    python3 "$TOOLS/api_importers.py" --repo "$ROOT" "$(base_of "$@")" "$TIP"
}

# The fixed order targets run and are quoted in: the ritz0-only targets,
# cheap and broad first, then ritz1-bootstrap, then every target that runs
# ritz1_bootstrap or ritz1 (with unit ahead of the bootstrap, a fresh
# worktree failed ~6k ritz1 rows on missing binaries and a
# reused one ran them on stale ones).  Ahead of the bootstrap: smoke builds
# the ritz1 it uses itself, check-doc-examples, ritzlib, ritz-tests and
# examples default to ritz0, harness-selftest stubs its binaries in a scratch
# root, tools-ratchets runs --no-ritz1-build and suite-count only collects.
# After it: ritzlib-ritz1 (the ritzlib tests under ritz1), tools-unit (its
# tests run the built ritz1), unit, ritz1-unit, matrix and the package
# sweeps.  A target that runs ritz1 goes after ritz1-bootstrap.  `check`
# compares sets, so a quote in the old order still passes.
ORDER=(smoke doc-examples tools-ratchets suite-count deps-env harness-selftest ritzlib ritz-tests examples ritz1-bootstrap ritzlib-ritz1 tools-unit unit ritz1-unit matrix build-all build-all-ritz1 builder)

# needs_ritz1 <target>: true when <target> fails without a built ritz1 and
# does not build one, so ritz1-bootstrap must run before it.  unit alone: its
# ritz1 fixture fails on a missing binary.  Every other target that runs ritz1
# builds what it needs (a make prerequisite, or ./rz), and tools-unit passes
# without one.
needs_ritz1() { [[ "$1" == unit ]]; }

# plan_targets <range...>: every target for the diff, smoke first, in ORDER,
# then build:/ci:/entry:/parity:/pkg:/skill: targets sorted.
plan_targets() {
    local files t o p extra=() tip last importers every
    local -A want=()
    files="$(git -C "$ROOT" diff --name-only "$@")" || die "bad range: $*"
    # The commit whose tree says where packages are (pkg_of): the range's
    # far end, so rz's `check` and the room's `run` agree.
    last="${*: -1}"
    case "$last" in
        *^!) tip="${last%^!}" ;;
        *..*) tip="${last##*..}"; tip="${tip:-HEAD}" ;;
        *)   if [[ $# -ge 2 ]]; then tip="$last"; else tip=HEAD; fi ;;
    esac
    # Read by targets_of and what it calls (bash's dynamic scope reaches its
    # subshells).
    local MANIFESTS EXCLUDED ON_HOLD ADDED_DELETED RITZ0_OUTSIDE TIP="$tip"
    RITZ0_OUTSIDE="$(ritz0_outside "$files" "$@")"
    MANIFESTS="$(git -C "$ROOT" ls-tree -r --name-only "$tip" -- projects 2>/dev/null | sed -n 's#/ritz\.toml$##p')"
    EXCLUDED="$(git -C "$ROOT" show "$tip:rz.toml" 2>/dev/null \
        | sed -n '/^\[workspace\.exclude\]/,/^\[[a-z]/s/^"\([^"]*\)" *=.*/\1/p')"
    ON_HOLD="$(git -C "$ROOT" show "$tip:rz.toml" 2>/dev/null \
        | sed -n '/^\[workspace\.exclude\]/,/^\[[a-z]/s/^"\([^"]*\)" *= *"on hold.*/\1/p')"
    # The paths the diff adds or removes (a rename is both ends): a
    # projects/**/ritz.toml among them is a workspace member change, which
    # needs pkg:rz (is_added_or_deleted, targets_of).
    ADDED_DELETED="$(git -C "$ROOT" diff --name-status --no-renames --diff-filter=AD "$@" | cut -f2-)"
    want[smoke]=1
    want[tools-ratchets]=1
    while IFS= read -r f; do
        [[ -n "$f" ]] || continue
        while IFS= read -r t; do [[ -n "$t" ]] && want[$t]=1; done < <(targets_of "$f")
    done <<<"$files"
    # A deleted package (a rename, as projects/rzrz -> projects/rz)
    # still appears in the diff under its old path, and targets_of maps it to
    # a pkg: target with no directory at the tip, which would fail. Drop
    # a pkg:/entry: target whose package directory the tip's tree lacks; the
    # added path's target (pkg:rz) is planned on its own. (Directory, not
    # ritz.toml: the planner's own tests use packages with no manifest.)
    # `check` runs this same planner, so the room's quote and rz agree.
    for t in "${!want[@]}"; do
        case "$t" in
            pkg:*|entry:*)
                p="${t#pkg:}"; p="${p#entry:}"
                git -C "$ROOT" cat-file -e "$tip:projects/$p" 2>/dev/null \
                    || unset 'want[$t]' ;;
        esac
    done
    # A diff that touches the language builds its packages under all three
    # compilers (parity:); any other diff under ritz1 alone
    # (pkg:).
    if touches_language "$@"; then
        for t in "${!want[@]}"; do
            [[ "$t" == pkg:* ]] || continue
            unset 'want[$t]'; want[parity:${t#pkg:}]=1
        done
    fi
    # The importers of a changed interface, but not one the plan builds
    # already: by its own target, or in a sweep, which builds every package
    # rz.toml does not exclude.
    if ! importers="$(importers_of "$files" "$@")"; then
        echo "smoke-plan: can't tell the importers of this diff: build-all" >&2
        importers=""; [[ -n "${want[build-all-ritz1]:-}" ]] || want[build-all]=1
    fi
    every="${want[build-all]:-}${want[build-all-ritz1]:-}"
    while IFS= read -r p; do
        [[ -n "$p" && -z "${want[pkg:$p]:-}${want[parity:$p]:-}${want[entry:$p]:-}" ]] || continue
        [[ -z "$every" ]] || grep -qxF -- "projects/$p" <<<"$EXCLUDED" || continue
        want[build:$p]=1
    done <<<"$importers"
    # tools-unit runs all of tools/ and unit all of ritz0, its -m inproc
    # half included: both, and the ratchets are covered.
    [[ -z "${want[tools-unit]:-}" || -z "${want[unit]:-}" ]] || unset 'want[tools-ratchets]'
    # Neither checks the ritz0 suite's test-count cap: whatever runs
    # that suite holds it to the cap too.
    [[ -z "${want[unit]:-}" ]] || want[suite-count]=1
    for t in "${!want[@]}"; do
        if needs_ritz1 "$t"; then want[ritz1-bootstrap]=1; fi
    done
    # rz's test.sh runs the corpus check itself.
    [[ -z "${want[pkg:rz]:-}${want[parity:rz]:-}" ]] || unset 'want[deps-env]'
    for o in "${ORDER[@]}"; do [[ -n "${want[$o]:-}" ]] && echo "$o"; done
    for t in "${!want[@]}"; do case "$t" in build:*|entry:*|pkg:*|parity:*|skill:*|ci:*) extra+=("$t") ;; esac; done
    [[ ${#extra[@]} -eq 0 ]] || printf '%s\n' "${extra[@]}" | sort
}

range_args() { if [[ $# -eq 0 ]]; then echo "HEAD^" "HEAD"; else echo "$@"; fi; }

# all_targets [<rev-range>] [+<target>...]: the plan (the floor), then each
# `+<target>` the room added by judgment (ROOM.md step 6) that the plan
# lacks, in the order given, ritz1-bootstrap ahead of one that needs it.  An
# unknown extra is an error, not a skip.
all_targets() {
    local a range=() extras=() planned t u
    for a in "$@"; do
        case "$a" in +*) extras+=("${a#+}") ;; *) range+=("$a") ;; esac
    done
    # shellcheck disable=SC2046  # range words
    planned="$(plan_targets $(range_args "${range[@]}"))" || exit 2
    echo "$planned"
    for t in "${extras[@]}"; do
        cmd_of "$t" >/dev/null || exit 2
        for u in $(needs_ritz1 "$t" && echo ritz1-bootstrap) "$t"; do
            grep -qxF -- "$u" <<<"$planned" && continue
            planned+=$'\n'"$u"; echo "$u"
        done
    done
}

cmd_plan() {
    local t names
    names="$(all_targets "$@")" || exit 2
    while IFS= read -r t; do printf '%s\t%s\n' "$t" "$(cmd_of "$t")"; done <<<"$names"
}

require_clean() {
    git -C "$ROOT" diff --quiet HEAD -- && git -C "$ROOT" diff --cached --quiet HEAD -- \
        || die "uncommitted changes: commit (squash) first, so the quote names what ran"
}

# smoke_slots: how many runs may work at once on this host.
smoke_slots() {
    local n="${RZ_SMOKE_SLOTS:-}"
    if [[ -z "$n" ]]; then
        n=$((($(nproc) + 5) / 10)); [[ $n -ge 1 ]] || n=1
    fi
    [[ "$n" =~ ^[1-9][0-9]*$ ]] || die "RZ_SMOKE_SLOTS must be a whole number >= 1: '$n'"
    echo "$n"
}

# take_slot <n>: wait for one of the host's <n> smoke slots, then hold it on
# fd 8 until this process exits.  The dir is one fixed path, not $TMPDIR or
# $XDG_RUNTIME_DIR, which differ between a room and a login shell.
take_slot() {
    local n="$1" dir="${RZ_SMOKE_SLOT_DIR:-/tmp/rz-smoke-slots}" i said=-60
    mkdir -p "$dir" && [[ -w "$dir" ]] || die "can't write the smoke slot dir $dir"
    while :; do
        for ((i = 0; i < n; i++)); do
            exec 8>>"$dir/slot-$i" || die "can't open $dir/slot-$i"
            flock -n 8 && return
        done
        exec 8>&-
        if ((SECONDS - said >= 60)); then
            echo "WAIT smoke slot ($n of $n busy)" >&2; said=$SECONDS
        fi
        # Without fd 9, or a killed waiter's sleep would go on holding the tree.
        sleep "${RZ_SMOKE_POLL:-5}" 9>&-
    done
}

# trim_cache: bound the shared compiler cache to its cap with the tree's own
# `cas.py gc`, as every full gate ends (ci_local.trim_cas): a host that runs
# rooms but few gates otherwise grows it without limit (104 GB on
# omegalisk).  Its output goes to stderr and its failure is a warning: the
# run's verdict is its targets'.  Rooms share the store, so a trim already
# under way is enough: the lock is taken without waiting, and the loser skips.
# The store is cas.default_root's.
trim_cache() {
    local store="${RITZ_CACHE_DIR:-$HOME/.cache/ritz/cas}" cas="$ROOT/projects/ritz/cas.py"
    [[ -f "$cas" ]] || { echo "warning: no $cas: compiler cache not trimmed" >&2; return 0; }
    mkdir -p "$store" 2>/dev/null || { echo "warning: can't create $store: compiler cache not trimmed" >&2; return 0; }
    {
        if ! flock -n 7; then
            echo "smoke-plan: another run is trimming $store: trim skipped" >&2
        elif ! (cd "$ROOT" && python3 "$cas" gc) 7>&- 8>&- 9>&- >&2; then
            echo "warning: \`cas.py gc\` failed: compiler cache not trimmed" >&2
        fi
    } 7>>"$store/.smoke-gc.lock"
}

# cmd_run [--resume] [<rev-range>] [+<target>...]
cmd_run() {
    local head t rc=0 r names=() failed=() lock slots a args=() resume="" record key stale=""
    local -A passed=()
    for a in "$@"; do
        if [[ "$a" == --resume ]]; then resume=1; else args+=("$a"); fi
    done
    set -- "${args[@]}"
    require_clean
    slots="$(smoke_slots)" || exit 2
    # One run per tree. The lock is fd 9, which every target inherits, so it
    # is held until the last process of a run exits: a run stopped mid-way
    # leaves its builds running, and a new run beside them (or a rebase under
    # them) links one tree's objects by another's import closure and shares
    # their log.
    lock="$(git -C "$ROOT" rev-parse --absolute-git-dir)/smoke-plan.lock"
    exec 9>>"$lock"
    flock -n 9 || die "an earlier run's processes still hold this tree ($(cat "$lock"); \`fuser -v $lock\` lists them): wait for them to exit, or kill them, then run again"
    echo "run pid $$" > "$lock"
    # A bad range or +<target> fails now, not after the wait.
    all_targets "$@" >/dev/null || exit 2
    take_slot "$slots"
    # The tree may have moved during the wait: what is quoted is what runs.
    require_clean
    head="$(git -C "$ROOT" rev-parse HEAD)"
    r="$(all_targets "$@")" || exit 2
    mapfile -t names <<<"$r"
    echo "smoke-plan: ${head:0:12}: ${names[*]}" >&2
    # The record: the key, then a line per target that passed.
    record="${lock%.lock}.passed"; key="$head ${names[*]}"
    if [[ -n "$resume" && -f "$record" && "$(head -n 1 "$record")" == "$key" ]]; then
        while IFS= read -r t; do passed[$t]=1; done < <(tail -n +2 "$record")
    else
        [[ -z "$resume" ]] || echo "smoke-plan: no record of this commit and plan: running every target" >&2
        echo "$key" > "$record" || die "can't write $record"
    fi
    # Targets run without fd 8: a process one of them leaks must not hold a
    # slot the whole host needs (fd 9 still marks the tree as busy).
    for t in "${names[@]}"; do
        if [[ -n "${passed[$t]:-}" ]]; then
            echo "=== [$t] EXIT=0 (earlier run)" >&2; continue
        fi
        echo "=== [$t] $(cmd_of "$t")" >&2
        if [[ -n "${RZ_SMOKE_RUNNER:-}" ]]; then
            (cd "$ROOT" && "$RZ_SMOKE_RUNNER" "$t" "$(cmd_of "$t")") 8>&-; r=$?
        else
            (cd "$ROOT" && bash -c "$(cmd_of "$t")") 8>&-; r=$?
        fi
        echo "=== [$t] EXIT=$r" >&2
        if [[ $r -ne 0 ]]; then
            failed+=("$t"); [[ $r -le $rc ]] || rc=$r
            [[ "$t" != ritz1-bootstrap ]] || stale=1
        elif [[ -z "$stale" && "$(git -C "$ROOT" rev-parse HEAD)" == "$head" ]]; then
            echo "$t" >> "$record"
        fi
    done
    [[ "$(git -C "$ROOT" rev-parse HEAD)" == "$head" ]] || { rc=99; echo "HEAD moved during the run" >&2; }
    [[ ${#failed[@]} -eq 0 ]] || echo "FAILED: ${failed[*]}" >&2
    trim_cache
    echo "smoke ${head:0:12} [${names[*]}] EXIT=$rc"
    return $rc
}

# spec_covers <target> <" full ">: whether a spec-tier gate (run-gate.sh's
# room default) ran <target>.  Its steps run smoke, both doc-example checks,
# the tools/ suite, ritz1's build, ritzlib under ritz1_bootstrap and ritz1 and
# `rz build --all`; tools-ratchets' other half, ritz0's in-process tests, is
# in every train's precheck, as for a full gate quote.  ritz1-unit and the
# matrix are compiler steps the gate leaves out when the diff does not move
# ritz1's build closure, so the spec tier does not vouch for them.  A pkg:
# target is covered when its package is in FULL (ci_local's SPEC FULL line:
# the packages the gate's diff touched, `rz test --full`), or FULL is `*` (a
# gate with no base runs every package in full).  A build: target is one of
# `rz build --all`'s, unless rz.toml excludes it.  Nothing else: no parity
# sweep, skill test, ci: pin, ritz0 suite or builder image.
spec_covers() {
    case "$1" in
        smoke|doc-examples|tools-unit|tools-ratchets|ritz1-bootstrap|ritzlib-ritz1|build-all) return 0 ;;
        build:*) ! git -C "$ROOT" show "$sha:rz.toml" 2>/dev/null | grep -q "^\"projects/${1#build:}\" *=" ;;
        pkg:*) [[ "$2" == " * " || "$2" == *" ${1#pkg:} "* ]] ;;
        *) return 1 ;;
    esac
}

# car_range <sha>: the range <sha>'s car boards with: from the nearest commit
# below it that is on origin/main or a train's tail, by SHA or by patch (a
# train cherry-picks its cars; train.sh's build_on matches them the same way).
# <sha> alone if it is one commit, or is itself on main or a tail.
car_range() {
    local sha="$1" refs=refs/remotes/origin c p base commits=() bases=()
    local -A landed=() patch=()
    mapfile -t bases < <(git -C "$ROOT" for-each-ref --format='%(objectname)' "$refs/main" "$refs/rz-train/")
    if [[ ${#bases[@]} -gt 0 ]]; then
        mapfile -t commits < <(git -C "$ROOT" rev-list --first-parent "$sha" --not "${bases[@]}")
    fi
    [[ ${#commits[@]} -gt 1 ]] || { echo "$sha^!"; return; }
    while read -r p c; do landed[$p]=1; done \
        < <(git -C "$ROOT" log -p --no-color --format='commit %H' "${bases[@]}" --not "$sha" | git patch-id --verbatim)
    while read -r p c; do patch[$c]="$p"; done \
        < <(git -C "$ROOT" log -p --no-color --format='commit %H' "$sha" --not "${bases[@]}" | git patch-id --verbatim)
    base="${commits[-1]}^"
    for c in "${commits[@]:1}"; do
        p="${patch[$c]:-}"
        if [[ -n "$p" && -n "${landed[$p]:-}" ]]; then base="$c"; break; fi
    done
    echo "$base..$sha"
}

# cmd_check [<base>..]<sha> <quote...>: does the REAP quote cover <sha>'s car?
cmd_check() {
    [[ $# -ge 2 ]] || die "usage: $0 check [<base>..]<sha> <quote>"
    local sha q got want missing=() t base="" range
    if [[ "$1" == *..* ]]; then
        base="$(git -C "$ROOT" rev-parse -q --verify "${1%%..*}^{commit}")" || { echo "REFUSED: no such commit ${1%%..*}"; return 1; }
        set -- "${1##*..}" "${@:2}"
    fi
    sha="$(git -C "$ROOT" rev-parse -q --verify "$1^{commit}")" || { echo "REFUSED: no such commit $1"; return 1; }
    range="${base:+$base..$sha}"; range="${range:-$(car_range "$sha")}"
    shift; q="$*"
    if [[ "$q" =~ ^gate\ [^\ ]+\ SHA=([0-9a-f]{7,40})(\ TIER=(train|release))?\ EXIT=(0|2\ budget-only:.*)$ ]]; then
        [[ "$sha" == "${BASH_REMATCH[1]}"* ]] || { echo "REFUSED: gate quote is for ${BASH_REMATCH[1]}, not ${sha:0:12}"; return 1; }
        echo "OK full gate ${sha:0:12}"; return 0
    fi
    if [[ "$q" =~ ^gate\ [^\ ]+\ SHA=([0-9a-f]{7,40})\ TIER=spec\ FULL=\[([^]]*)\]\ EXIT=(0|2\ budget-only:.*)$ ]]; then
        [[ "$sha" == "${BASH_REMATCH[1]}"* ]] || { echo "REFUSED: spec gate quote is for ${BASH_REMATCH[1]}, not ${sha:0:12}"; return 1; }
        local full=" ${BASH_REMATCH[2]} "
        want="$(plan_targets "$range")"
        while IFS= read -r t; do spec_covers "$t" "$full" || missing+=("$t"); done <<<"$want"
        if [[ ${#missing[@]} -gt 0 ]]; then
            echo "REFUSED: spec gate for ${sha:0:12} does not cover ${missing[*]} (FULL=[${BASH_REMATCH[2]}]; the plan: $(tr '\n' ' ' <<<"$want" | sed 's/ $//')): quote a smoke run or a train-tier gate"
            return 1
        fi
        echo "OK spec gate ${sha:0:12} [$(tr '\n' ' ' <<<"$want" | sed 's/ $//')]"; return 0
    fi
    if [[ "$q" =~ ^verified\ ([a-z0-9:+_-]+)\ on\ [0-9a-f]{7,40}(\ \((.*)\))?$ ]]; then
        local tl="${BASH_REMATCH[1]}" paren="${BASH_REMATCH[3]}"
        if [[ "$paren" =~ ([0-9]+)\ failed ]] && [[ "${BASH_REMATCH[1]}" != 0 ]]; then
            echo "REFUSED: verified line reports failures: $paren"; return 1
        fi
        got=" ${tl//+/ } "
        want="$(plan_targets "$range")"
        while IFS= read -r t; do [[ "$got" == *" $t "* ]] || missing+=("$t"); done <<<"$want"
        [[ ${#missing[@]} -eq 0 ]] || { echo "REFUSED: verified line for ${sha:0:12} misses ${missing[*]}"; return 1; }
        echo "OK verified (interim form) ${sha:0:12}"; return 0
    fi
    if [[ ! "$q" =~ ^smoke\ ([0-9a-f]{7,40})\ \[([^]]*)\]\ EXIT=([0-9]+)$ ]]; then
        echo "REFUSED: not a smoke quote (smoke <sha12> [<targets>] EXIT=0) or gate quote: $q"; return 1
    fi
    [[ "$sha" == "${BASH_REMATCH[1]}"* ]] || { echo "REFUSED: smoke quote is for ${BASH_REMATCH[1]}, not ${sha:0:12}"; return 1; }
    [[ "${BASH_REMATCH[3]}" == 0 ]] || { echo "REFUSED: smoke EXIT=${BASH_REMATCH[3]}"; return 1; }
    got=" ${BASH_REMATCH[2]} "
    want="$(plan_targets "$range")"
    while IFS= read -r t; do [[ "$got" == *" $t "* ]] || missing+=("$t"); done <<<"$want"
    if [[ ${#missing[@]} -gt 0 ]]; then
        echo "REFUSED: smoke quote for ${sha:0:12} misses ${missing[*]} (the plan: $(tr '\n' ' ' <<<"$want"| sed 's/ $//'))"; return 1
    fi
    echo "OK smoke ${sha:0:12} [$(tr '\n' ' ' <<<"$want" | sed 's/ $//')]"
}

case "${1:-}" in
    plan)  shift; cmd_plan "$@" ;;
    run)   shift; cmd_run "$@" ;;
    check) shift; cmd_check "$@" ;;
    *)     die "usage: $0 plan|run [--resume] [<rev-range>] [+<target>...] | check [<base>..]<sha> <quote>" ;;
esac
