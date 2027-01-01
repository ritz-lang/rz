#!/usr/bin/env bash
# Tests for smoke-plan.sh in a scratch repo.
# Run: bash test-smoke-plan.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SP="$HERE/smoke-plan.sh"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
# Every run ends by trimming the compiler cache: never the host's store.
export RITZ_CACHE_DIR="$T/cache/cas"
fails=0
ok()  { echo "ok   - $1"; }
bad() { echo "FAIL - $1"; fails=$((fails + 1)); }
eq()  { [[ "$1" == "$2" ]] && ok "$3" || { bad "$3"; echo "     | got '$1', want '$2'"; }; }
has() { grep -qE "$2" <<<"$1" && ok "$3" || { bad "$3"; echo "$1" | sed 's/^/     | /'; }; }

export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
R="$T/repo"; git init -q -b main "$R"; cd "$R" || exit 1
# The rz and wx packages, which every real tree has; the planner drops a
# pkg: whose directory the tip lacks, theirs included.
mkdir -p projects/{rz,wx}; echo x | tee projects/{rz,wx}/.keep >/dev/null
echo x > README.md; git add .; git commit -qm init
# change <path>...: one commit adding a comment to each path, a new ritz.toml
# after a [package] (the planner reads manifests and modules); prints its SHA.
change() {
    local p
    for p in "$@"; do
        mkdir -p "$(dirname "$p")"
        [[ "$p" != */ritz.toml || -e "$p" ]] || printf '[package]\nname = "p"\n' > "$p"
        echo "# $RANDOM" >> "$p"
    done
    git add -A; git commit -qm "change $*"; git rev-parse HEAD
}
# targets [<range>]: the plan's target names on one line.
targets() { bash "$SP" plan "$@" | cut -f1 | paste -sd' '; }

# 1. The path -> targets mapping, one rule at a time.
change docs/a.md >/dev/null;                    eq "$(targets)" "smoke tools-ratchets" "a doc-only diff is smoke and the ratchets"
change projects/ritz/README.md >/dev/null;      eq "$(targets)" "smoke doc-examples tools-ratchets" "a ritz doc checks its examples"
change projects/ritz/ritz0/x.py >/dev/null;     eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit matrix build-all-ritz1 parity:rz" "ritz0 runs the full unit suite, ritz1-bootstrap, the matrix, every package under ritz1 and rz's tests"
change projects/ritz/runtime/r.c >/dev/null;    eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit matrix build-all-ritz1" "the runtime runs the compiler set (every package links it)"
change projects/ritz/ritz1/src/m.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit ritz1-unit matrix build-all-ritz1" "ritz1/src runs the compiler set, its unit suites and every package under ritz1"
change projects/ritz/grammars/g.grammar >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit matrix build-all-ritz1" "the grammar runs the compiler set (regen-check is in the matrix)"
change projects/ritz/ritzlib/v.ritz >/dev/null; eq "$(targets)" "smoke tools-ratchets ritzlib ritzlib-ritz1 matrix build-all-ritz1" "ritzlib runs its tests under ritz0 and ritz1, the matrix and every package under ritz1"
change projects/ritz/test/t.ritz >/dev/null;    eq "$(targets)" "smoke tools-ratchets ritz-tests matrix" "ritz/test runs the language tests and the matrix"
change projects/ritz/examples/e.ritz >/dev/null; eq "$(targets)" "smoke tools-ratchets examples" "examples run the examples"
change projects/ritz/tools/t.py >/dev/null;     eq "$(targets)" "smoke tools-ratchets tools-unit" "tools run tools-unit (and the ratchets: no unit for ritz0's half)"
change projects/ritz/scripts/s.sh >/dev/null;   eq "$(targets)" "smoke tools-ratchets harness-selftest" "scripts run the harness self-tests"
change projects/ritz/build.py >/dev/null;       eq "$(targets)" "smoke suite-count ritz1-bootstrap tools-unit unit" "other ritz files run unit and tools-unit"
change projects/nexus/src/n.ritz >/dev/null;    eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap pkg:nexus" "a package builds the compilers, then its own build and tests"
# projects/builder has no ritz.toml (a Dockerfile, not a
# package), so pkg:builder would be `./rz build builder`, which fails.  Its
# own test builds the image, which bootstraps the compilers inside it.
change projects/builder/Dockerfile >/dev/null;  eq "$(targets)" "smoke tools-ratchets builder" "the builder image runs its own image test, not a package build"
has "$(bash "$SP" plan)" "^builder	bash projects/builder/test.sh$" "the builder target runs projects/builder/test.sh"
# projects/rosetta (the Wine fork's patches) has no ritz.toml either; wx builds it.
change projects/rosetta/patches/p.patch >/dev/null; eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap pkg:wx" "the Wine fork runs wx's build and tests, not its own"
change .claude/skills/rz-iterate/train.sh >/dev/null
eq "$(targets)" "smoke tools-ratchets tools-unit skill:rz-iterate" "a skill runs its own tests and tools-unit"
# tools/test_provision_room.py and test_smoke.py assert
# SKILL.md's text, so a .claude/ change (markdown included) runs tools-unit.
change .claude/skills/rz-iterate/SKILL.md >/dev/null
eq "$(targets)" "smoke tools-ratchets tools-unit skill:rz-iterate" "a skill's SKILL.md runs tools-unit and the skill's tests"
# A skill of pages and no scripts (agast) still plans skill:<name>, and its
# command passes: shellcheck over an unmatched *.sh glob fails on the
# literal pattern, and a failing test script still fails the target.
change .claude/skills/docsonly/SKILL.md >/dev/null
skill_cmd() { bash "$SP" plan | grep "^skill:$1	" | cut -f2-; }
( bash -c "$(skill_cmd docsonly)" ) >/dev/null 2>&1; eq "$?" 0 "a skill with no scripts passes its skill: target"
printf 'exit 3\n' > .claude/skills/docsonly/test-fails.sh; git add -A; git commit -qm "failing skill test"
( bash -c "$(skill_cmd docsonly)" ) >/dev/null 2>&1; eq "$?" 1 "a skill's failing test script still fails its skill: target"
git rm -rq .claude/skills/docsonly; git commit -qm "drop docsonly"
change .claude/settings.json >/dev/null;        eq "$(targets)" "smoke tools-ratchets tools-unit" "any other .claude/ file runs tools-unit"
change .claude/host-env.sh >/dev/null;          eq "$(targets)" "smoke tools-ratchets tools-unit skill:rz-iterate" "host-env.sh runs tools-unit and rz-iterate's tests"
toml="$(change rz.toml)";                       eq "$(targets)" "smoke tools-ratchets deps-env build-all" "the workspace manifest builds everything and checks the deps-env corpus"
change .github/workflows/main.yml >/dev/null;   eq "$(targets)" "smoke tools-ratchets" "CI config is smoke and the ratchets (the train gate covers the rest)"
# Train 814a64f4 went red on tools/test_ritz1_kind_match.py, a
# ratchet that reads ritz1 sources, which the compiler set never ran.
change projects/ritz/grammars/h.grammar >/dev/null
has "$(bash "$SP" plan)" "^tools-ratchets	make -C projects/ritz tools-ratchets$" "tools-ratchets runs the Makefile's source-reading subset"
# tools-unit runs all of tools/ and unit all of ritz0, so a diff that needs
# both runs them instead.
change projects/ritz/ritz1/src/k.ritz projects/ritz/tools/k.py >/dev/null
eq "$(targets)" "smoke suite-count ritz1-bootstrap tools-unit unit ritz1-unit matrix build-all-ritz1" "tools-unit subsumes tools-ratchets"
change projects/ritz/ritz1/src/k.ritz .claude/settings.json >/dev/null
eq "$(targets)" "smoke suite-count ritz1-bootstrap tools-unit unit ritz1-unit matrix build-all-ritz1" "and so does a .claude/ change's tools-unit"

# Every car runs the ratchets (~15 s), not only a compiler change: two cars
# broke a pin their smoke never ran.  Only
# tools-unit and unit together subsume them (tools/ and all of ritz0).
change projects/ritz/tools/v.py >/dev/null
has "$(bash "$SP" plan)" "^tools-ratchets	" "tools-unit alone does not subsume the ratchets (ritz0's -m inproc half)"
change projects/ritz/build.py >/dev/null
eq "$(targets)" "smoke suite-count ritz1-bootstrap tools-unit unit" "tools-unit and unit together do"

# The tree guards (tracked *.orig/*.rej, liveness) run in tools-ratchets and
# tools-unit, so every plan must hold one of the two.  A car once tracked
# ritz1/src/monomorph.ritz.orig and planned no tools-unit.
mark="$(git rev-parse HEAD)"
change projects/ritz/ritz1/src/monomorph.ritz.orig >/dev/null
has "$(bash "$SP" plan)" "^tools-ratchets	" "a ritz1-only leftover runs the tree guards (tools-ratchets)"
for p in docs/g.md projects/ritz/README.md projects/ritz/ritz0/g.py projects/ritz/ritzlib/g.ritz \
         projects/ritz/test/g.ritz projects/ritz/examples/g.ritz projects/ritz/scripts/g.sh \
         projects/ritz/build.py projects/builder/g projects/nexus/g.ritz projects/harland/g.ritz \
         .claude/skills/rz-iterate/g.sh rz.toml .github/g.yml; do
    change "$p" >/dev/null
    has "$(targets)" "(^| )tools-(ratchets|unit)( |$)" "$p plans the tree guards"
done
git reset -q --hard "$mark"   # keep later ranges ($toml^..HEAD) as they were

# Two red trains from cars whose smoke passed.  One changed ritz1/src and
# broke ritz1/test (ritz1-unit, which nothing planned); one changed a
# package that only ritz1 could not build (pkg: built with ritz0).
change projects/ritz/ritz1/test/test_v.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit ritz1-unit matrix" "ritz1/test runs ritz1's unit suites (no package sweep: no compiler change)"
has "$(bash "$SP" plan)" "^ritz1-unit	make -C projects/ritz ritz1-unit$" "ritz1-unit runs the Makefile's ritz1 unit suites"
has "$(bash "$SP" plan +ritz1-tools-unit)" "^ritz1-tools-unit	make -C projects/ritz ritz1-tools-unit$" "the monomorphisation baseline is available as a room extra"
change projects/ritz/ritz1/src/n.ritz >/dev/null
has "$(bash "$SP" plan)" "^build-all-ritz1	make -C projects/ritz build-all-ritz1$" "build-all-ritz1 builds every package under ritz1_bootstrap and ritz1"
change projects/ritz/docs/LANGUAGE_SPEC.md >/dev/null
eq "$(targets)" "smoke doc-examples tools-ratchets build-all-ritz1" "a language spec change builds every package under ritz1"
change projects/ritz/docs/TESTING.md >/dev/null
eq "$(targets)" "smoke doc-examples tools-ratchets" "other ritz docs do not"
# ritz0 and ritz1 are at parity, so a diff that does not touch the language
# builds and tests a package under ritz1 alone: pkg:.  A diff that does gets
# parity:, the package under all three compilers.  "Touches the language" is
# the gate's own rule:
# the diff moves ritz1's build closure (tools/compiler_closure.py: the
# compilers, the grammar, the runtime, the ritzlib modules ritz1 imports).
mkdir -p projects/ritz/ritz1/src
printf 'import ritzlib.v\n' > projects/ritz/ritz1/src/main.ritz
git add -A; git commit -qm "ritz1 imports ritzlib.v"
change projects/harland/netstack/src/arp.ritz >/dev/null
pk="$(bash "$SP" plan | grep '^pkg:harland	')"
has "$pk" "\./rz build harland --compiler ritz1 " "a package builds under ritz1"
has "$pk" "\./rz test harland --compiler ritz1 " "and runs its tests under ritz1"
eq "$(bash "$SP" plan | grep -c 'ritz0')" 0 "a package-only diff names no ritz0 command"
for lang in projects/ritz/ritz0/x.py projects/ritz/ritz1/src/m.ritz projects/ritz/grammars/g.grammar \
            projects/ritz/runtime/r.c projects/ritz/ritzlib/v.ritz; do
    mark="$(git rev-parse HEAD)"
    change "$lang" projects/indium/src/i.ritz >/dev/null
    has "$(targets)" " parity:indium( |$)" "$lang with a package plans parity:, not pkg:"
    has "$(bash "$SP" plan | grep '^parity:indium	')" "for c in ritz0 ritz1_bootstrap ritz1;" "and parity: builds under ritz0 too ($lang)"
    git reset -q --hard "$mark"
done
mark="$(git rev-parse HEAD)"
change projects/indium/src/i.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap pkg:indium" "a pure indium diff plans pkg:indium"
eq "$(bash "$SP" plan | grep -c 'ritz0')" 0 "and names no ritz0 command"
eq "$(RZ_GATE_COMPILER=1 targets | grep -o 'parity:indium')" "parity:indium" "RZ_GATE_COMPILER=1 plans parity: whatever the diff"
git reset -q --hard "$mark"
# A closure a gate has already proven (tools/compiler_ledger.py) is no
# language change: the package plans pkg:, not parity:.
TOOLS="$HERE/../../../projects/ritz/tools"
change projects/ritz/ritz1/src/m.ritz projects/indium/src/i.ritz >/dev/null
has "$(RZ_COMPILER_LEDGER_REMOTE=none targets)" " parity:indium( |$)" "an unproven closure plans parity:"
RZ_COMPILER_LEDGER_REMOTE=none python3 - "$TOOLS" "$(python3 "$TOOLS/compiler_closure.py" --repo "$R" key HEAD)" "$(git rev-parse HEAD)" <<'EOF'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import compiler_ledger as L
L.record(Path("."), [L.Proof(sys.argv[2], L.SUITES, sys.argv[3], "2026-12-18T00:00:00Z", "train")])
EOF
has "$(RZ_COMPILER_LEDGER_REMOTE=none targets)" " pkg:indium( |$)" "a closure a gate proved plans pkg:"
eq "$(RZ_COMPILER_LEDGER_REMOTE=none RZ_GATE_COMPILER=1 targets | grep -o 'parity:indium')" "parity:indium" "RZ_GATE_COMPILER=1 plans parity: even on a proven closure"
git update-ref -d refs/rz/compiler-proven
git reset -q --hard "$mark"
change projects/ritz/ritzlib/net.ritz projects/indium/src/i.ritz >/dev/null
has "$(targets)" " pkg:indium( |$)" "a ritzlib module ritz1 does not import leaves the closure alone: pkg:"
has "$(targets)" "ritzlib-ritz1" "and still runs ritzlib's own tests under ritz1"
has "$(bash "$SP" plan +parity:indium)" "^parity:indium	" "a room may still add parity: as an extra"
git reset -q --hard "$mark"   # keep later ranges ($toml^..HEAD) as they were
# Run the commands against stubs: rz logs its args (and fails a ritz1 build),
# known_failures.py excuses harland under ritz1 only.
mkdir -p "$T/stub/projects/ritz/tools"
printf '#!/usr/bin/env bash\necho "$*" >> rz.log\n[[ "$*" != "build harland --compiler ritz1" ]]\n' > "$T/stub/rz"
chmod +x "$T/stub/rz"
printf 'print("")\n' > "$T/stub/projects/ritz/tools/known_failures.py"
(cd "$T/stub" && bash -c "$(cut -f2 <<<"$pk")" >out.log 2>&1); rc=$?
eq "$(paste -sd'|' "$T/stub/rz.log")" "build harland --compiler ritz1|test harland --compiler ritz1" \
    "pkg: builds and tests under ritz1 alone, in full"
eq "$rc" 1 "a failed build fails the target"
printf '#!/usr/bin/env bash\necho "$*" >> rz.log\n[[ "$*" != "test harland --compiler ritz1" ]]\n' > "$T/stub/rz"
: > "$T/stub/rz.log"
(cd "$T/stub" && bash -c "$(cut -f2 <<<"$pk")" >out.log 2>&1); rc=$?
eq "$rc" 1 "failing tests fail the target"
# A known-failures/ entry naming ritz1 excuses what it names, as
# `rz build --all` and `rz test --all --compiler ritz1` excuse it:
# a `build` entry the build and the tests, a `parity` entry the tests.
printf '#!/usr/bin/env bash\necho "$*" >> rz.log\n' > "$T/stub/rz"
for g in build parity; do
    printf 'import sys\nif sys.argv[-3:] == ["%s", "--compiler", "ritz1"]:\n    print("harland\\tAGAST #1: stub")\n' "$g" \
        > "$T/stub/projects/ritz/tools/known_failures.py"
    : > "$T/stub/rz.log"
    (cd "$T/stub" && bash -c "$(cut -f2 <<<"$pk")" >out.log 2>&1); rc=$?
    eq "$rc" 0 "a ritz1 \`$g\` entry excuses the package"
    eq "$(grep -c -- '^test harland' "$T/stub/rz.log")" 0 "and its tests do not run ($g)"
    has "$(cat "$T/stub/out.log")" "excused by known-failures/" "and it says so ($g)"
done
eq "$(paste -sd'|' "$T/stub/rz.log")" "build harland --compiler ritz1" "a parity entry still builds the package"
# parity: is the three-compiler sweep: each build in full, an excused
# compiler skipped, then the tests under ritz1 and ritz1_bootstrap.
pp="$(bash "$SP" plan +parity:harland | grep '^parity:harland	')"
printf '#!/usr/bin/env bash\necho "$*" >> rz.log\n[[ "$*" != "build harland --compiler ritz1_bootstrap" ]]\n' > "$T/stub/rz"
printf 'import sys\nif sys.argv[-1] == "ritz1":\n    print("harland\\tAGAST #1: stub")\n' > "$T/stub/projects/ritz/tools/known_failures.py"
: > "$T/stub/rz.log"
(cd "$T/stub" && bash -c "$(cut -f2 <<<"$pp")" >out.log 2>&1); rc=$?
eq "$(paste -sd'|' "$T/stub/rz.log")" "build harland --compiler ritz0|build harland --compiler ritz1_bootstrap|test harland|test harland --compiler ritz1_bootstrap" \
    "parity: builds under each compiler in full, skips an excused one, then tests under ritz1 and ritz1_bootstrap"
eq "$rc" 1 "a failed build under ritz1_bootstrap fails parity:"
has "$(cat "$T/stub/out.log")" "build under ritz1 excused" "and says which build it skipped"
for g in build parity; do
    printf 'import sys\nif sys.argv[-3:] == ["%s", "--compiler", "ritz1_bootstrap"]:\n    print("harland\\tAGAST #1: stub")\n' "$g" \
        > "$T/stub/projects/ritz/tools/known_failures.py"
    : > "$T/stub/rz.log"
    (cd "$T/stub" && bash -c "$(cut -f2 <<<"$pp")" >out.log 2>&1)
    eq "$(grep -c -- '^test harland --compiler ritz1_bootstrap$' "$T/stub/rz.log")" 0 "parity: skips the ritz1_bootstrap tests on a \`$g\` entry"
done
# A nested package (its own ritz.toml) is built by itself too: an
# arp.ritz in harland/netstack, which harland's own build never compiles.
# The enclosing package stays (harland builds its nested *_abi deps).  An
# excluded dir (rz.toml [workspace.exclude]) is not a package of its own.
printf '[workspace.exclude]\n"projects/harland/boot" = "harland builds it"\n' > rz.toml
change projects/harland/ritz.toml projects/harland/netstack/ritz.toml projects/harland/boot/ritz.toml >/dev/null
change projects/harland/netstack/src/arp.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland pkg:harland/netstack" "a nested package's change builds it and its enclosing package"
change projects/harland/boot/src/b.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland" "an excluded nested dir is its enclosing package's"
change projects/harland/kernel/src/k.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland" "the enclosing package's own files build it alone"
nest="$(git rev-parse HEAD~2)"; git mv -k projects/harland/netstack/ritz.toml projects/harland/netstack/x.toml; git commit -qm unnest
eq "$(targets "$nest^!")" "smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland pkg:harland/netstack" "the planned commit's tree decides, not the work tree"
git reset -q --hard HEAD~1
# A top-level dir with no ritz.toml of its own but packages nested below it
# (larb: standards docs, and the ritz-stats tool) is a container, not a
# package: `./rz build larb` finds no project.  Its nested package's change
# plans that package alone, and its other files plan none.
mark="$(git rev-parse HEAD)"
change projects/docs/tools/stats/ritz.toml >/dev/null
change projects/docs/tools/stats/src/s.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap pkg:docs/tools/stats" "a container's nested package plans that package, not the container"
change projects/docs/tools/metrics/metrics.py >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap" "a container's file outside any package plans no pkg:"
git reset -q --hard "$mark"
# A boot script added or renamed must be named in boot_suites.md, so it plans
# test_harland_suite_drivers.py; an edit to one that exists does not.
mark="$(git rev-parse HEAD)"
change projects/indium/tools/test_new_boot.sh >/dev/null
has "$(targets)" "ci:test_harland_suite_drivers.py" "an added boot script plans the boot-suites check"
has "$(bash "$SP" plan)" "^ci:test_harland_suite_drivers.py	cd projects/ritz && python3 -m pytest .* tools/test_harland_suite_drivers.py$" "the boot-suites check runs its pytest file"
change projects/indium/tools/test_new_boot.sh >/dev/null
eq "$(targets | grep -c test_harland_suite_drivers)" "0" "an edited boot script does not"
git mv -k projects/indium/tools/test_new_boot.sh projects/indium/tools/test_old_boot.sh; git commit -qm rename
has "$(targets)" "ci:test_harland_suite_drivers.py" "a renamed boot script plans the boot-suites check"
change projects/indium/tools/new_boot_helper.sh >/dev/null
eq "$(targets | grep -c test_harland_suite_drivers)" "0" "a script not named test_*_boot.sh does not"
git reset -q --hard "$mark"
# A workspace member under projects/ritz/tools/ (ritzgen) is a
# package like any other: its own build and test/ suites run, under its path
# id (`./rz test ritzgen` finds no such project).  A tools/ file outside one
# is tools-unit's alone, and so is a tools/ dir with no ritz.toml.
mark="$(git rev-parse HEAD)"
change projects/ritz/tools/ritzgen/ritz.toml projects/ritz/tools/crc32-gen/ritz.toml >/dev/null
change projects/ritz/tools/ritzgen/src/main.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap tools-unit pkg:ritz/tools/ritzgen" "a tools/ member's source plans its package"
has "$(bash "$SP" plan | grep '^pkg:ritz/tools/ritzgen	')" "\./rz test ritz/tools/ritzgen --compiler ritz1 " "and tests it under its path id"
change projects/ritz/tools/ritzgen/test/test_peg.ritz projects/ritz/tools/crc32-gen/src/m.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap tools-unit pkg:ritz/tools/crc32-gen pkg:ritz/tools/ritzgen" "any tools/ member, not ritzgen by name"
change projects/ritz/tools/smoke.py >/dev/null
eq "$(targets)" "smoke tools-ratchets tools-unit" "a tools/*.py plans no package"
change projects/ritz/tools/fixtures/f.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets tools-unit" "a tools/ dir with no ritz.toml plans no package"
git reset -q --hard "$mark"   # keep later ranges ($toml^..HEAD) as they were
# A top-level package rz.toml excludes (buddhafinger: built with
# ritz1 only) runs its dedicated entry, never pkg:'s
# three-compiler build, which is the sweep the exclusion keeps it out of.
printf '"projects/editor" = "make -C projects/editor test"\n' >> rz.toml
change projects/editor/ritz.toml >/dev/null
change projects/editor/src/e.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap entry:editor" "an excluded top-level package runs its dedicated entry, not pkg:"
has "$(bash "$SP" plan)" "^entry:editor	make -C projects/editor test$" "entry: runs the package's own make test"
# The builder and excluded-package rules side by side.  buddhafinger keeps its entry:
# when the same diff touches the builder image, and projects/builder stays
# builder even if rz.toml excludes it (it has no make test to run).  Reset
# after, so the range assertion below is unchanged.
mark="$(git rev-parse HEAD)"
printf '"projects/buddhafinger" = "ritz1 only, #4782"\n"projects/builder" = "not a package"\n' >> rz.toml
change projects/buddhafinger/ritz.toml >/dev/null
change projects/buddhafinger/src/main.ritz projects/builder/test.sh >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap builder entry:buddhafinger" "builder and an excluded package in one diff: builder, and buddhafinger's entry:"
has "$(bash "$SP" plan)" "^entry:buddhafinger	make -C projects/buddhafinger test$" "buddhafinger's entry: runs its make test"
change projects/builder/Dockerfile >/dev/null
eq "$(targets)" "smoke tools-ratchets builder" "an excluded projects/builder is still builder, never entry:builder"
git reset -q --hard "$mark"
# rythoz is on hold (Aaron, 2026-12-08): an excluded package whose reason
# starts "on hold" plans no entry:, pkg: or ritz1-bootstrap of its own.
mark="$(git rev-parse HEAD)"
printf '"projects/rythoz" = "on hold (Aaron, 2026-12-08): suspended"\n' >> rz.toml
change projects/rythoz/ritz.toml >/dev/null
change projects/rythoz/lib/l.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets" "an on-hold package plans no smoke of its own"
change projects/rythoz/lib/l.ritz projects/editor/src/e.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap entry:editor" "an on-hold package beside another: only the other's targets"
git reset -q --hard "$mark"
# A change to what a package shows its importers builds each package that
# imports it, directly or through another, and runs none of their tests
# (tools/api_importers.py; test_api_importers.py has the rule's cases).  A
# car added a variant to rld's LinkError, ritz-c's match missed it, and its
# smoke, which built rld alone, passed.
mark="$(git rev-parse HEAD)"
# package <dir> [<dependency dir>]: projects/<dir>/ritz.toml.
package() {
    mkdir -p "projects/$1/src"
    printf '[package]\nname = "%s"\nsources = ["src"]\n\n[dependencies]\n' "${1//-/_}" > "projects/$1/ritz.toml"
    [[ -z "${2:-}" ]] || printf '%s = { path = "../%s" }\n' "${2//-/_}" "$2" >> "projects/$1/ritz.toml"
}
# link_error <variant>...: rld's module, with a body no importer sees.
link_error() {
    { echo "pub enum LinkError"; printf '    %s\n' "$@"; printf '\npub fn link() -> i64\n    %s\n' "${BODY:-1}"; } \
        > projects/rld/src/input.ritz
}
commit() { git add -A; git commit -qm "$1"; }
package rld; package ritz-c rld; package ide ritz-c; package apart
link_error Script
echo 'import rld.input' > projects/ritz-c/src/harland.ritz
echo 'import ritz_c.harland' > projects/ide/src/main.ritz
echo 'import input' > projects/apart/src/main.ritz
commit "rld and what imports it"
link_error Script Assertion; commit "a new LinkError variant"; api="$(git rev-parse HEAD)"
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap build:ide build:ritz-c pkg:rld" "a public enum's new variant builds who imports it, directly or through another"
b="$(bash "$SP" plan | grep '^build:ritz-c	')"
has "$b" "\./rz build ritz-c --compiler ritz1;" "build: builds the importer under ritz1"
eq "$(grep -c 'rz test' <<<"$b")" 0 "and runs none of its tests"
eq "$(targets "$api^!")" "$(targets)" "X^! plans the same importers"
(cd "$T/stub" && : > rz.log && printf 'print("ritz-c\\t1")\n' > projects/ritz/tools/known_failures.py && bash -c "$(cut -f2 <<<"$b")" >out.log 2>&1); rc=$?
eq "$rc $(wc -l < "$T/stub/rz.log")" "0 0" "a build known failure excuses an importer's build"
# What already builds an importer is not planned twice.
link_error Script; echo '# x' >> projects/ritz-c/src/harland.ritz; commit "both"
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap build:ide pkg:ritz-c pkg:rld" "an importer the diff touches keeps its pkg:, which builds it"
link_error Script Assertion; echo x >> rz; commit "the entry point too"
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap build-all pkg:rld pkg:rz" "build-all already builds every importer"
BODY=2 link_error Script Assertion; commit "a body"
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap pkg:rld" "a body no importer sees plans none"
# The rule cannot be read (here, a broken rz.toml): every package, never none.
echo '[broken' >> rz.toml; commit "broken manifest"
link_error Script; commit "a variant goes"
eq "$(targets 2>/dev/null)" "smoke tools-ratchets ritz1-bootstrap build-all pkg:rld" "importers that can't be read are every package"
has "$(bash "$SP" plan 2>&1 >/dev/null)" "importers.*build-all" "and the plan says so"
# check holds a quote to them; a spec gate builds every package.
q="smoke ${api:0:12} [smoke tools-ratchets ritz1-bootstrap pkg:rld] EXIT=0"
out="$(bash "$SP" check "$api^..$api" "$q")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses build:ide build:ritz-c" "check refuses a quote without the importers' builds" \
    || bad "check refuses a quote without the importers' builds (rc=$rc)"
out="$(bash "$SP" check "$api^..$api" "gate 7740-x.log SHA=${api:0:12} TIER=spec FULL=[rld] EXIT=0")"; rc=$?
eq "$rc" 0 "a spec gate, which builds every package, covers them"
git reset -q --hard "$mark"

# A CI boot script's pin.  Train e0f78f1e went red on
# test_ci_msix_boot.py after a car changed test_msix_boot.sh, which only
# pkg:harland covered.  A path a projects/ritz/tools/test_ci_*.py names
# runs that file (ci:), read from the planned commit's tree.
mark="$(git rev-parse HEAD)"
mkdir -p projects/ritz/tools
printf 'SCRIPT = "projects/harland/tools/test_msix_boot.sh"\nS = "projects/harland/tools/shell_session.py"\n' > projects/ritz/tools/test_ci_msix_boot.py
printf 'S = REPO / "projects/harland/tools/shell_session.py"\n' > projects/ritz/tools/test_ci_shell_boot.py
mkdir -p projects/harland/tools; echo x > projects/harland/tools/test_msix_boot.sh
git add -A; git commit -qm pins
change projects/harland/tools/test_msix_boot.sh >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit ci:test_ci_msix_boot.py pkg:harland" "a CI boot script runs the test_ci_*.py that names it"
has "$(bash "$SP" plan)" "^ci:test_ci_msix_boot.py	cd projects/ritz && python3 -m pytest -q -n 8 --dist loadgroup tools/test_ci_msix_boot.py$" \
    "ci: runs that one file under xdist, as tools-unit does"
change projects/harland/tools/shell_session.py >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit ci:test_ci_msix_boot.py ci:test_ci_shell_boot.py pkg:harland" "a file two pins name runs both"
change projects/harland/tools/other.sh >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland" "a path no pin names runs none"
change projects/ritz/tools/test_ci_msix_boot.py >/dev/null
eq "$(targets)" "smoke tools-ratchets tools-unit" "a pin itself is tools-unit's (which runs it)"
git reset -q --hard "$mark"

# Train 0000283f79b4 went red in [ritz0 unit tests] after a car changed
# harland's virtio/blk.ritz: ritz0/tests/test_harland_*.py compile
# and read harland sources (kernel/src, boot, the *_abi trees, tools,
# build.py, ritz.toml) by paths relative to the tree, which no ci: pin
# names.  So any non-doc harland path runs unit; a harland doc does not.
mark="$(git rev-parse HEAD)"
blk="$(change projects/harland/kernel/src/drivers/virtio/blk.ritz)"
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland" "a harland kernel source runs ritz0's unit suite (it compiles them)"
eq "$(bash "$SP" check "$blk" "smoke ${blk:0:12} [smoke tools-ratchets ritz1-bootstrap pkg:harland] EXIT=0" >/dev/null 2>&1; echo $?)" 1 \
    "check refuses a harland quote without unit (#4882's)"
change projects/harland/virtio_abi/src/v.ritz >/dev/null
has "$(targets)" " unit " "a harland ABI tree runs unit"
change projects/harland/docs/SMP.md >/dev/null
eq "$(targets)" "smoke tools-ratchets" "a harland doc-only change does not"
change projects/nexus/src/m.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap pkg:nexus" "nor does another package"
git reset -q --hard "$mark"

# razm's tests hold a copy of harland's .s files and its kernel linker script
# (projects/razm/tests/corpus, test_corpus_matches_the_tree), so a change to
# one runs pkg:razm: a car changed ap_trampoline.s, planned pkg:harland alone,
# and the train gate was the first to see the stale copy (0a4f2383b5fa).
# rld's test_script.py links the same .s files through linker.ld against
# its stand-ins for the kernel's Ritz symbols (tests/corpus/kernel_stubs.s),
# so they run pkg:rld too: a car called a new kernel symbol from
# syscall_entry.s, planned pkg:razm alone, and train 08cc4c5b63c3 went red.
mark="$(git rev-parse HEAD)"
mkdir -p projects/razm projects/rld
echo x > projects/razm/.keep; echo x > projects/rld/.keep; git add -A; git commit -qm razm
for f in kernel/ap_trampoline.s kernel/syscall_entry.s boot/uefi_entry.s kernel/linker.ld; do
    change "projects/harland/$f" >/dev/null
    eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland pkg:razm pkg:rld" \
        "harland's $f runs razm's tests (a copy) and rld's (links it)"
done
git reset -q --hard "$mark"

# lx and wx import libvm and size things from its constants, so a libvm
# change runs both: a car raised GUEST_BYTES_MAX, planned pkg:harland/libvm
# and pkg:lx, and train 03796e6759d1 was the first to run wx's PE tests,
# whose image cap was a quarter of it.
mark="$(git rev-parse HEAD)"
mkdir -p projects/lx; echo x > projects/lx/.keep; git add -A; git commit -qm lx
libvm="$(change projects/harland/libvm/src/memory.ritz)"
has "$(targets "$libvm^!")" " pkg:lx( |$)" "a libvm change runs lx's tests"
has "$(targets "$libvm^!")" " pkg:wx( |$)" "and wx's (ntk sizes its PE cap from libvm)"
kernel="$(change projects/harland/kernel/src/vm/svm.ritz)"
eq "$(targets "$kernel^!" | grep -oE "pkg:(lx|wx)")" "" "a kernel-only change runs neither"
git reset -q --hard "$mark"

# Three suite-cap reds on 2026-11-28 (one at +23 tests) passed room smoke and were first caught by
# `train.sh precheck`: neither unit nor tools-ratchets checks the ritz0
# suite's test-count cap.  Whatever plans unit (the ritz0 suite) also plans
# suite-count, which tools-unit + unit's subsumption of the ratchets keeps.
mark="$(git rev-parse HEAD)"
change projects/ritz/ritz0/tests/test_new_rows.py >/dev/null
eq "$(targets)" "smoke tools-ratchets suite-count ritz1-bootstrap unit matrix build-all-ritz1" "a ritz0-test-only diff plans suite-count"
has "$(bash "$SP" plan)" "^suite-count	make -C projects/ritz suite-count$" "suite-count runs the Makefile's collect-only cap check"
c4978="$(change projects/ritz/ritz0/tests/test_more_rows.py projects/ritz/ritz1/src/r.ritz projects/ritz/tools/r.py)"
has "$(targets)" "^smoke suite-count " "tools-unit and unit drop tools-ratchets, never suite-count"
out="$(bash "$SP" check "$c4978" "smoke ${c4978:0:12} [smoke ritz1-bootstrap tools-unit unit ritz1-unit matrix build-all-ritz1] EXIT=0")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses suite-count\b" "check refuses #4978's quote, which ran no suite-count" \
    || bad "check refuses #4978's quote, which ran no suite-count (rc=$rc)"
change projects/ritz/ritzlib/w.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritzlib ritzlib-ritz1 matrix build-all-ritz1" "a diff that plans no unit plans no suite-count"
git reset -q --hard "$mark"

# Two cars passed smoke and turned a train gate red on a target
# their plan never listed.
# 1. One added projects/harland/hda_abi, a new workspace member.  pkg:rz
#    runs `./rz test rz`, whose deps-env corpus pins every workspace project
#    (its ritz.toml), so a ritz.toml added or removed anywhere under
#    projects/ plans pkg:rz.  Modifying an existing one does not: the member
#    set, not its contents, is what the corpus follows.
# 2. One added a ritzlib test that ritz0 accepted and ritz1 refused:
#    ritzlib's tests also run under ritz1_bootstrap and ritz1
#    (ritzlib-tests-ritz1), so any ritzlib path plans ritzlib-ritz1 too.
mark="$(git rev-parse HEAD)"
hda="$(change projects/harland/hda_abi/ritz.toml)"
eq "$(targets "$hda^!")" "smoke tools-ratchets suite-count ritz1-bootstrap unit pkg:harland pkg:harland/hda_abi pkg:rz" \
    "a new package's ritz.toml plans pkg:rz, and the package's own targets (#5264)"
change projects/nexus/ritz.toml >/dev/null
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap pkg:nexus pkg:rz" "a top-level package's new ritz.toml plans pkg:rz"
change projects/nexus/ritz.toml >/dev/null
eq "$(targets)" "smoke tools-ratchets deps-env ritz1-bootstrap pkg:nexus" "modifying an existing ritz.toml plans the corpus check, not pkg:rz (the member set is unchanged)"
git rm -q projects/nexus/ritz.toml; git commit -qm "drop nexus"
eq "$(targets)" "smoke tools-ratchets ritz1-bootstrap pkg:nexus pkg:rz" "removing a ritz.toml plans pkg:rz"
change projects/ritz/ritzlib/tests/test_temp.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritzlib ritzlib-ritz1 matrix build-all-ritz1" \
    "a ritzlib test plans ritzlib-ritz1 as well as ritzlib (#5242)"
change projects/ritz/ritzlib/fs/temp.ritz >/dev/null
eq "$(targets)" "smoke tools-ratchets ritzlib ritzlib-ritz1 matrix build-all-ritz1" "and so does a ritzlib source"
git reset -q --hard "$mark"

# Ritz0 changes have smoked green and turned trains red: they skipped
# projects/rz/test/test_build_closure.ritz, whose RITZ0_HASH pins
# hash_ritz0_sources(ritz0).  rz's tests read
# ritz0 (the closure hash, the import resolver, provenance), so a ritz0
# source plans rz's package; ritz0 is the language, so that is parity:rz.
# The hash leaves ritz0/tests/ out, and so does the rule.
mark="$(git rev-parse HEAD)"
c5712="$(change projects/ritz/ritz0/import_resolver.py)"
has "$(targets)" " parity:rz$" "a one-line ritz0 diff plans rz's tests, which pin RITZ0_HASH"
has "$(bash "$SP" plan | grep '^parity:rz	')" "\./rz test rz [|][|] rc=1" "and parity:rz runs ./rz test rz"
out="$(bash "$SP" check "$c5712" "smoke ${c5712:0:12} [smoke tools-ratchets suite-count ritz1-bootstrap unit matrix build-all-ritz1] EXIT=0")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses parity:rz\b" "check refuses #6355's quote, which ran no rz tests" \
    || bad "check refuses #6355's quote, which ran no rz tests (rc=$rc)"
change projects/ritz/ritz0/tests/test_rows.py >/dev/null
has "$(targets)" "build-all-ritz1$" "a ritz0-test-only diff leaves the pin alone: no rz package"
git reset -q --hard "$mark"
# The hash also takes in what ritz0's entry points import from outside ritz0/
# (compiler_identity.ritz0_sources): a cas.py car smoked green without rz's
# tests and turned a train red.  Judged on the planned tree's own imports,
# transitively, and on the base's too: deleting an imported file moves the
# hash as well.  An unimported neighbour (build_cli.py) is no part of it.
mkdir -p projects/ritz/ritz0
printf 'import cas\n' > projects/ritz/ritz0/ritz0.py
printf 'from producers import x\n' > projects/ritz/cas.py
echo 'x = 1' | tee projects/ritz/{producers,build_cli}.py >/dev/null
git add -A; git commit -qm "ritz0 imports cas.py, which imports producers.py"
ccas="$(change projects/ritz/cas.py)"
has "$(targets)" " parity:rz$" "a file ritz0 imports from outside ritz0/ plans rz's tests, which pin its hash"
out="$(bash "$SP" check "$ccas" "smoke ${ccas:0:12} [smoke suite-count ritz1-bootstrap tools-unit unit] EXIT=0")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses parity:rz\b" "check refuses a cas.py quote that ran no rz tests" \
    || bad "check refuses a cas.py quote that ran no rz tests (rc=$rc)"
change projects/ritz/producers.py >/dev/null
has "$(targets)" " parity:rz$" "and so does one it imports through another"
change projects/ritz/build_cli.py >/dev/null
eq "$(targets)" "smoke suite-count ritz1-bootstrap tools-unit unit" "a build file ritz0 does not import plans no rz package"
has "$(targets "$ccas^!")" " parity:rz$" "a commit below HEAD is judged by its own tree"
git rm -q projects/ritz/producers.py; git commit -qm "drop producers.py"
has "$(targets)" " parity:rz$" "deleting an imported file plans rz's tests too"
git reset -q --hard "$mark"
# A manifest's contents move the deps-env corpus too (dependency order,
# namespaces, RITZ_PATH), as do the Python references it is rendered from:
# each plans deps-env, `deps_env_corpus.py --check` (~2 s).  pkg:rz runs
# that check itself (test.sh), so it subsumes deps-env.
change projects/harland/ritz.toml >/dev/null
has "$(bash "$SP" plan)" "^deps-env	python3 projects/rz/tools/deps_env_corpus.py --check$" "deps-env runs the corpus check"
for p in projects/harland/ritz.toml projects/harland/boot/ritz.toml rz.toml rz0 projects/ritz/resolve.py; do
    change "$p" >/dev/null
    has "$(targets)" " deps-env( |$)" "$p plans deps-env"
done
change projects/nexus/src/n.ritz >/dev/null
has "$(targets)" "^smoke tools-ratchets ritz1-bootstrap pkg:nexus$" "a package source plans no deps-env"
new="$(change projects/zed/ritz.toml rz.toml)"
has "$(targets "$new^!")" " pkg:rz( |$)" "a new member plans pkg:rz"
eq "$(targets "$new^!" | grep -o deps-env)" "" "which runs the corpus check itself: no deps-env"
git reset -q --hard "$mark"

# 2. A mixed diff: each target once, in the fixed order, packages last.
s="$(change projects/ritz/ritz0/y.py projects/ritz/tools/u.py projects/ritz/ritz0/z.py \
    projects/spire/lib/a.ritz projects/angelo/src/b.ritz docs/c.md)"
eq "$(targets)" "smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire" "a mixed diff: each target once, in order"
eq "$(targets "$s^!")" "smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire" "<sha>^! plans one commit"
eq "$(targets "$toml^..HEAD")" "smoke doc-examples suite-count ritz1-bootstrap tools-unit unit ritz1-unit matrix build-all build-all-ritz1 entry:editor parity:angelo parity:harland parity:harland/netstack parity:rz parity:spire" \
    "a range plans every commit in it"
has "$(bash "$SP" plan)" "^unit	make -C projects/ritz unit$" "plan prints each target's command, tab-separated"
# The matrix runs all three compilers: matrix-quick (ritz1_bootstrap alone)
# missed a ritz0-only row that went red on the train.
has "$(bash "$SP" plan)" "^matrix	make -C projects/ritz matrix-full$" "matrix runs ritz0, ritz1_bootstrap and ritz1 (matrix-full)"

# ritz1-bootstrap runs before every target that runs ritz1 or
# ritz1 (unit's ritz1 rows, tools-unit's ritz1 tests,
# ritz1-unit, the matrix, the package sweeps).  Planned after them, a fresh
# worktree failed ~6k unit rows on missing binaries and a reused one ran them
# on stale ones.  The ritz0-only targets stay ahead of it (cheap and broad
# first): smoke builds the ritz1 it uses itself, harness-selftest stubs its
# binaries in a scratch root, tools-ratchets runs --no-ritz1-build.
all="$(change projects/ritz/ritz0/w.py projects/ritz/ritzlib/w.ritz projects/ritz/test/w.ritz \
    projects/ritz/examples/w.ritz projects/ritz/scripts/w.sh projects/ritz/README.md \
    projects/builder/w.sh rz.toml)"
eq "$(targets "$all^!")" "smoke doc-examples tools-ratchets suite-count harness-selftest ritzlib ritz-tests examples ritz1-bootstrap ritzlib-ritz1 unit matrix build-all build-all-ritz1 builder parity:rz" \
    "every ritz0-only target first, then ritz1-bootstrap, then everything that runs ritz1"
eq "$(bash "$SP" plan "$all^!" | cut -f1 | grep -xE 'ritz1-bootstrap|unit' | paste -sd' ')" "ritz1-bootstrap unit" \
    "a diff that plans unit and ritz1-bootstrap lists ritz1-bootstrap first"
git reset -q --hard "$s"
change projects/ritz/ritz0/v.py projects/ritz/tools/v.py >/dev/null
eq "$(targets)" "smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:rz" "tools-unit (its tests run ritz1) follows ritz1-bootstrap too"
git reset -q --hard "$s"
# unit fails its ritz1 rows when there is no ritz1 and never builds one, so
# whatever plans or adds it gets ritz1-bootstrap first.
mk="$(change projects/ritz/Makefile)"
eq "$(targets)" "smoke suite-count ritz1-bootstrap tools-unit unit" "a Makefile-only diff builds ritz1 before unit"
out="$(bash "$SP" check "$mk" "smoke ${mk:0:12} [smoke suite-count tools-unit unit] EXIT=0")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses ritz1-bootstrap\b" "check refuses a unit quote with no ritz1-bootstrap" \
    || bad "check refuses a unit quote with no ritz1-bootstrap (rc=$rc)"
change docs/u.md >/dev/null
eq "$(targets +unit)" "smoke tools-ratchets ritz1-bootstrap unit" "+unit on a plan without ritz1-bootstrap adds it, first"
eq "$(targets +unit +ritz1-bootstrap)" "smoke tools-ratchets ritz1-bootstrap unit" "once, though the room names it too"
eq "$(targets +ritzlib)" "smoke tools-ratchets ritzlib" "an extra that needs no built ritz1 adds none"
git reset -q --hard "$s"
has "$(bash "$SP" plan)" "^parity:spire	rc=0; for c in ritz0 ritz1_bootstrap ritz1; .*\./rz test spire [|][|] rc=1; .*\./rz test spire --compiler ritz1_bootstrap [|][|] rc=1; fi; exit .rc$" "a language diff's package builds under each compiler, then tests under ritz1 and ritz1_bootstrap"

# The plan is the floor.  A room adds targets by judgment
# (`+<target>`) and its quote names them, after the plan's, each once.
eq "$(targets +ritzlib-ritz1 +pkg:nexus +smoke)" "smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire ritzlib-ritz1 pkg:nexus" \
    "plan +<target> adds extras after the floor, each once"
eq "$(targets "$s^!" +build-all)" "smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire build-all" "extras combine with a range"
has "$(bash "$SP" plan +ritzlib-ritz1)" "^ritzlib-ritz1	make -C projects/ritz ritzlib-tests-ritz1$" "ritzlib-ritz1 runs ritzlib's tests under ritz1_bootstrap and ritz1"
out="$(bash "$SP" plan +no-such 2>&1)"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "unknown target no-such" "an unknown extra is refused" || bad "an unknown extra is refused (rc=$rc)"

# 3. run: every target in full (no fail-fast), then the quote.
cat > "$T/runner" <<'EOF'
#!/usr/bin/env bash
echo "$1" >> "$RZ_TEST_RAN"
[[ " ${RZ_TEST_FAIL:-} " != *" $1 "* ]]
EOF
chmod +x "$T/runner"
export RZ_SMOKE_RUNNER="$T/runner" RZ_TEST_RAN="$T/ran"
# Never the host's own slots: this file runs inside a smoke run that holds one.
export RZ_SMOKE_SLOT_DIR="$T/slots"; mkdir "$T/slots"
h12="$(git rev-parse --short=12 HEAD)"
: > "$T/ran"; out="$(bash "$SP" run 2>/dev/null)"; rc=$?
eq "$rc" 0 "run exits 0 when every target passes"
eq "$(tail -1 <<<"$out")" "smoke $h12 [smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire] EXIT=0" \
    "run's last line is the REAP quote"
: > "$T/ran"; out="$(RZ_TEST_FAIL="tools-unit" bash "$SP" run 2>"$T/err")"; rc=$?
eq "$rc" 1 "run exits non-zero when a target fails"
eq "$(paste -sd' ' "$T/ran")" "smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire" \
    "a failing target does not stop the rest (every subsystem runs in full)"
eq "$(tail -1 <<<"$out")" "smoke $h12 [smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire] EXIT=1" \
    "the quote carries the failure"
has "$(cat "$T/err")" "^FAILED: tools-unit$" "run names the failed targets"
: > "$T/ran"; out="$(bash "$SP" run +ritzlib-ritz1 2>/dev/null)"; rc=$?
eq "$(tail -1 <<<"$out")" "smoke $h12 [smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire ritzlib-ritz1] EXIT=0" \
    "run +<target> runs the extra and quotes it"
eq "$(tail -1 "$T/ran")" "ritzlib-ritz1" "the extra ran, last"
out="$(bash "$SP" check "$(git rev-parse HEAD)" "$(tail -1 <<<"$out")")"; rc=$?
eq "$rc" 0 "check accepts a quote with extras"
echo dirty >> docs/c.md
out="$(bash "$SP" run 2>&1)"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "uncommitted changes" "run refuses a dirty tree" || bad "run refuses a dirty tree (rc=$rc)"
git checkout -q -- docs/c.md
cat > "$T/mover" <<'EOF'
#!/usr/bin/env bash
[[ "$1" != smoke ]] || git commit -q --allow-empty -m moved
EOF
chmod +x "$T/mover"
out="$(RZ_SMOKE_RUNNER="$T/mover" bash "$SP" run 2>/dev/null)"; rc=$?
eq "$rc" 99 "run exits 99 when HEAD moves under it"
has "$out" "EXIT=99$" "the quote says so"
git reset -q --hard HEAD~1
# A run stopped mid-way leaves its builds running in the tree: a second run
# beside them is refused, and runs nothing, until the last of them exits.
cat > "$T/orphaner" <<'EOF'
#!/usr/bin/env bash
echo "$1" >> "$RZ_TEST_RAN"
[[ "$1" != smoke ]] || { sleep 30 & echo $! > "$RZ_TEST_ORPHAN"; }
EOF
chmod +x "$T/orphaner"
export RZ_TEST_ORPHAN="$T/orphan"
: > "$T/ran"; RZ_SMOKE_RUNNER="$T/orphaner" bash "$SP" run >/dev/null 2>&1
orphan="$(cat "$T/orphan")"
kill -0 "$orphan" 2>/dev/null && ok "the first run's orphan outlives it" || bad "the first run's orphan outlives it"
: > "$T/ran"; out="$(bash "$SP" run 2>&1)"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "still hold this tree" "run refuses while an earlier run's processes hold the tree" \
    || bad "run refuses while an earlier run's processes hold the tree (rc=$rc)"
eq "$(wc -l < "$T/ran" | tr -d ' ')" 0 "and runs no target"
kill "$orphan"; wait "$orphan" 2>/dev/null
while kill -0 "$orphan" 2>/dev/null; do sleep 0.1; done
: > "$T/ran"; out="$(bash "$SP" run 2>/dev/null)"; rc=$?
eq "$rc" 0 "run proceeds once they have exited"
unset RZ_SMOKE_RUNNER RZ_TEST_ORPHAN

# 3b. The host-wide smoke slot, shared by every tree on the host.
R2="$T/repo2"; git clone -q "$R" "$R2"
export RZ_SMOKE_POLL=0.1
# until_true <command>: polls it for up to 20 s; its status is the verdict.
until_true() { local _; for _ in $(seq 200); do eval "$1" && return 0; sleep 0.1; done; return 1; }
# The holder's `smoke` target runs until $T/go exists.
cat > "$T/holder" <<'EOF'
#!/usr/bin/env bash
echo "$RZ_TEST_NAME $1" >> "$RZ_TEST_RAN"
[[ "$1" != smoke ]] || until [[ -e "$RZ_TEST_GO" ]]; do sleep 0.1; done
EOF
chmod +x "$T/holder"
export RZ_SMOKE_RUNNER="$T/holder" RZ_TEST_GO="$T/go"

: > "$T/ran"; rm -f "$T/go"
RZ_TEST_NAME=a RZ_SMOKE_SLOTS=1 bash "$SP" run >"$T/a.out" 2>"$T/a.err" & a=$!
until_true 'grep -q "^a smoke$" "$T/ran"' || bad "the first run starts"
(cd "$R2" && RZ_TEST_NAME=b RZ_SMOKE_SLOTS=1 exec bash "$SP" run) >"$T/b.out" 2>"$T/b.err" & b=$!
until_true 'grep -q "WAIT" "$T/b.err"'
has "$(cat "$T/b.err")" "^WAIT smoke slot \(1 of 1 busy\)$" "with one slot, a second tree's run says it waits"
sleep 1
eq "$(grep -c '^b ' "$T/ran")" 0 "and runs no target while it waits"
eq "$(grep -c WAIT "$T/b.err")" 1 "and says so once a minute, not once a poll"
touch "$T/go"; wait "$a"; eq "$?" 0 "the first run passes"
wait "$b"; eq "$?" 0 "the second runs once the slot is free, and passes"
eq "$(cut -d' ' -f1 "$T/ran" | uniq | paste -sd' ')" "a b" "their targets do not interleave"
has "$(tail -1 "$T/b.out")" "^smoke $h12 \[.*\] EXIT=0$" "the waiter's last line is still its quote"

# A killed run frees its slot, even while a target it started lives on.
: > "$T/ran"; rm -f "$T/go"
RZ_TEST_NAME=a RZ_SMOKE_SLOTS=1 bash "$SP" run >/dev/null 2>&1 & a=$!
until_true 'grep -q "^a smoke$" "$T/ran"' || bad "the run to kill starts"
kill -9 "$a"; wait "$a" 2>/dev/null
(cd "$R2" && RZ_TEST_NAME=b RZ_SMOKE_SLOTS=1 exec bash "$SP" run) >/dev/null 2>"$T/b.err" & b=$!
until_true 'grep -q "^b smoke$" "$T/ran"' && ok "a killed run frees its slot" || bad "a killed run frees its slot"
touch "$T/go"; wait "$b"
until_true 'flock -n "$R/.git/smoke-plan.lock" true' || bad "the killed run's target exits"

# A killed waiter leaves nothing holding its tree.
exec 7>>"$RZ_SMOKE_SLOT_DIR/slot-0"; flock -n 7 || bad "slot 0 is free again"
RZ_SMOKE_SLOTS=1 RZ_SMOKE_POLL=30 bash "$SP" run >/dev/null 2>"$T/a.err" 7>&- & a=$!
until_true 'grep -q WAIT "$T/a.err"'
kill -9 "$a"; wait "$a" 2>/dev/null
flock -n "$R/.git/smoke-plan.lock" true && ok "a killed waiter frees its tree" || bad "a killed waiter frees its tree"

# What a waiter quotes is what it runs: edits made while it waited are refused.
: > "$T/ran"
RZ_TEST_NAME=a RZ_SMOKE_SLOTS=1 bash "$SP" run >"$T/a.out" 2>"$T/a.err" 7>&- & a=$!
until_true 'grep -q WAIT "$T/a.err"'
echo dirty >> docs/c.md; exec 7>&-; wait "$a"; rc=$?
[[ $rc -ne 0 && ! -s "$T/ran" ]] && has "$(cat "$T/a.err")" "uncommitted changes" "a tree dirtied during the wait is refused" \
    || bad "a tree dirtied during the wait is refused (rc=$rc)"
git checkout -q -- docs/c.md

# Unset, the count is a tenth of the cores, rounded, and at least one.
mkdir -p "$T/bin"; printf '#!/bin/sh\necho "$RZ_TEST_NPROC"\n' > "$T/bin/nproc"; chmod +x "$T/bin/nproc"
for c in 48:5 12:1 4:1; do
    n="${c#*:}"; held=()
    for ((i = 0; i < n; i++)); do exec {fd}>>"$RZ_SMOKE_SLOT_DIR/slot-$i"; flock -n "$fd"; held+=("$fd"); done
    (exec 7>&-; for fd in "${held[@]}"; do exec {fd}>&-; done
     RZ_TEST_NPROC="${c%:*}" PATH="$T/bin:$PATH" exec env -u RZ_SMOKE_SLOTS bash "$SP" run) >/dev/null 2>"$T/a.err" & a=$!
    until_true 'grep -q "WAIT\|EXIT" "$T/a.err"'
    has "$(cat "$T/a.err")" "^WAIT smoke slot \($n of $n busy\)$" "RZ_SMOKE_SLOTS unset on ${c%:*} cores: $n slot(s)"
    # The last slot alone is enough to start.
    fd="${held[-1]}"; exec {fd}>&-; wait "$a"; eq "$?" 0 "and any one of them free starts the run"
    for fd in "${held[@]:0:n-1}"; do exec {fd}>&-; done
done
for v in 0 two; do
    out="$(RZ_SMOKE_SLOTS=$v bash "$SP" run 2>&1)"; rc=$?
    [[ $rc -eq 2 ]] && has "$out" "RZ_SMOKE_SLOTS must be a whole number" "RZ_SMOKE_SLOTS=$v is refused" || bad "RZ_SMOKE_SLOTS=$v is refused (rc=$rc)"
done
unset RZ_SMOKE_RUNNER RZ_SMOKE_POLL RZ_TEST_GO

# 3c. run --resume: a run cut off mid-way is finished, not repeated.
cat > "$T/cutoff" <<'EOS'
#!/usr/bin/env bash
echo "$1" >> "$RZ_TEST_RAN"
[[ "$1" != "${RZ_TEST_HOLD:-}" ]] || until [[ -e "$RZ_TEST_GO" ]]; do sleep 0.1; done
[[ "$1" != "${RZ_TEST_MOVE:-}" ]] || git commit -q --allow-empty -m moved
[[ " ${RZ_TEST_FAIL:-} " != *" $1 "* ]] || exit 1
EOS
chmod +x "$T/cutoff"
export RZ_SMOKE_RUNNER="$T/cutoff" RZ_TEST_GO="$T/go"
plan="smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire"
ran() { paste -sd' ' "$T/ran"; }
# cut_off <target> [<run arg>...]: a run killed while <target> runs.
cut_off() {
    local hold="$1" pid; shift
    : > "$T/ran"; rm -f "$T/go"
    RZ_TEST_HOLD="$hold" bash "$SP" run "$@" >/dev/null 2>&1 & pid=$!
    until_true 'grep -qx "$hold" "$T/ran"' || bad "the run to cut off reaches $hold"
    kill -9 "$pid"; wait "$pid" 2>/dev/null
    touch "$T/go"
    until_true 'flock -n "$R/.git/smoke-plan.lock" true' || bad "the cut-off run's target exits"
}
# resume [<run arg>...]: sets out, rc and $T/ran.
resume() { : > "$T/ran"; out="$(bash "$SP" run --resume "$@" 2>"$T/err")"; rc=$?; }

cut_off unit; resume
eq "$rc" 0 "a cut-off run resumes, and passes"
eq "$(ran)" "unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire" "it runs the target cut off and the rest, not those that passed"
eq "$(tail -1 <<<"$out")" "smoke $h12 [$plan] EXIT=0" "its quote names every target, once"
bash "$SP" check "$(git rev-parse HEAD)" "$(tail -1 <<<"$out")" >/dev/null; eq "$?" 0 "and passes check"
has "$(cat "$T/err")" "^=== \[tools-unit\] EXIT=0 \(earlier run\)$" "the log says which results are an earlier run's"
cut_off unit; cut_off matrix --resume; resume
eq "$(ran)" "matrix build-all-ritz1 parity:angelo parity:rz parity:spire" "a resumed run that is cut off resumes too"

: > "$T/ran"; bash "$SP" run >/dev/null 2>&1
eq "$(ran)" "$plan" "run without --resume runs every target"
RZ_TEST_FAIL="matrix" bash "$SP" run >/dev/null 2>&1
RZ_TEST_FAIL="matrix" resume
eq "$(ran) $rc" "matrix 1" "a target that failed runs again, and still fails the run"
eq "$(tail -1 <<<"$out")" "smoke $h12 [$plan] EXIT=1" "and its quote"
resume; eq "$(ran) $rc" "matrix 0" "until it passes"

# Whatever ran on a failed bootstrap's binaries ran on stale ones.
RZ_TEST_FAIL="ritz1-bootstrap" bash "$SP" run >/dev/null 2>&1; resume
eq "$(ran)" "${plan#smoke suite-count }" "a bootstrap that runs again takes every later target with it"
RZ_TEST_FAIL="ritz1-bootstrap" bash "$SP" run >/dev/null 2>&1; cut_off tools-unit --resume; resume
eq "$(ran)" "${plan#smoke suite-count ritz1-bootstrap }" "even when that resumed run is cut off in turn"

cut_off unit; resume +ritzlib-ritz1
eq "$(ran)" "$plan ritzlib-ritz1" "another plan ignores the record"
cut_off unit +ritzlib-ritz1; resume +ritzlib-ritz1
eq "$(ran)" "unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire ritzlib-ritz1" "the same extras resume"

cut_off unit; git commit -q --amend -m "same tree, new commit"; resume
eq "$(ran)" "$plan" "a new commit ignores the record"
has "$(tail -1 <<<"$out")" "^smoke $(git rev-parse --short=12 HEAD) .* EXIT=0$" "and is the one quoted"
git reset -q --hard "$h12"

# What finishes after HEAD moved did not run on the recorded commit.
RZ_TEST_MOVE="unit" bash "$SP" run >/dev/null 2>&1; git reset -q --hard "$h12"; resume
eq "$(ran)" "unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire" "targets that ended on another HEAD run again"

cat > "$T/codes" <<'EOS'
#!/usr/bin/env bash
case "$1" in smoke) exit 2 ;; unit) exit 7 ;; matrix) exit 3 ;; esac
EOS
chmod +x "$T/codes"
RZ_SMOKE_RUNNER="$T/codes" bash "$SP" run >/dev/null 2>&1; eq "$?" 7 "the exit code is the highest of the targets'"
unset RZ_SMOKE_RUNNER RZ_TEST_GO

# 4. check: rz's REAP check of the quote.
full="$(git rev-parse HEAD)"
q="smoke $h12 [smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire] EXIT=0"
out="$(bash "$SP" check "$full" "$q")"; rc=$?
eq "$rc" 0 "check accepts the quote run printed"; has "$out" "^OK smoke $h12" "and says OK"
out="$(bash "$SP" check "$full" "smoke $h12 [smoke suite-count ritz1-bootstrap unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire build-all] EXIT=0")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses tools-unit" "check refuses a quote missing a planned target" \
    || bad "check refuses a quote missing a planned target"
out="$(bash "$SP" check "$full" "smoke $h12 [smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire build-all] EXIT=0")"
has "$out" "^OK" "check allows extra targets"
out="$(bash "$SP" check "$full" "smoke $h12 [smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire] EXIT=1")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "EXIT=1" "check refuses a failed run" || bad "check refuses a failed run"
other="$(git rev-parse --short=12 HEAD~1)"
out="$(bash "$SP" check "$full" "smoke $other [smoke suite-count ritz1-bootstrap tools-unit unit matrix build-all-ritz1 parity:angelo parity:rz parity:spire] EXIT=0")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "not $h12" "check refuses a quote for another SHA" || bad "check refuses a quote for another SHA"
out="$(bash "$SP" check "$full" "gate skipped (train-gated)")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "not a smoke quote" "check refuses a bare no-check marker" || bad "check refuses a bare no-check marker"
# rz's interim hand-written form (2026-11-23), for rooms briefed before this.
base12="$(git rev-parse --short=12 HEAD~1)"
out="$(bash "$SP" check "$full" "verified smoke+suite-count+tools-unit+unit+ritz1-bootstrap+matrix+build-all-ritz1+parity:angelo+parity:rz+parity:spire on $base12 (unit: 24000 passed, 0 failed)")"; rc=$?
eq "$rc" 0 "check accepts rz's interim verified line"
out="$(bash "$SP" check "$full" "verified smoke+suite-count+unit+ritz1-bootstrap+matrix on $base12 (unit: 24000 passed, 0 failed)")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses tools-unit build-all-ritz1 parity:angelo parity:rz parity:spire" "the verified line must cover the plan" \
    || bad "the verified line must cover the plan (rc=$rc)"
out="$(bash "$SP" check "$full" "verified smoke+suite-count+tools-unit+unit+ritz1-bootstrap+matrix+build-all-ritz1+parity:angelo+parity:spire on $base12 (unit: 23988 passed, 12 failed)")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "reports failures" "a verified line with failures is refused" \
    || bad "a verified line with failures is refused (rc=$rc)"
out="$(bash "$SP" check "$full" "gate 4580-$h12-1.log SHA=$h12 EXIT=0")"; rc=$?
eq "$rc" 0 "check still accepts a full gate quote"
out="$(bash "$SP" check "$full" "gate 4580-$h12-1.log SHA=$h12 EXIT=2 budget-only: 900 / factor 1.2 = 750 vs cap")"; rc=$?
eq "$rc" 0 "check accepts the terminal budget-only gate verdict"
out="$(bash "$SP" check "$full" "gate 4580-$other-1.log SHA=$other EXIT=0")"; rc=$?
[[ $rc -ne 0 ]] && ok "check refuses a gate quote for another SHA" || bad "check refuses a gate quote for another SHA"
out="$(bash "$SP" check "$full" "gate 4580-$h12-1.log SHA=$h12 EXIT=2")"; rc=$?
[[ $rc -ne 0 ]] && ok "check refuses a red gate" || bad "check refuses a red gate"

# 5. check: a spec-tier gate quote.  The spec tier runs the
# specs' happy-day steps, each package's [test] spec files, and in full only
# the packages its diff touched (FULL=, from ci_local's SPEC FULL line), so it
# covers a diff only when every planned target is one of those.
spec_q() { echo "gate 6109-${1:0:12}-1.log SHA=${1:0:12} TIER=spec $2 EXIT=${3:-0}"; }
pkgsha="$(change projects/nexus/src/n.ritz)"
eq "$(targets "$pkgsha^!")" "smoke tools-ratchets ritz1-bootstrap pkg:nexus" "(setup) a package diff"
out="$(bash "$SP" check "$pkgsha" "$(spec_q "$pkgsha" "FULL=[nexus]")")"; rc=$?
eq "$rc" 0 "check accepts a spec gate that ran the touched package in full"; has "$out" "^OK spec gate" "and says it was the spec tier"
out="$(bash "$SP" check "$pkgsha" "$(spec_q "$pkgsha" "FULL=[rz nexus]")")"; rc=$?
eq "$rc" 0 "FULL may name more packages"
out="$(bash "$SP" check "$pkgsha" "$(spec_q "$pkgsha" "FULL=[*]")")"; rc=$?
eq "$rc" 0 "FULL=[*], a spec gate with no base, ran every package in full"
out="$(bash "$SP" check "$pkgsha" "$(spec_q "$pkgsha" "FULL=[]")")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "spec gate .* does not cover pkg:nexus" "check refuses a spec gate that ran the package's spec list only" \
    || bad "check refuses a spec gate that ran the package's spec list only (rc=$rc)"
out="$(bash "$SP" check "$pkgsha" "$(spec_q "$pkgsha" "FULL=[nexus/sub nex]")")"; rc=$?
[[ $rc -ne 0 ]] && ok "FULL names whole package paths, not prefixes" || bad "FULL names whole package paths, not prefixes"
out="$(bash "$SP" check "$pkgsha" "gate 6109-x.log SHA=${pkgsha:0:12} TIER=spec EXIT=0")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "not a smoke quote" "a spec gate quote must say what ran in full" \
    || bad "a spec gate quote must say what ran in full (rc=$rc)"
out="$(bash "$SP" check "$pkgsha" "$(spec_q "$pkgsha" "FULL=[nexus]" 1)")"; rc=$?
[[ $rc -ne 0 ]] && ok "check refuses a red spec gate" || bad "check refuses a red spec gate"
out="$(bash "$SP" check "$pkgsha" "$(spec_q "$other" "FULL=[nexus]")")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "not ${pkgsha:0:12}" "check refuses a spec gate for another SHA" || bad "check refuses a spec gate for another SHA"
out="$(bash "$SP" check "$pkgsha" "gate 6109-x.log SHA=${pkgsha:0:12} TIER=train EXIT=0")"; rc=$?
eq "$rc" 0 "a train-tier gate is a full gate"
out="$(bash "$SP" check "$pkgsha" "gate 6109-x.log SHA=${pkgsha:0:12} TIER=release EXIT=0")"; rc=$?
eq "$rc" 0 "and so is a release-tier one"
# Targets the spec tier never runs: a skill's tests, a language diff's
# parity sweep, the full ritz0 suite.
sksha="$(change .claude/skills/rz-iterate/train.sh)"
out="$(bash "$SP" check "$sksha" "$(spec_q "$sksha" "FULL=[*]")")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "does not cover skill:rz-iterate" "check refuses a spec gate for a skill diff" \
    || bad "check refuses a spec gate for a skill diff (rc=$rc)"
ritz0sha="$(change projects/ritz/ritz0/x.py)"
out="$(bash "$SP" check "$ritz0sha" "$(spec_q "$ritz0sha" "FULL=[*]")")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "does not cover suite-count unit matrix build-all-ritz1" "check refuses a spec gate for a compiler diff" \
    || bad "check refuses a spec gate for a compiler diff (rc=$rc)"

# 6. check: a car of several commits is planned over all of them, from the
# nearest commit already on origin/main or a train tail.
publish() { git update-ref "refs/remotes/origin/$1" "$2"; }
quote() { echo "smoke $(git rev-parse --short=12 "$1") [$2] EXIT=0"; }
base="$(git rev-parse HEAD)"; publish main "$base"
one="$(change projects/ritz/Makefile)"; two="$(change projects/nexus/src/n.ritz)"
range="$(targets "$base..$two")"
eq "$range" "smoke suite-count ritz1-bootstrap tools-unit unit parity:nexus" "(setup) the two commits' plan has neither tools-ratchets nor pkg:nexus"
eq "$(targets "$two^!")" "smoke tools-ratchets ritz1-bootstrap pkg:nexus" "(setup) the tip's plan alone has both"
out="$(bash "$SP" check "$two" "$(quote "$two" "$range")")"; rc=$?
eq "$rc $out" "0 OK smoke ${two:0:12} [$range]" "check accepts a two-commit car's range smoke"
tip_q="$(quote "$two" "$(targets "$two^!")")"
out="$(bash "$SP" check "$two" "$tip_q")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses suite-count tools-unit unit " "check refuses a two-commit car whose smoke ran its tip alone" \
    || bad "check refuses a two-commit car whose smoke ran its tip alone (rc=$rc)"
out="$(bash "$SP" check "$two" "$(spec_q "$two" "FULL=[nexus]")")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "does not cover suite-count unit " "a spec gate quote is held to the whole car" \
    || bad "a spec gate quote is held to the whole car (rc=$rc)"
out="$(bash "$SP" check "$two" "verified smoke+tools-ratchets+ritz1-bootstrap+pkg:nexus on ${base:0:12}")"; rc=$?
[[ $rc -ne 0 ]] && has "$out" "misses suite-count tools-unit unit" "and so is the verified line" \
    || bad "and so is the verified line (rc=$rc)"
# rz names the commits when an earlier one has a REAP of its own.
out="$(bash "$SP" check "$one..$two" "$tip_q")"; rc=$?
eq "$rc $out" "0 OK smoke ${two:0:12} [$(targets "$two^!")]" "check <base>..<sha> plans the commits it names"
out="$(bash "$SP" check "nope..$two" "$tip_q")"; rc=$?
eq "$rc $out" "1 REFUSED: no such commit nope" "and refuses a base that is no commit"
# The commits below the car are not the room's to smoke.
publish "rz-train/${one:0:12}" "$one"
bash "$SP" check "$two" "$tip_q" >/dev/null; eq "$?" 0 "a car on a train's tail is planned from that tail"
publish "rz-train/${two:0:12}" "$two"
bash "$SP" check "$two" "$tip_q" >/dev/null; eq "$?" 0 "a car already on a train is still checked"
for t in "$one" "$two"; do git update-ref -d "refs/remotes/origin/rz-train/${t:0:12}"; done
git checkout -q --detach "$base"; change docs/below.md >/dev/null
git cherry-pick "$one" >/dev/null; publish "rz-train/picked" HEAD
bash "$SP" check "$two" "$tip_q" >/dev/null; eq "$?" 0 "an earlier commit a train cherry-picked is not the car's"
git checkout -q main

# 5. Every run ends by trimming the compiler cache to its cap, as a full gate
# does (ci_local.trim_cas), with the tree's own cas.py.  Last in this file:
# the cas.py it copies in is untracked, and change() would commit it.
# The store is $RITZ_CACHE_DIR, private to this file (top).
export RZ_SMOKE_RUNNER="$T/runner" RITZ_CACHE_MAX_BYTES=300000
# fill_store: ten 100 KB objects, oldest first: 1 MB against a 300 KB cap.
fill_store() {
    local i k
    for i in 0 1 2 3 4 5 6 7 8 9; do
        k="aa$i$(printf '%062d' 0)"; mkdir -p "$RITZ_CACHE_DIR/objects/aa"
        head -c 100000 /dev/zero > "$RITZ_CACHE_DIR/objects/aa/$k.o"
        touch -d "-$((10 - i)) min" "$RITZ_CACHE_DIR/objects/aa/$k.o"
    done
}
store_bytes() { find "$RITZ_CACHE_DIR/objects" -type f -printf '%s\n' | awk '{ s += $1 } END { print s + 0 }'; }
under_cap() { [[ "$(store_bytes)" -le "$RITZ_CACHE_MAX_BYTES" ]]; }
quote_of() { echo "smoke $h12 [smoke tools-ratchets] EXIT=$1"; }
git reset -q --hard "$(change docs/trim.md)"; h12="$(git rev-parse --short=12 HEAD)"
mkdir -p projects/ritz; cp "$HERE/../../../projects/ritz/cas.py" projects/ritz/cas.py

fill_store; out="$(bash "$SP" run 2>"$T/err")"; rc=$?
under_cap && ok "a passing run ends with the store under its cap" || bad "a passing run ends with the store under its cap ($(store_bytes) bytes)"
eq "$rc $out" "0 $(quote_of 0)" "the trim leaves a passing run's EXIT and quote alone (its output is on stderr)"
has "$(cat "$T/err")" "freed 700000 bytes from $RITZ_CACHE_DIR" "the trim says what it freed"
fill_store; out="$(RZ_TEST_FAIL=smoke bash "$SP" run 2>/dev/null)"; rc=$?
under_cap && ok "a failing run trims too" || bad "a failing run trims too ($(store_bytes) bytes)"
eq "$rc $out" "1 $(quote_of 1)" "and keeps its EXIT and quote"
fill_store; out="$(bash "$SP" run 2>&1)"
eq "$(tail -1 <<<"$out")" "$(quote_of 0)" "in a 2>&1 log the quote is still the last line"

# A trim that fails is a warning: the run's verdict is its targets'.
mv projects/ritz/cas.py "$T/cas.py"; printf 'import sys\nsys.exit(3)\n' > projects/ritz/cas.py
out="$(bash "$SP" run 2>"$T/err")"; rc=$?
eq "$rc $out" "0 $(quote_of 0)" "a failing trim leaves a passing run's EXIT at 0"
has "$(cat "$T/err")" "^warning: .*not trimmed" "and warns on stderr"
out="$(RZ_TEST_FAIL=smoke bash "$SP" run 2>/dev/null)"; rc=$?
eq "$rc $out" "1 $(quote_of 1)" "and a failing run's at 1"
mv "$T/cas.py" projects/ritz/cas.py

# Rooms share one store: a trim already under way (the lock held) is
# enough, and this run skips its own rather than wait or scan twice.
fill_store; mkdir -p "$RITZ_CACHE_DIR"
flock "$RITZ_CACHE_DIR/.smoke-gc.lock" sleep 60 & holder=$!
until_true '! flock -n "$RITZ_CACHE_DIR/.smoke-gc.lock" true' || bad "the holder takes the trim lock"
SECONDS=0; out="$(bash "$SP" run 2>"$T/err")"; rc=$?
eq "$rc $out" "0 $(quote_of 0)" "a held trim lock leaves EXIT and quote alone"
under_cap && bad "a held trim lock skips the trim (the store was trimmed)" || ok "a held trim lock skips the trim"
has "$(cat "$T/err")" "trim .*skipped" "and says so"
[[ $SECONDS -lt 30 ]] && ok "without waiting for the lock" || bad "without waiting for the lock (${SECONDS}s)"
kill "$holder"; wait "$holder" 2>/dev/null
unset RZ_SMOKE_RUNNER RITZ_CACHE_MAX_BYTES

echo; [[ $fails -eq 0 ]] && echo "all passed" || { echo "$fails failed"; exit 1; }
