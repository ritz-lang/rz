#!/usr/bin/env bash
#
# Run a room's verification gate so it cannot be killed, cannot overload the
# machine, and always ends in a verdict.
#
#   run-gate.sh <worktree> <name>      start the gate, print its log path
#                                      (<gate dir>/<name>-<sha12>-<n>.log)
#   run-gate.sh --wait <log>           block until it ends; exit with its code
#
# Env overrides:
#   RZ_GATE_CMD    command run from a checkout of <worktree>'s HEAD
#                                                (default: clean ci-local)
#   RZ_GATE_SLOTS  gates allowed at once         (default: host.env, else 1)
#   RZ_TRAIN_SLOTS of those, train gates only    (default: host.env, else 0)
#   RZ_GATE_JOBS   the gate's -j, every tool's   (default: host.env, else each
#                                                 tool's own)
#   RZ_GATE_TMP_ROOT  put the gate's TMPDIR there, a tmpfs (default: host.env,
#                  else beside the checkout)
#   RZ_HOST_ENV    per-host config file          (default: ~/.config/rz/host.env)
#   RZ_GATE_DIR    where logs and slot locks go  (default: ~/dev/ritz-lang/gate-logs)
#   RZ_GATE_POLL   seconds between slot polls    (default: 20; tests use less)
#   RZ_GATE_TRAIN  1 = a merge-train gate        (train.sh gate sets it)
#   RZ_GATE_TIER   spec|train|release            (default: spec for a room
#                                                 gate, train for a train's)
#   RZ_GATE_TRAIN_HOLD  seconds a .train-reserved holds room gates (default 600)
#   RZ_GATE_STARVE seconds a room gate waits before it goes ahead of the
#                  merge trains (default 2700)
#   RZ_GATE_DSTATE_MAX seconds in D state that mark the host unhealthy
#                  (default 600; 0 = no check)
#   RZ_GATE_SHARD_HOSTS  other hosts a train gate's ci-local jobs shard to
#                  (default: host.env, else none: one host)
#
# Why each piece exists (rz-iterate):
#   * systemd-run: a Bash background job dies when the agent's next turn
#     starts, silently.
#   * slots: 12 cores.  ci-local has 180 s timed tests; six concurrent gates
#     turn them into timeouts that look like regressions and are not.
#     Default is 1: concurrent gates OOM'd the WSL VM and took it down.
#     A bigger host raises it in ~/.config/rz/host.env (RZ_GATE_SLOTS=2 on
#     huburght; format in .claude/host-env.sh).  Not above 2 on
#     12 cores, for the timed tests' sake.  An RZ_GATE_SLOTS in the
#     environment still wins over the file.
#   * machine-wide kills: a room that starts ci_local.py or
#     make ci-local outside this script bypasses the slot and ends up with a
#     pytest tree it cannot safely stop.  `pkill -f` and `kill -- -PGID` then
#     match every other room's gated pytest on the host: on chungus,
#     2026-11-21, that killed another room's run 31m18s in.  Run the suite
#     only here, and kill only the PIDs you spawned.
#   * ritz-gate.slice at CPUWeight=100: the slot protects gates from gates,
#     not from room builds.  Task rooms run in ritz-rooms.slice at
#     CPUWeight=20 under a memory cap (.claude/host-budget.sh),
#     so under contention the gate gets 5x a room's share of the CPU.  Both
#     slices nest under ritz.slice, so they are siblings; in app.slice the
#     gate would be weighed against all of app-adele\x2dagent.slice instead.
#     No memory cap on the gate: an OOM kill there is a false red.
#   * SHA in the log name, and the HEAD-moved check: the callback claims a
#     specific commit passed.  A gate that ran while HEAD moved proves nothing.
#   * <name>-<sha12>-<n>.log, a new <n> per run: a re-gate never overwrites
#     an earlier run's log, so a false red's evidence outlives the re-gate
#     that clears it.  Tests: test-run-gate.sh.
#   * train priority: waiting units poll `flock -n` every 20 s,
#     so a freed slot went to whichever poll landed first, and room gates
#     queued later twice beat the train (which carries every REAP behind it).
#     A waiting train gate writes <gate dir>/.train-waiting (its unit name);
#     room gates take no slot while that unit is active.  The train removes
#     the marker on taking its slot or on exit (trap); a marker whose unit is
#     no longer active (a crash, a reboot) is stale and ignored.
#   * train reservation: between `train.sh land` and the next
#     `train.sh gate` (a minute or two: closing tickets, building the next
#     train) no train unit exists, so .train-waiting can't hold the slot,
#     and a room gate took it once and delayed a train ~15 min.  `land`
#     writes <gate dir>/.train-reserved (epoch seconds); room gates take no
#     slot while it is under RZ_GATE_TRAIN_HOLD seconds old (default 600, so
#     a coordinator that never gates again can't starve rooms).  A train gate
#     removes it once its .train-waiting is written, and `train.sh build`
#     removes it for a train that needs no gate.  Fails open: an old,
#     future-dated or unreadable marker is ignored.
#   * reservation from the train gate's end: the slot frees
#     when the train's gate ends, 30-60 s before `land` (the coordinator
#     reads the verdict first), and a room gate first in the FIFO took it
#     in that window five times in one day, ~20 min of train time each.  So
#     a train gate writes .train-reserved itself once its command is done,
#     while it still holds the slot and before its EXIT line; `land`
#     re-stamps it.  On a failed gate too: the coordinator re-gates a halved
#     train next, and that gate is worth more than any one room's.  A train
#     gate stopped or killed before its command ends reserves nothing.  A
#     room gate that wins the flock re-checks the reservation, in case the
#     train wrote it and released the slot between the check and the flock.
#   * FIFO queue: the same poll race reordered room gates too
#     (huburght, 2 slots: ~13 min waits, not in the order asked).  A waiter
#     appends "<unit> <pid> <train>" to <gate dir>/.gate-queue (under flock
#     on .gate-queue.lock) and tries the slots only while no live waiter is
#     ahead of it; a train gate counts only trains ahead (priority above).
#     It leaves the queue on taking a slot or on exit (trap).  An entry whose
#     pid is gone or whose unit is inactive (SIGKILL, reboot) is pruned, so a
#     dead waiter never blocks the queue.  The log's WAITING lines give the
#     position (1 = next).
#   * starvation bound: with one slot, train priority plus the reservation
#     would let a room gate never run while REAPs keep coming: rz gates the
#     next train right after each land, and room gates sat at queue
#     position 1 for 2h+ through seven trains.  Each queue line also
#     carries the time the waiter queued.  The oldest live room waiter is
#     "starved" once it has waited RZ_GATE_STARVE seconds (default 45 min),
#     counted from when it queued or from <gate dir>/.room-override,
#     whichever is later.  A starved room gate ignores .train-reserved and
#     .train-waiting, and train gates count it as ahead of them, so it takes
#     the next free slot.  On taking it, it stamps .room-override, which
#     restarts every room's clock: at most one room gate per RZ_GATE_STARVE
#     seconds goes ahead of trains, so trains can't be starved in turn.
#     With no starved waiter, train priority and reservation hold.  A queue line
#     without a time (a gate started by an older run-gate.sh) never starves.
#   * reserved train slots: with one shared pool, a train only
#     got priority for the NEXT free slot, so train 2 sat queued on
#     huburght behind two room gates for a whole room gate.  RZ_TRAIN_SLOTS
#     (host.env) of the RZ_GATE_SLOTS slots, the top-numbered ones, are for
#     train gates (RZ_GATE_TRAIN=1) only; room gates, starved or not, take
#     slots 0..SLOTS-TRAIN_SLOTS-1.  A train gate tries its reserved slots
#     first (top down), so the general ones stay free for rooms, then any
#     free general slot.  Must be below RZ_GATE_SLOTS (else no room gate
#     ever runs).  On such a host room gates ignore .train-reserved: the
#     next train has its own slot, and the time reservation would only idle
#     a general one.  A starved room gate outranks trains for a general
#     slot only: a train gate takes a free reserved one at any queue
#     position, so neither idles beside the other.  The log
#     header says SLOTS=<n> TRAIN_SLOTS=<m>.
#     train.sh asks rz_train_free (host-env.sh) whether a host has a slot
#     free for a train before it sends one there.
#   * script by path: systemd unescapes and expands `$` in a
#     unit's command line (`$$` -> `$`, `${x}` -> x from the unit's env, or
#     empty), so `bash -c "$INNER"` ran a mangled script: every queue pid was
#     a literal `$`, each waiter pruned the others as dead, and the FIFO was
#     random.  The script goes to <log minus .log>.unit.sh, which the unit
#     deletes as it starts; --setenv values are not expanded, so the env
#     carries the rest.  Tests: test-run-gate-systemd.sh (real systemd-run).
#   * a checkout of the SHA, not the room's worktree: a commit's
#     tools/smoke_stack/core.py matched .gitignore's `core.*`, so it sat
#     untracked in the room's worktree, the gate there passed, and the SHA
#     it vouched for failed the train with ModuleNotFoundError.  So once it
#     has a slot the unit runs `git worktree add --detach
#     <gate dir>/.trees/<unit> <sha>`, runs the command there, and removes
#     the checkout on exit (trap; a run killed outright leaves one that the
#     unit's next run clears), each under the repository's worktree lock
#     (rz_worktree, host-env.sh).  The
#     build caches that matter are outside the tree (the CAS in
#     ~/.cache/ritz), and the gate wipes ritz1/build anyway, so the checkout
#     costs about a second.  The log lists the worktree's ignored or
#     untracked sources (*.py, *.ritz, *.toml, Makefile; build dirs left
#     out) as "NOT IN COMMIT <file> (ignored: <rule>)", so a failure on a
#     missing file names it; --wait prints them.  Those lines fail nothing.
#     A HEAD move in the worktree or the checkout still voids the result.
#   * a TMPDIR of its own that can run binaries: bangerang's
#     JumpCloud CIS policy re-mounts /tmp noexec every 50 min, and every gate
#     there failed at smoke's canary matrix (EACCES running what it built in
#     /tmp).  The command runs with TMPDIR=<gate dir>/.trees/<unit>.tmp, so
#     pytest's tmp_path, tempfile and mktemp all land there.  Before the first
#     step, projects/ritz/tools/exec_tmpdir.py (the probe smoke uses too)
#     writes, chmod +x-es and runs a file in it; if that fails the gate is a
#     SETUP ERROR (exit 2) naming the dir, and the command never runs.  The
#     log's header names the dir (TMPDIR=); the trap removes it with the
#     checkout.  RZ_GATE_PROBE overrides the probe (tests).
#     RZ_GATE_TMP_ROOT in host.env puts it in <that dir>/<unit>.tmp instead,
#     for a host whose disk can't carry its boots: on one EBS volume at 95%
#     busy, guests lost seconds to a write and boots failed that pass on a
#     tmpfs.  It is used only when RZ_GATE_TMP_NEED is free there and the RAM
#     holds that beside the gate (a tmpfs is RAM); if not, the gate takes the
#     path beside its checkout and the log says why (TMPDIR_FALLBACK=).
#     Looked at again when the slot is taken, so the last TMPDIR= counts.
#     TMPDIR_PEAK_MIB= at the end is what the gate's TMPDIR held at most.
#   * a killed gate's trap never ran: what ended units left in either place
#     is cleared when a gate starts (CLEARED), a tmpfs's leftovers being RAM.
#   * a venv that matches the commit's projects/ritz/requirements.lock: when
#     the lock pinned shellcheck-py, every host whose venv
#     had not been re-synced failed its tests, a red train for a host
#     problem.  After the TMPDIR probe, the python3 on PATH (the one the
#     command's make uses) must have every `==` pin installed at that
#     version (rz_venv_drift, host-env.sh; names per PEP 503).  A miss is a
#     SETUP ERROR (exit 2) listing each pin it missed and the pip line that
#     fixes it, and the command never runs.  A commit with no lock checks
#     nothing.  The rest of the closure is tools/python_deps.py's report.
#   * no run-gate scratch in the worktree it tests: a caller
#     kept the log's path in `.gate-log-name` at the worktree root so a later
#     turn could --wait.  Untracked, it made `adele room rm` refuse the worktree
#     at teardown, and on a busy train that papercut is resolved with --force,
#     the one thing the dirty-worktree guard exists to prevent.  A scratch
#     file is never needed inside the tree: the start removes it before the
#     first check (a stale one from an earlier run), the unit removes it as it
#     exits (pass or fail), and --wait removes it on every exit path, including
#     the SIGTERM a `timeout` slice sends (exit 124).  Only an *untracked* file
#     of that exact name is touched; a tracked one is the caller's content.
#     Tests: test-run-gate.sh (section 22), test-train.sh (6b).
#   * EXIT line always written, and --wait reports a unit that died without
#     one (exit 98): "no verdict" must never read as "passed".
#   * the identity (UNIT=, SHA=) is written again as a trailer immediately
#     before EXIT=, and readers take its last occurrence: an
#     operator session once truncated a live log mid-run and lost the header,
#     making a valid EXIT=0 unusable.  --wait on a log with no UNIT= and no
#     verdict says so (98) instead of reading "" as an inactive unit.  END=
#     (epoch) rides in the trailer too: it is the gate's finish time, which
#     train.sh reads into the per-car latency journal.
#   * build-all as well as bootstrap: a change that broke angelo passed a
#     bootstrap-only gate, and main's build-all was red for 9 runs.
#     `rz build --all` honours the `build` known-failures.  A missing
#     toolchain binary (harland's bootx64 without lld-link) is reported as
#     SETUP ERROR (ci_local exit 3; make turns it into 2): not a pass, not a
#     regression.  --wait prints the line; install the tool and re-gate.
#   * straggler units: a test binary in uninterruptible sleep
#     (D state) outlives its timeout's SIGKILL and the unit's stop, so the
#     unit stays loaded with processes in its cgroup and systemd-run refuses
#     its name: the next train gate on that host could not start.  A unit
#     that is not active but still holds processes (TasksCurrent > 0, or
#     deactivating) is never reused; the gate runs as ritz-gate-<name>--<k>,
#     the first free k, with its own checkout, and the log's STRAGGLER line
#     names the unit it stepped around.  An active unit of any of those
#     names is a gate of this name still running, and refuses the start.
#   * the tier: a room gate runs ci-local's `spec` tier, the
#     specs' happy-day steps and each package's spec-listed tests, so a room
#     hears back in minutes; the train's gate runs the `train` tier, every
#     regression step, before anything reaches main.  RZ_GATE_TIER names
#     another (a room after a train-tier quote: train).  The header's TIER=
#     line says which tier a log's verdict is for.
#   * D-state host check: a process in D state for over
#     RZ_GATE_DSTATE_MAX seconds is a kernel wait that is not coming back (a
#     sync(2) queued behind a wedged WSL drvfs mount held every later sync
#     for 21 h).  A gate there hangs behind it and leaves stragglers of its
#     own, so the start is refused with exit 2 and the processes named.  A
#     process counts only if it is still in D state a second later.  ps's
#     etimes is the process's age, not its time in D state: a long-lived
#     process that is briefly in D state on both looks is a false refusal,
#     which is the safe side.  The check does not probe with `timeout 5
#     sync`: that sync would itself queue behind the stuck one, unkillable.
#   * sharded train gates: a train gate's ci-local
#     jobs ran 20-45 min on one host while the other train hosts idled.
#     With RZ_GATE_SHARD_HOSTS (env, else host.env) a train gate's command is
#     projects/ritz/tools/shard_gate.py with the same ci-local args: it splits
#     the jobs into shard_plan.py's balanced shards, runs shard 0 in this
#     gate and shard k through host k's own run-gate.sh (its slots, checks
#     and checkout of the pushed rz-train/<sha12>), reruns here whatever a
#     lost host left without a verdict, and exits with the verdict one host
#     would give.  So this log, its SHA= and EXIT=, and train.sh, are
#     unchanged.  Room gates never shard.  The header's SHARDS= names the
#     hosts (empty: one host).  Tests: test-run-gate.sh (18),
#     tools/test_shard_gate.py.
set -euo pipefail

GATES="${RZ_GATE_DIR:-$HOME/dev/ritz-lang/gate-logs}"

if [[ "${1:-}" == "--wait" ]]; then
    LOG="${2:?usage: $0 --wait <log>}"
    UNIT="$(sed -n 's/^UNIT=//p' "$LOG" | tail -1)"
    # The worktree this log gated, if the log is new enough to name it (see
    # the header).
    WT="$(sed -n 's/^WT=//p' "$LOG" | head -1)"
    # Remove run-gate's scratch from the worktree on every exit path, the
    # SIGTERM a `timeout` slice sends included: on 124 the unit may still be
    # running, and this caller is the only one left to clean it.  Never a
    # tracked file: that would be the caller's content, not our scratch.
    scratch_clean() {
        [[ -n "$WT" && -e "$WT/.gate-log-name" ]] || return 0
        git -C "$WT" ls-files --error-unmatch -- .gate-log-name >/dev/null 2>&1 && return 0
        rm -f "$WT/.gate-log-name" 2>/dev/null || true
    }
    trap 'scratch_clean' EXIT
    trap 'scratch_clean; exit 124' TERM INT
    # An empty unit is not a live unit: with no UNIT= anywhere
    # and no verdict, systemctl would read "" as inactive and this would call
    # a possibly-live gate dead.  Say the log is headerless instead.  The
    # gate writes the identity again as a trailer before EXIT=, so a header
    # truncated mid-run still names the unit and SHA once it ends.
    if [[ -z "$UNIT" ]] && ! grep -q '^EXIT=' "$LOG"; then
        echo "GATE LOG HAS NO UNIT= (truncated?): $LOG" >&2
        exit 98
    fi
    while ! grep -q '^EXIT=' "$LOG"; do
        if ! systemctl --user is-active -q "$UNIT"; then
            sleep 2
            grep -q '^EXIT=' "$LOG" && break
            echo "GATE DIED WITHOUT A VERDICT: $UNIT ($LOG)" >&2
            exit 98
        fi
        sleep 15
    done
    rc="$(sed -n 's/^EXIT=//p' "$LOG" | tail -1)"
    # First, apart from the tail below: they come before any of the output.
    grep '^NOT IN COMMIT ' "$LOG" || true
    # -a: grep leaves out a matching line that is not UTF-8 otherwise.
    grep -Ea '^(SHA|SLOT|TIER|EXIT)=|Stage [0-9]:|passed|FATAL|Failed build|SETUP ERROR|step\(s\) failed|^wall budget: |^  \[(job|boot)\] |^PKG ' "$LOG" | tail -20
    # The REAP quote for a passing gate, last: smoke-plan.sh check reads its
    # tier, and a spec gate's FULL=, the packages ci_local's SPEC FULL line
    # says it ran in full (`*`: no base, so every one).  A spec log without
    # that line has no quote: nothing says what it vouches for.
    if [[ "$rc" == 0 ]]; then
        qsha="$(sed -n 's/^SHA=//p' "$LOG" | tail -1)"
        qtier="$(sed -n 's/^TIER=//p' "$LOG" | tail -1)"
        q="gate $(basename "$LOG") SHA=${qsha:0:12}${qtier:+ TIER=$qtier}"
        if [[ "$qtier" == spec ]]; then
            full="$(sed -n 's/^SPEC FULL: *//p' "$LOG" | head -1 | sed 's/ *$//')"
            if ! grep -q '^SPEC FULL:' "$LOG"; then
                echo "NO QUOTE: a spec gate log with no SPEC FULL line" >&2
                q=""
            elif [[ "$full" == "(no --diff-base"* ]]; then
                q+=" FULL=[*]"
            else
                q+=" FULL=[$full]"
            fi
        fi
        [[ -z "$q" ]] || echo "QUOTE $q EXIT=0"
    fi
    exit "$rc"
fi

if [[ $# -ne 2 ]]; then
    echo "usage: $0 <worktree> <name>   |   $0 --wait <log>" >&2
    exit 2
fi

WT="$(cd "$1" && pwd -P)"
NAME="$2"
# run-gate's scratch (see the header).  Clear a stale one before
# anything else can fail: it is untracked, so it would otherwise outlive a
# refused gate too.  Never a *tracked* file of that name: that is content.
scratch_clean() {
    [[ -e "$WT/.gate-log-name" ]] || return 0
    git -C "$WT" ls-files --error-unmatch -- .gate-log-name >/dev/null 2>&1 && return 0
    rm -f "$WT/.gate-log-name" 2>/dev/null || true
}
scratch_clean
# shellcheck source=../../host-env.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../host-env.sh"
rz_host_env_load || exit 2
# Where a published toolchain build may be fetched from:
# a mirror of toolchain-<key>.{tar.gz,json}.  The caller's environment wins
# over host.env, as the budget and CPU-factor overrides do.  The plan below
# fetches and unpacks it once; the gate seeds from the shared cache.
TOOLCHAIN_PUBLISH_DIR="${RZ_TOOLCHAIN_PUBLISH_DIR:-${HOST_ENV[RZ_TOOLCHAIN_PUBLISH_DIR]:-}}"
TOOLCHAIN_URL="${RZ_TOOLCHAIN_URL:-${HOST_ENV[RZ_TOOLCHAIN_URL]:-}}"
# The tier (see the header).
if [[ "${RZ_GATE_TRAIN:-0}" == 1 ]]; then TIER="${RZ_GATE_TIER:-train}"; else TIER="${RZ_GATE_TIER:-spec}"; fi
case "$TIER" in
    spec|train|release) ;;
    *) echo "error: RZ_GATE_TIER must be spec, train or release: '$TIER'" >&2; exit 2 ;;
esac
# Slots, and how many of them only train gates take.
SLOT_CFG="$(rz_gate_slots)" || exit 2
read -r SLOTS TSLOTS <<<"$SLOT_CFG"
# The ritz0 suite budget's scale on this host: host.env's
# RZ_TEST_BUDGET_SCALE, or the same name in this script's environment.  The
# unit gets it under that name; main.yml's ritz0 step turns it into
# RITZ_TEST_BUDGET_SCALE for check_test_budget.py alone.  Never set
# RITZ_TEST_BUDGET_SCALE host-wide (e.g. with systemctl set-environment):
# every pytest inherits it, and tools/test_check_test_budget.py went red.
BUDGET_SCALE="${RZ_TEST_BUDGET_SCALE:-${HOST_ENV[RZ_TEST_BUDGET_SCALE]:-}}"
if [[ -n "$BUDGET_SCALE" ]] && ! rz_budget_scale_ok "$BUDGET_SCALE"; then
    echo "error: RZ_TEST_BUDGET_SCALE must be a number > 0 like 1.5: '$BUDGET_SCALE'" >&2
    exit 2
fi
# This host's fixed CPU factor for that budget: RZ_CPU_FACTOR in
# this script's environment (one gate), else host.env's.  The unit gets it
# under that name; main.yml's ritz0 step hands it to cpu_calibrate.py as
# --factor, never to pytest.  Unset, the step measures the factor live.
if [[ -n "${RZ_CPU_FACTOR:-}" ]]; then
    CPU_FACTOR="$RZ_CPU_FACTOR" CPU_FACTOR_FROM="environment"
else
    CPU_FACTOR="${HOST_ENV[RZ_CPU_FACTOR]:-}" CPU_FACTOR_FROM="host.env"
fi
if [[ -n "$CPU_FACTOR" ]] && ! rz_budget_scale_ok "$CPU_FACTOR"; then
    echo "error: RZ_CPU_FACTOR must be a number > 0 like 1.67: '$CPU_FACTOR'" >&2
    exit 2
fi
if [[ -n "$CPU_FACTOR" ]]; then
    CPU_FACTOR_HDR="$CPU_FACTOR ($CPU_FACTOR_FROM)"
else
    CPU_FACTOR_HDR="(measured)"
fi
# The gate's parallelism: RZ_GATE_JOBS in this script's
# environment (one gate), else host.env's.  The unit gets it as RZ_GATE_JOBS,
# which main.yml's `rz build/test -j` and the Makefile's tool -j read, and
# under the name of each knob that already had one: RITZ1_JOBS (every ritz1
# make -j: scripts/ritz1-jobs.sh, regression.sh, run_regression_matrix.py, the
# builder image's bootstrap), PYTEST_J (the ritz0 and tools/ suites),
# RATCHETS_J (the source ratchets) and REGRESSION_JOBS (regression.sh).
# Unset, none of them is passed, not even empty: the Makefile's `PYTEST_J ?=
# $(shell ...)` keeps an empty environment value and would run `pytest -n`
# with no count.
# Not MAKEFLAGS=-jN: the gate's top-level make runs `smoke` then `ci-local`,
# whose steps must stay in order; every make that recurses into ritz1 already
# passes its own -j$(RITZ1_J).
if [[ -n "${RZ_GATE_JOBS+set}" ]]; then
    GATE_JOBS="$RZ_GATE_JOBS" GATE_JOBS_FROM="environment"
else
    GATE_JOBS="${HOST_ENV[RZ_GATE_JOBS]:-}" GATE_JOBS_FROM="host.env"
fi
JOBS_ENV=()
if [[ -n "${RZ_GATE_JOBS+set}" || -n "$GATE_JOBS" ]]; then
    if [[ ! "$GATE_JOBS" =~ ^[1-9][0-9]*$ ]]; then
        echo "error: RZ_GATE_JOBS must be a whole number >= 1: '$GATE_JOBS'" >&2
        exit 2
    fi
    for k in RZ_GATE_JOBS RITZ1_JOBS PYTEST_J RATCHETS_J REGRESSION_JOBS; do
        JOBS_ENV+=("--setenv=$k=$GATE_JOBS")
    done
    GATE_JOBS_HDR="$GATE_JOBS ($GATE_JOBS_FROM)"
else
    GATE_JOBS_HDR="(defaults)"
fi
# The per-test wall bound for `rz test` (RITZ_TEST_CASE_TIMEOUT_MS).  The
# suite's 10 s default is sized for one CI runner; a shared gate host can
# starve a crypto/ssh test past it, a wall-clock flake rather than a
# regression.  RZ_GATE_CASE_TIMEOUT_MS in this script's environment (one
# gate), else host.env's, raises it; unset leaves the suite's default.  This
# relaxes a latency bound, never a correctness one: a hung test still meets
# the file-level timeout.
if [[ -n "${RZ_GATE_CASE_TIMEOUT_MS+set}" ]]; then
    CASE_TIMEOUT_MS="$RZ_GATE_CASE_TIMEOUT_MS" CASE_TIMEOUT_FROM="environment"
else
    CASE_TIMEOUT_MS="${HOST_ENV[RZ_GATE_CASE_TIMEOUT_MS]:-}" CASE_TIMEOUT_FROM="host.env"
fi
if [[ -n "$CASE_TIMEOUT_MS" ]]; then
    if [[ ! "$CASE_TIMEOUT_MS" =~ ^[1-9][0-9]*$ ]]; then
        echo "error: RZ_GATE_CASE_TIMEOUT_MS must be a whole number >= 1: '$CASE_TIMEOUT_MS'" >&2
        exit 2
    fi
    JOBS_ENV+=(--setenv=RITZ_TEST_CASE_TIMEOUT_MS="$CASE_TIMEOUT_MS")
fi
# Wipe ritz1/build too: a gate is a verdict on the commit, not on whatever
# objects an earlier base left behind.  Reusing it gave 30 bogus failures
# from stale struct layouts.
#
# Smoke is the toolchain job's first step, so a fully broken
# commit fails in minutes: every job that compiles needs that job, and
# tools-tests, the one beside it, still runs to the end.  It runs there,
# not ahead of ci-local in this tree, because the toolchain job's checkout is
# where its ritz1_bootstrap gets used: the toolchain job builds
# ritz1_bootstrap, ritz1 and the native rz once and hands them to every job
# that needs them.  tools-tests and the toolchain job run concurrently
# (--parallel), and the jobs that need the toolchain job's build start
# together once it passes: GitHub
# runs the jobs in parallel on separate runners, so the gate's wall time is
# its slowest chain of jobs, not their sum.  ci-local gives each running job
# a share of RZ_GATE_JOBS and of the boot pool, not the whole host.
# tools-tests is its own job because the tools/ suite is the bootstrap chain's
# largest step (~266 s of ~875 s at p50) and depends on none of that chain,
# so it does not belong in the bootstrap chain.  `--parallel` gives each job
# its own git checkout for the same reason a separate runner does: in one tree,
# build-all rebuilt harland.elf with ritz0 while bootstrap's boot asserted the
# manifest named ritz1 (a red step neither job produces alone).  build-all's
# `rz build --all` (~30 s on a warm CAS) fails a broken ecosystem package
# early; test-all (`./rz test --all`) fails a package test break in the gate,
# not CI after the push to main; one `PKG <VERDICT> <id>` line per package.  The
# shared CAS singleflights a module built by two jobs at once.
#
# The base: ci-local --diff-base skips "ritz0 unit tests" when
# no change since it can reach that step (tools/ritz0_scope.py; it prints
# SKIPPED ... (base <sha7>), never silently).  A train passes its BASE as
# RZ_GATE_BASE; a room gate uses its merge-base with origin/main.  A base
# that doesn't resolve is dropped, and no base means the step runs.
#
# The bootstrap jobs: the four that need the toolchain
# job's build carry the compiler suites and the three-way differential, which
# a userland-only diff cannot change.  When tools/compiler_scope.py says no
# change since the base can reach the compiler, they are left out; the
# toolchain job still builds the compiler (from make's SEED=auto, or a
# published exact toolchain) and hands it to build-all and test-all.  The
# classifier fails safe: any
# doubt, no base, or an unknown path keeps the full bootstrap.  Set
# RZ_GATE_ALWAYS_BOOTSTRAP=1 to force it (recovery, and the delta baseline).
#
# The compiler steps: ci-local's
# --compiler-gate auto skips the ritz0 and ritz1 suites, the matrix, rz's parity and the
# differentials when ritz1's build closure at HEAD hashes the same as at the
# base (tools/compiler_closure.py, the rule smoke-plan.sh and train.sh's
# planning share).  RZ_GATE_COMPILER=1 is the full compiler gate whatever the
# diff (a bug hunt, a language-standard change): the toolchain jobs, every
# compiler step and every package's sweep (tools/gate_scope.py).  RZ_GATE_COMPILER=0, or unset, is ci-local's
# default, auto (COMPILER_GATE_DEFAULT).  Every gate passes --ledger
# (tools/compiler_ledger.py): it records each compiler step
# that passes at its closure key, and auto skips a step already proven at
# HEAD's key, so a fix-forward train does not re-prove its compiler car.
# RZ_GATE_COMPILER=1 (`run`) still runs every step.
BASE="${RZ_GATE_BASE:-}"
[[ -n "$BASE" ]] || BASE="$(git -C "$WT" merge-base origin/main HEAD 2>/dev/null)" || BASE=""
BASE="$(git -C "$WT" rev-parse --verify --quiet "${BASE:-none}^{commit}" 2>/dev/null)" || BASE=""
SHA="$(git -C "$WT" rev-parse HEAD)"
# Fetch-vs-build: the compiler is named by its own source key
# (`toolchain-<key>`), not the whole staged tree.  When a build for this
# commit's toolchain key is already published (a cache hit, or
# RZ_TOOLCHAIN_PUBLISH_DIR/URL/DESCRIPTOR), the toolchain job seeds its
# compiled bytes and the gate skips the other bootstrap jobs -- the
# fixed-point result was
# recorded when the build was published.  With nothing published the gate
# builds it as before; a trusted run (the train) publishes it for the
# commits after it (toolchain_gate.plan's bootstrap=False).  A stub tree, a
# missing tool, or any error leaves the default, full command untouched.
TOOLCHAIN_FETCH=0
# The compiler suites and the self-hosted sweeps live in the four jobs that
# need the toolchain job beside build-all and test-all; those two and
# tools-tests need a compiler but not this commit's compiler suites, and the
# toolchain job builds or fetches the compiler they all take.  rz-parity is rz's own check, run beside
# test-all's sweep; ci_local skips its step unless the
# closure, rz or rz0 changed.  ritz0-os, the OS built a second time by
# ritz0, is release-only (main.yml's `if:`): a train gate
# leaves the job out rather than check it out to skip every step.
COMPILER_JOBS="--job build-all --job test-all --job tools-tests --job toolchain --job rz-parity"
TOOLCHAIN_JOBS="$COMPILER_JOBS --job compiler-suites --job selfhosted-build"
if [[ "$TIER" == release ]]; then TOOLCHAIN_JOBS+=" --job ritz0-os"; fi
TOOLCHAIN_KEY=""
TOOLCHAIN_CACHE=""
# RZ_GATE_COMPILER=1 builds it here whatever is published: a forced compiler
# gate proves this commit's bootstrap, not a recorded one.
if [[ -z "${RZ_GATE_CMD:-}" && "${RZ_GATE_COMPILER:-}" != 1 \
        && -f "$WT/projects/ritz/tools/toolchain_gate.py" ]]; then
    # Prefer the artifact for this commit's ritz0-seeded key (the cache-hit
    # path).  Only if that is not published does the
    # default seed come in: the newest published toolchain, whose key this
    # commit's *seeded* build is named by.
    TOOLCHAIN_SEED=""
    plan=(plan "$SHA" --root "$WT")
    if [[ -n "$TOOLCHAIN_PUBLISH_DIR" ]]; then
        plan+=(--publish-dir "$TOOLCHAIN_PUBLISH_DIR")
    fi
    if [[ -n "$TOOLCHAIN_URL" ]]; then
        plan+=(--url "$TOOLCHAIN_URL")
    fi
    PLAN="$(cd "$WT" && python3 projects/ritz/tools/toolchain_gate.py "${plan[@]}" 2>/dev/null)" || PLAN=""

    if [[ "$PLAN" == bootstrap=1* && ( -n "$TOOLCHAIN_PUBLISH_DIR" || -n "$TOOLCHAIN_URL" ) ]]; then
        TOOLCHAIN_SEED="$(RZ_TOOLCHAIN_PUBLISH_DIR="$TOOLCHAIN_PUBLISH_DIR" \
            RZ_TOOLCHAIN_URL="$TOOLCHAIN_URL" \
            bash "$WT/projects/ritz/scripts/seed-compiler.sh" --latest-key 2>/dev/null || true)"
        if [[ -n "$TOOLCHAIN_SEED" && "$TOOLCHAIN_SEED" != ritz0 ]]; then
            seeded_key="$(cd "$WT" && python3 projects/ritz/tools/builder_src_key.py \
                --toolchain --seed "$TOOLCHAIN_SEED" "$SHA")"
            plan=(plan "$SHA" --root "$WT" --key "$seeded_key")
            if [[ -n "$TOOLCHAIN_PUBLISH_DIR" ]]; then
                plan+=(--publish-dir "$TOOLCHAIN_PUBLISH_DIR")
            fi
            if [[ -n "$TOOLCHAIN_URL" ]]; then
                plan+=(--url "$TOOLCHAIN_URL")
            fi
            PLAN="$(cd "$WT" && python3 projects/ritz/tools/toolchain_gate.py "${plan[@]}" 2>/dev/null)" || PLAN=""
        fi
    fi

    if [[ "$PLAN" == bootstrap=* ]]; then
        TOOLCHAIN_KEY="${PLAN#* key=}"; TOOLCHAIN_KEY="${TOOLCHAIN_KEY%% *}"
    fi
    if [[ "$PLAN" == bootstrap=0* ]]; then
        TOOLCHAIN_FETCH=1
        TOOLCHAIN_JOBS="$COMPILER_JOBS"
        # The unit's systemd environment does not inherit a custom
        # RZ_TOOLCHAIN_CACHE; name the one the plan just unpacked into.
        if [[ "$PLAN" == *" root="* ]]; then
            TOOLCHAIN_CACHE="$(dirname "${PLAN#* root=}")"
        fi
    fi
fi
# Nothing published for this commit's key does not by itself
# require a bootstrap -- a userland-only diff cannot change the compiler, so
# the toolchain job builds from make's seed compiler (SEED=auto) and
# the compiler suites + differential are left out.  The classifier fails
# safe: an unknown path, no base or any error keeps the full job.  A
# published exact toolchain (above) already seeded the bytes and needs no
# classifier.  RZ_GATE_ALWAYS_BOOTSTRAP=1 forces the baseline.
# COMPILER_NOTE is the classifier's own verdict, written to the log below
# rather than the caller's stdout (which carries only the log path).
COMPILER_SCOPE="unknown"
COMPILER_NOTE=""
if [[ "$TOOLCHAIN_FETCH" = 1 ]]; then
    COMPILER_SCOPE="fetch"
elif [[ -z "${RZ_GATE_CMD:-}" && -n "$BASE" \
        && "${RZ_GATE_ALWAYS_BOOTSTRAP:-0}" != 1 && "${RZ_GATE_COMPILER:-}" != 1 \
        && -f "$WT/projects/ritz/tools/compiler_scope.py" ]]; then
    if COMPILER_NOTE="$(python3 "$WT/projects/ritz/tools/compiler_scope.py" "$BASE" 2>&1)"; then
        COMPILER_SCOPE="userland"
        TOOLCHAIN_JOBS="$COMPILER_JOBS"
    else
        COMPILER_SCOPE="changed"
    fi
elif [[ "${RZ_GATE_ALWAYS_BOOTSTRAP:-0}" = 1 || "${RZ_GATE_COMPILER:-}" = 1 ]]; then
    COMPILER_SCOPE="forced"
fi
# The compiler jobs (compiler-suites, selfhosted-build) run only for a
# change that reaches the compiler, ritzlib, the build system or the gate's
# tools: tools/gate_scope.py's rule, which leaves them out of a diff whose
# only compiler_scope.py hits are the gate's notes (.claude/), docs, or
# known-failures entries for a boot or the package sweep; and a diff only
# in the compiler's test corpora runs compiler-suites alone, whose suites
# read them (exit 3).  The toolchain job still bootstraps (SEED_BASE
# below): that is compiler_scope's call.  Any doubt, and a release gate,
# keeps them.
COMPILER_JOBS_NOTE=""
if [[ "$COMPILER_SCOPE" == changed && "$TIER" != release \
        && -f "$WT/projects/ritz/tools/gate_scope.py" ]]; then
    jobs_rc=0
    COMPILER_JOBS_NOTE="$(cd "$WT" && python3 projects/ritz/tools/gate_scope.py --compiler-jobs "$BASE" 2>&1)" || jobs_rc=$?
    case "$jobs_rc" in
        0) TOOLCHAIN_JOBS="$COMPILER_JOBS" ;;
        3) TOOLCHAIN_JOBS="$COMPILER_JOBS --job compiler-suites" ;;
    esac
fi
SEED_BASE=""
if [[ "$TOOLCHAIN_FETCH" = 0 && "$COMPILER_SCOPE" != userland && -n "$BASE" ]]; then
    SEED_BASE="$BASE"
fi
COMPILER_GATE=""
case "${RZ_GATE_COMPILER:-}" in
    1) COMPILER_GATE="--compiler-gate run" ;;
    0) COMPILER_GATE="--compiler-gate auto" ;;
esac
# A fetched toolchain is seeded by the toolchain job's build step
# (scripts/toolchain-build.sh asks the same plan), in the checkout it hands
# off from; the unit's environment names the cache the plan unpacked into.
# A gate runs every job to the end, so one pass names every failure and a
# red train is fixed in one round.  RZ_GATE_FAIL_FAST=1 stops at the first.
FAIL_FAST=""
[[ "${RZ_GATE_FAIL_FAST:-0}" == 1 ]] && FAIL_FAST="--fail-fast"
CI_ARGS="--tier $TIER ${FAIL_FAST:+$FAIL_FAST }--parallel --ledger ${BASE:+--diff-base $BASE }${COMPILER_GATE:+$COMPILER_GATE }${TOOLCHAIN_JOBS}"
# A sharded train gate (see the header): the same ci-local args, as
# shard_gate.py's shards over this host and RZ_GATE_SHARD_HOSTS.
SHARD_HOSTS="${RZ_GATE_SHARD_HOSTS-${HOST_ENV[RZ_GATE_SHARD_HOSTS]:-}}"
if [[ -n "$SHARD_HOSTS" && ! "$SHARD_HOSTS" =~ ^[A-Za-z0-9._-]+([[:space:]]+[A-Za-z0-9._-]+)*$ ]]; then
    echo "error: RZ_GATE_SHARD_HOSTS must be a space-separated host list: '$SHARD_HOSTS'" >&2
    exit 2
fi
[[ "${RZ_GATE_TRAIN:-0}" == 1 && -z "${RZ_GATE_CMD:-}" ]] || SHARD_HOSTS=""
if [[ -n "$SHARD_HOSTS" ]]; then
    RUN_CI="cd projects/ritz && python3 tools/shard_gate.py run --name $NAME --hosts \"$SHARD_HOSTS\" ${BASE:+--base $BASE }-- $CI_ARGS"
else
    RUN_CI="make -C projects/ritz ci-local ARGS=\"$CI_ARGS\""
fi
CMD="${RZ_GATE_CMD:-rm -rf projects/ritz/.regression projects/ritz/ritz1/build && $RUN_CI}"
UNIT="ritz-gate-$NAME"
PROBE="${RZ_GATE_PROBE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd -P)/projects/ritz/tools/exec_tmpdir.py}"

# Uncommitted tracked changes would be tested but not merged.
if ! git -C "$WT" diff --quiet HEAD; then
    echo "error: $WT has uncommitted tracked changes; commit first" >&2
    exit 1
fi
# A unit name still held by a straggler (see the header): an
# inactive or stopping unit whose cgroup still has processes.
unit_occupied() {
    local state tasks
    state="$(systemctl --user show -p ActiveState --value "$1" 2>/dev/null)" || state=""
    tasks="$(systemctl --user show -p TasksCurrent --value "$1" 2>/dev/null)" || tasks=""
    [[ "$state" == deactivating ]] && return 0
    [[ "$tasks" =~ ^[0-9]{1,9}$ ]] && (( tasks > 0 ))
}
# rz_gate_sweep <dir>...: remove the checkouts and TMPDIRs in each that a unit
# left which has ended and holds no process, printing each one's path.
rz_gate_sweep() {
    local dir left unit
    for dir in "$@"; do
        for left in "$dir"/ritz-gate-*; do
            [[ -d "$left" && ! -L "$left" ]] || continue
            unit="$(basename "$left" .tmp)"
            systemctl --user is-active -q "$unit" && continue
            unit_occupied "$unit" && continue
            chmod -R u+rwx "$left" 2>/dev/null
            rm -rf "$left" && echo "$left"
        done
    done
}
# rz_gate_tmp_lacks <root> <bytes>: why <root> can't hold a gate's TMPDIR of
# that size; nothing when it can.
rz_gate_tmp_lacks() {
    local root="$1" need="$2" gib=$((1024 ** 3)) free ram
    [[ -d "$root" && -w "$root" ]] || { echo "$root is no directory this user can write"; return; }
    free="$(df -B1 --output=avail "$root" 2>/dev/null | tail -n 1)"
    (( ${free:-0} >= need )) || { echo "$root has $((${free:-0} / gib)) GiB free, a gate needs $((need / gib))"; return; }
    ram="$(awk '/^MemAvailable:/ { print $2 }' "${RZ_MEMINFO:-/proc/meminfo}")"
    ram=$((${ram:-0} * 1024))
    (( ram >= need + RZ_GATE_RAM )) \
        || echo "$((ram / gib)) GiB of RAM available, a gate and its TMPDIR need $(((need + RZ_GATE_RAM) / gib))"
}
STRAGGLER=""
k=1
while :; do
    if systemctl --user is-active -q "$UNIT"; then
        echo "error: $UNIT is already running" >&2
        exit 1
    fi
    unit_occupied "$UNIT" || break
    [[ -n "$STRAGGLER" ]] || STRAGGLER="$UNIT"
    k=$((k + 1))
    UNIT="ritz-gate-$NAME--$k"
done
# The unit's checkout, and its own exec-able TMPDIR beside it.
TREE="$GATES/.trees/$UNIT"
DISK_TMP="$TREE.tmp"
GATE_TMP="$DISK_TMP"
# What a gate's TMPDIR is taken to need in RZ_GATE_TMP_ROOT: 48 boots at once,
# the pool's width on 192 CPUs, of 1.2 GB, the most one of ten measured held
# (the guest that builds ritz1), and 8 GiB for the suites.  A bound, until
# full gates have logged their TMPDIR_PEAK_MIB.  And the RAM the gate takes
# beside it: ritz-gate.slice's peak on that host was 43 GB.
TMP_NEED="$(rz_size_bytes "${RZ_GATE_TMP_NEED:-64G}")"
RZ_GATE_RAM=$((43 * 1024 ** 3))
TMP_ROOT="${RZ_GATE_TMP_ROOT-${HOST_ENV[RZ_GATE_TMP_ROOT]:-}}"
TMP_FALLBACK=""
if [[ -n "$TMP_ROOT" ]]; then
    TMP_FALLBACK="$(rz_gate_tmp_lacks "$TMP_ROOT" "$TMP_NEED")"
    [[ -n "$TMP_FALLBACK" ]] || GATE_TMP="$TMP_ROOT/$UNIT.tmp"
fi

# A process stuck in D state (see the header).  The first look
# is the common, healthy path: one ps, no wait.  A candidate counts only if
# it is still in D state a second later.
DSTATE_MAX="${RZ_GATE_DSTATE_MAX:-600}"
if [[ ! "$DSTATE_MAX" =~ ^[0-9]+$ ]]; then
    echo "error: RZ_GATE_DSTATE_MAX must be a whole number of seconds (0 = off): '$DSTATE_MAX'" >&2
    exit 2
fi
dstate_stuck() {
    ps -eo pid=,stat=,etimes=,args= | awk -v max="$DSTATE_MAX" '$2 ~ /^D/ && $3 > max'
}
if [[ "$DSTATE_MAX" -gt 0 ]]; then
    stuck="$(dstate_stuck)"
    if [[ -n "$stuck" ]]; then
        sleep 1
        again="$(dstate_stuck)"
        stuck="$(awk 'NR == FNR { seen[$1] = 1; next } seen[$1]' <(printf '%s\n' "$stuck") <(printf '%s\n' "$again"))"
    fi
    if [[ -n "$stuck" ]]; then
        {
            echo "HOST UNHEALTHY: processes in D state for over ${DSTATE_MAX}s; a gate here would hang behind them:"
            printf '%s\n' "$stuck" | sed 's/^ */  /'
            echo "Clear them (on WSL: wsl --shutdown) or gate on another host."
        } >&2
        exit 2
    fi
fi

mkdir -p "$GATES"
# One log per run, never reused: a re-gate of the same SHA must not truncate
# the earlier run's log and lose the evidence (an EXIT=2) behind it.  noclobber makes the create atomic (O_EXCL), so two runs racing for
# the same <n> can't share a log; the loser takes the next number.
n=1
while :; do
    LOG="$GATES/$NAME-${SHA:0:12}-$n.log"
    if (set -C; : > "$LOG") 2>/dev/null; then break; fi
    if [[ ! -e "$LOG" ]]; then
        echo "error: cannot create $LOG" >&2
        exit 1
    fi
    n=$((n + 1))
done
[[ -z "$STRAGGLER" ]] || printf 'STRAGGLER %s still holds processes; this gate runs as %s\n' "$STRAGGLER" "$UNIT" >> "$LOG"
printf 'UNIT=%s\nSHA=%s\nBASE=%s\nCMD=%s\nTMPDIR=%s\nWT=%s\nBUDGET_SCALE=%s\nCPU_FACTOR=%s\nGATE_JOBS=%s\nSLOTS=%s TRAIN_SLOTS=%s\nSHARDS=%s\n' \
    "$UNIT" "$SHA" "$BASE" "$CMD" "$GATE_TMP" "$WT" "$BUDGET_SCALE" "$CPU_FACTOR_HDR" "$GATE_JOBS_HDR" "$SLOTS" "$TSLOTS" "$SHARD_HOSTS" >> "$LOG"
[[ -z "$TMP_FALLBACK" ]] || echo "TMPDIR_FALLBACK=$TMP_FALLBACK" >> "$LOG"
# The compiler build decision: fetch a published
# toolchain-<key> (and skip the bootstrap jobs) or build it.
if [[ "$TOOLCHAIN_FETCH" = 1 ]]; then
    printf 'TOOLCHAIN=fetch key=%s\n' "$TOOLCHAIN_KEY" >> "$LOG"
else
    printf 'TOOLCHAIN=bootstrap key=%s\n' "$TOOLCHAIN_KEY" >> "$LOG"
fi
[[ -z "$SEED_BASE" ]] || printf 'SEED_BASE=%s\n' "$SEED_BASE" >> "$LOG"
# The jobs this gate runs and why the bootstrap jobs are in or out; the
# classifier's reason lines follow.
printf 'JOBS=%s\nCOMPILER=%s\nTIER=%s\n' "$TOOLCHAIN_JOBS" "$COMPILER_SCOPE" "$TIER" >> "$LOG"
[[ -z "$COMPILER_NOTE" ]] || printf '%s\n' "$COMPILER_NOTE" >> "$LOG"
[[ -z "$COMPILER_JOBS_NOTE" ]] || printf '%s\n' "$COMPILER_JOBS_NOTE" >> "$LOG"

# Source files the room's worktree has and the commit doesn't.
# The gate can't see them (it runs on a checkout of the SHA), so a gate that
# fails on a missing import says why: "NOT IN COMMIT <file> (ignored: <rule>)".
# Informational: a scratch file the commit doesn't need fails nothing.
not_in_commit() {
    local src=('*.py' '*.ritz' '*.toml' '*Makefile') skip f how n=0
    # Build output and caches: never source, and never meant to be committed.
    skip='(build|\.ritz-cache[^/]*|__pycache__|\.regression|\.pytest_cache|\.venv|venv|node_modules)'
    {
        git -C "$WT" ls-files --others --exclude-standard -- "${src[@]}" | sed 's/^/U /'
        git -C "$WT" ls-files --others --ignored --exclude-standard -- "${src[@]}" | sed 's/^/I /'
    } | grep -Ev "^. (.*/)?$skip/" | while read -r how f; do
        n=$((n + 1))
        if [[ $n -gt 20 ]]; then echo "NOT IN COMMIT ... (more; see git status --ignored)"; break; fi
        if [[ $how == U ]]; then
            echo "NOT IN COMMIT $f (untracked)"
        else
            echo "NOT IN COMMIT $f (ignored: $(git -C "$WT" check-ignore -v -- "$f" | cut -f1))"
        fi
    done
}
not_in_commit >> "$LOG" 2>/dev/null || true

# The inner script reads everything from the environment, so nothing here
# needs a second layer of quoting.
read -r -d '' INNER <<'EOF' || true
set -u
# Bash holds the script open, so it can go now (see "script by path" above).
rm -f "$0"
# Train priority (see the header).
MARK="$RZ_DIR/.train-waiting"
unmark() {
    if [ "$(cat "$MARK" 2>/dev/null)" = "$RZ_UNIT" ]; then rm -f "$MARK"; fi
}
RES="$RZ_DIR/.train-reserved"
if [ "$RZ_TRAIN" = 1 ]; then
    echo "$RZ_UNIT" > "$MARK" 2>/dev/null
    # .train-waiting now holds the slot for us; the reservation is done.
    rm -f "$RES"
fi
# Train reservation (see the header).  Fails open: anything but
# a time from the last RZ_HOLD seconds is ignored.
train_reserved() {
    [ "$RZ_TRAIN" = 1 ] && return 1
    # Reserved train slots supersede it (see the header).
    [ "$RZ_TSLOTS" -gt 0 ] 2>/dev/null && return 1
    local t now
    t="$(cat "$RES" 2>/dev/null)" || return 1
    now="$(date +%s)"
    [ "$t" -le "$now" ] 2>/dev/null && [ $((now - t)) -lt "$RZ_HOLD" ] 2>/dev/null
}
# A room gate yields while a train gate is waiting and its unit is alive.
train_waiting() {
    [ "$RZ_TRAIN" = 1 ] && return 1
    local u
    u="$(cat "$MARK" 2>/dev/null)" || return 1
    [ -n "$u" ] && systemctl --user is-active -q "$u"
}
# FIFO queue (see the header).  One line per waiter,
# "<unit> <pid> <train> <queued epoch>", edited only under flock on
# .gate-queue.lock.
Q="$RZ_DIR/.gate-queue"
OVR="$RZ_DIR/.room-override"
ME="$RZ_UNIT $$ $RZ_TRAIN $(date +%s)"
# Starvation bound (see the header).  starved <queued epoch>:
# has a room gate queued then waited RZ_STARVE seconds, counting from the last
# override if that is later?  Fails closed (not starved) on anything odd.
starved() {
    local e="$1" o now
    [ -n "$e" ] && [ "$e" -ge 0 ] 2>/dev/null || return 1
    o="$(cat "$OVR" 2>/dev/null)"
    [ "$o" -ge 0 ] 2>/dev/null || o=0
    now="$(date +%s)"
    [ "$o" -le "$now" ] || o=0
    [ "$o" -gt "$e" ] && e=$o
    [ $((now - e)) -ge "$RZ_STARVE" ] 2>/dev/null
}
# Slots a room gate may take, and the top ones RZ_TRAIN_SLOTS reserves for
# trains.  reserved_slots is empty when nothing is reserved.
general_slots() { seq 0 $((RZ_SLOTS - RZ_TSLOTS - 1)); }
reserved_slots() { seq $((RZ_SLOTS - 1)) -1 $((RZ_SLOTS - RZ_TSLOTS)) 2>/dev/null; }
# The slots this gate may take, in the order it tries them: a room gate the
# general ones, a train gate its reserved ones first, then any.
slots() {
    if [ "$RZ_TRAIN" = 1 ]; then { reserved_slots; general_slots; }
    else general_slots; fi
}
qlock() { exec 8>>"$Q.lock" && flock 8; }
qunlock() { exec 8>&-; }
dequeue() {
    qlock || return
    grep -vxF "$ME" "$Q" > "$Q.tmp" 2>/dev/null; mv -f "$Q.tmp" "$Q"
    qunlock
}
# ahead: set n (how many live waiters are ahead of this one) and st (1 if
# this is a starved room gate, else 0).  Prunes dead entries (pid gone or
# unit inactive: a SIGKILL or reboot skips the trap).  A train gate counts
# only trains ahead of it (room gates already yield to it), plus the oldest
# room waiter if that one is starved.  A starved room gate is the oldest room
# waiter, so nothing counts ahead of it (it outranks trains).
#
# Called in this shell, never as `< <(ahead)`: a stop's SIGTERM
# could land just after the loop forked one.  The trap dequeued us, then the
# orphaned ahead took the lock, didn't find our line, and rejoined it at the
# back, an entry with nobody left to remove it.  In this shell the trap runs
# instead of the rest of ahead, never before it.
ahead() {
    local u p t e seen= keep= head= me_starved=0
    n=0 st=0
    qlock || return
    while read -r u p t e; do
        [ -n "$u" ] || continue
        if [ "$u $p $t${e:+ $e}" = "$ME" ]; then
            seen=1
        elif ! { kill -0 "$p" 2>/dev/null && systemctl --user is-active -q "$u"; }; then
            continue
        elif [ -z "$seen" ] && { [ "$RZ_TRAIN" != 1 ] || [ "$t" = 1 ]; }; then
            n=$((n + 1))
        fi
        # The oldest live room waiter, this one or another.
        if [ "$t" != 1 ] && [ -z "$head" ]; then
            head=1
            if starved "$e"; then
                if [ "$u $p $t${e:+ $e}" = "$ME" ]; then me_starved=1; n=0
                elif [ "$RZ_TRAIN" = 1 ]; then n=$((n + 1)); fi
            fi
        fi
        keep+="$u $p $t${e:+ $e}"$'\n'
    done < "$Q"
    # Lost our line (the file was removed by hand)?  Rejoin at the back.
    [ -n "$seen" ] || keep+="$ME"$'\n'
    printf '%s' "$keep" > "$Q.tmp" && mv -f "$Q.tmp" "$Q"
    qunlock
    st=$me_starved
}
# The gate's own checkout of RZ_SHA (see the header).  untree
# also clears one a killed run left behind: same unit, same path.
#
# The compilers keep a sig per source under ~/.cache/ritz/<compiler>/<its
# path>, so a deleted tree's caches stay behind unless they go with it
# (~20 GB on bangerang).  The tree's own cas.py drops them,
# while it still exists; a checkout that predates forget-tree has none, and
# `cas.py gc` evicts what a killed run leaves.  Output goes to the journal:
# the log ends with the verdict.
untree() {
    if [ -f "$RZ_TREE/projects/ritz/cas.py" ] \
        && grep -q '"forget-tree"' "$RZ_TREE/projects/ritz/cas.py"; then
        python3 "$RZ_TREE/projects/ritz/cas.py" forget-tree "$RZ_TREE" "$RZ_TMPDIR" >&2 \
            || echo "warning: forget-tree $RZ_TREE failed; cas.py gc will evict it" >&2
    fi
    rz_worktree . remove --force "$RZ_TREE" >/dev/null 2>&1
    rm -rf "$RZ_TREE"
    rz_worktree . prune
    # The gate's TMPDIR.  A test may leave a read-only dir, or one with no
    # read/search bit (mode 000) that `chmod -R u+w` can't descend into.
    chmod -R u+rwx "$RZ_TMPDIR" 2>/dev/null
    rm -rf "$RZ_TMPDIR" "$RZ_TREE.peak"
}
# The MiB the gate's TMPDIR holds, kept in $RZ_TREE.peak when it is a new high.
tmp_sample() {
    local now high
    now="$(du -sm "$RZ_TMPDIR" 2>/dev/null | cut -f1)"
    high="$(cat "$RZ_TREE.peak" 2>/dev/null)"
    [ "${now:-0}" -le "${high:--1}" ] || echo "${now:-0}" > "$RZ_TREE.peak"
}
# run-gate's scratch in the worktree it tests (see the header).
# Untracked only: a tracked file of that name is the caller's content.
scratch_clean() {
    [ -n "${RZ_WT:-}" ] && [ -e "$RZ_WT/.gate-log-name" ] || return 0
    git -C "$RZ_WT" ls-files --error-unmatch -- .gate-log-name >/dev/null 2>&1 && return 0
    rm -f "$RZ_WT/.gate-log-name"
}
trap 'dequeue; unmark; untree; scratch_clean' EXIT
# A stop's signal exits between commands, never inside one.
# Untrapped, bash ran the EXIT trap in the middle of a builtin: inside ahead's
# `printf ... > "$Q.tmp"`, dequeue wrote and renamed a clean queue, then the
# shell's exit flushed the interrupted printf's buffer, our own line in it,
# into that same file, now named .gate-queue.  A trapped signal waits for the
# builtin (or the foreground child) to finish; systemd's stop signals the
# whole unit, so the child ends too.
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'exit 129' HUP
# Fail fast if the unit can't write: otherwise the slot loop below spins
# forever and never writes a verdict.  (Seen: an agent sandbox's /tmp is not
# the /tmp systemd units see.)  The unit ends with no EXIT line; --wait -> 98.
{ qlock && echo "$ME" >> "$Q" && qunlock; } 2>/dev/null || exit 97
ahead
pos=$((n + 1))
echo "WAITING for a gate slot, queue position $pos $(date -Is)" >> "$RZ_LOG" || exit 97
while :; do
    ahead
    now_pos=$((n + 1))
    if [ "$now_pos" != "$pos" ]; then
        pos=$now_pos
        echo "WAITING queue position $pos $(date -Is)" >> "$RZ_LOG"
    fi
    if [ "$st" = 1 ]; then
        # Starved (see the header): the merge train waits for us.
        if [ -z "${said_starved:-}" ]; then
            said_starved=1
            echo "STARVED: waited ${RZ_STARVE}s or more; next free slot, ahead of merge trains $(date -Is)" >> "$RZ_LOG"
        fi
        for s in $(slots); do
            exec 9>"$RZ_DIR/.gate-slot-$s"
            if flock -n 9; then
                { date +%s > "$OVR.$$" && mv -f "$OVR.$$" "$OVR"; } 2>/dev/null \
                    || echo "warning: could not stamp $OVR" >> "$RZ_LOG"
                break 2
            fi
        done
    # A starved room gate ahead of us outranks trains for a *general* slot
    # only: it can never take a reserved one, so a train gate
    # takes a free reserved slot at any queue position rather than idle
    # beside it.  A general slot still goes to the first waiter.
    elif [ "$RZ_TRAIN" = 1 ]; then
        for s in $(reserved_slots); do
            exec 9>"$RZ_DIR/.gate-slot-$s"
            if flock -n 9; then break 2; fi
        done
        if [ "$pos" = 1 ]; then
            for s in $(general_slots); do
                exec 9>"$RZ_DIR/.gate-slot-$s"
                if flock -n 9; then break 2; fi
            done
        fi
    # Reservation before marker: the train writes .train-waiting before it
    # removes .train-reserved, so checking in this order never sees neither.
    elif [ "$pos" = 1 ] && train_reserved; then
        if [ -z "${said_res:-}" ]; then
            said_res=1
            echo "WAITING: slot reserved for the merge train since $(date -Is -d "@$(cat "$RES")" 2>/dev/null) $(date -Is)" >> "$RZ_LOG"
        fi
    elif [ "$pos" = 1 ] && ! train_waiting; then
        for s in $(slots); do
            exec 9>"$RZ_DIR/.gate-slot-$s"
            if flock -n 9; then
                # A train gate may have reserved the slot and released it
                # between our check above and this flock: look again.
                train_reserved || break 2
                exec 9>&-
                break
            fi
        done
    fi
    sleep "$RZ_POLL"
done
dequeue
unmark
echo "SLOT=$s START $(date -Is)" >> "$RZ_LOG"
untree
rz_gate_sweep "$(dirname "$RZ_TREE")" ${RZ_TMP_ROOT:+"$RZ_TMP_ROOT"} | sed 's/^/CLEARED /' >> "$RZ_LOG"
rz_worktree . prune
if [ "$RZ_TMPDIR" != "$RZ_DISK_TMP" ]; then
    lacks="$(rz_gate_tmp_lacks "$RZ_TMP_ROOT" "$RZ_TMP_NEED")"
    if [ -n "$lacks" ]; then
        RZ_TMPDIR="$RZ_DISK_TMP"
        printf 'TMPDIR=%s\nTMPDIR_FALLBACK=%s\n' "$RZ_TMPDIR" "$lacks" >> "$RZ_LOG"
    fi
fi
t0=$(date +%s)
if ! { mkdir -p "$(dirname "$RZ_TREE")" \
        && rz_worktree . add -q --detach "$RZ_TREE" "$RZ_SHA" >> "$RZ_LOG" 2>&1; }; then
    echo "SETUP ERROR: could not check out $RZ_SHA into $RZ_TREE" >> "$RZ_LOG"
    rc=2
    tree_now="$RZ_SHA"
else
    echo "TREE=$RZ_TREE checked out in $(( $(date +%s) - t0 )) s" >> "$RZ_LOG"
    tree_now="$(git -C "$RZ_TREE" rev-parse HEAD)"
    # Prove the gate's TMPDIR can run a binary before any step.
    if ! why="$(mkdir -p -m 700 "$RZ_TMPDIR" 2>&1 && "$RZ_PROBE" probe "$RZ_TMPDIR" 2>&1)"; then
        echo "SETUP ERROR: the gate's TMPDIR $RZ_TMPDIR can't run binaries (noexec?); not a test failure: $why" >> "$RZ_LOG"
        rc=2
    # The venv against the commit's requirements.lock.
    elif ! why="$(mapfile -t pins < <(rz_lock_pins "$RZ_TREE/projects/ritz/requirements.lock"); rz_venv_drift "${pins[@]}")"; then
        echo "SETUP ERROR: this host's python3 ($(command -v python3 || echo none)) does not match projects/ritz/requirements.lock; not a test failure: $why.  Fix: python3 -m pip install -r projects/ritz/requirements.lock" >> "$RZ_LOG"
        rc=2
    else
        (exec 9>&-; while tmp_sample; do sleep "$RZ_TMP_POLL"; done) >/dev/null 2>&1 &
        sampler=$!
        (cd "$RZ_TREE" && TMPDIR="$RZ_TMPDIR" bash -c "$RZ_CMD") >> "$RZ_LOG" 2>&1
        rc=$?
        kill "$sampler" 2>/dev/null; wait "$sampler" 2>/dev/null
        tmp_sample
        echo "TMPDIR_PEAK_MIB=$(cat "$RZ_TREE.peak")" >> "$RZ_LOG"
        tree_now="$(git -C "$RZ_TREE" rev-parse HEAD)"
    fi
fi
now="$(git rev-parse HEAD)"
if [ "$now" != "$RZ_SHA" ]; then
    echo "HEAD MOVED during the gate: $RZ_SHA -> $now; result void" >> "$RZ_LOG"
    rc=99
elif [ "$tree_now" != "$RZ_SHA" ]; then
    echo "HEAD MOVED in the gate's checkout: $RZ_SHA -> $tree_now; result void" >> "$RZ_LOG"
    rc=99
fi
# A train gate reserves the slot for the next train before it releases it
# (see the header).  Pass or fail, before the EXIT line, so the
# reservation exists by the time anyone reads the verdict.
if [ "$RZ_TRAIN" = 1 ]; then
    { date +%s > "$RES.$$" && mv -f "$RES.$$" "$RES"; } 2>/dev/null \
        || echo "warning: could not reserve the gate slot ($RES)" >> "$RZ_LOG"
fi
# The identity again, next to the verdict: a live log truncated
# mid-run by an operator session lost its header, and a valid EXIT=0 was
# refused for want of SHA=.  The trailer is authoritative; readers take the
# last occurrence.  END= is the gate's completion time, which the latency
# journal reads as the gate end.  Written on every path that
# writes EXIT=.
printf 'UNIT=%s\nSHA=%s\nEND=%s\n' "$RZ_UNIT" "$RZ_SHA" "$(date +%s)" >> "$RZ_LOG"
echo "EXIT=$rc" >> "$RZ_LOG"
EOF
# By path, never as `bash -c "$INNER"` (see the header).
SCRIPT="${LOG%.log}.unit.sh"
# The lock check's helpers and rz_worktree (host-env.sh) go first: the unit sources nothing.
{ declare -f rz_lock_pins rz_venv_drift rz_worktree unit_occupied rz_gate_sweep rz_gate_tmp_lacks; printf '%s\n' "$INNER"; } > "$SCRIPT"

# The unit's build step (scripts/toolchain-build.sh) resolves the seed from
# these too, so a gate with a mirror builds seeded rather than falling back
# to ritz0.
TOOLCHAIN_ENV=()
if [[ -n "$TOOLCHAIN_PUBLISH_DIR" ]]; then
    TOOLCHAIN_ENV+=(--setenv=RZ_TOOLCHAIN_PUBLISH_DIR="$TOOLCHAIN_PUBLISH_DIR")
fi
if [[ -n "$TOOLCHAIN_URL" ]]; then
    TOOLCHAIN_ENV+=(--setenv=RZ_TOOLCHAIN_URL="$TOOLCHAIN_URL")
fi
if [[ -n "$TOOLCHAIN_CACHE" ]]; then
    TOOLCHAIN_ENV+=(--setenv=RZ_TOOLCHAIN_CACHE="$TOOLCHAIN_CACHE")
fi
# CI seeds from the newest published ritz1, so a commit's ritz1 must compile
# under the one before it.  A host with nothing published would seed from
# ritz0 and never see that broken; toolchain-build.sh seeds it from the
# base's ritz1 instead (base-seed.sh, built once per base and host).  Not for
# a userland diff: ritz1's build closure is the base's, which built.
if [[ -n "$SEED_BASE" ]]; then
    TOOLCHAIN_ENV+=(--setenv=RZ_TOOLCHAIN_SEED_BASE="$SEED_BASE")
fi

systemd-run --user --quiet --unit="$UNIT" --collect --working-directory="$WT" \
    --slice=ritz-gate.slice --property=CPUWeight=100 \
    --setenv=PATH="$PATH" --setenv=HOME="$HOME" \
    --setenv=RZ_LOG="$LOG" --setenv=RZ_SHA="$SHA" --setenv=RZ_CMD="$CMD" \
    --setenv=RZ_SLOTS="$SLOTS" --setenv=RZ_TSLOTS="$TSLOTS" --setenv=RZ_DIR="$GATES" \
    --setenv=RZ_WT="$WT" \
    "${TOOLCHAIN_ENV[@]}" \
    --setenv=RZ_POLL="${RZ_GATE_POLL:-20}" --setenv=RZ_UNIT="$UNIT" \
    --setenv=RZ_TRAIN="${RZ_GATE_TRAIN:-0}" \
    --setenv=RZ_HOLD="${RZ_GATE_TRAIN_HOLD:-600}" \
    --setenv=RZ_TREE="$TREE" \
    --setenv=RZ_DISK_TMP="$DISK_TMP" --setenv=RZ_TMP_ROOT="$TMP_ROOT" \
    --setenv=RZ_TMP_NEED="$TMP_NEED" --setenv=RZ_GATE_RAM="$RZ_GATE_RAM" \
    --setenv=RZ_TMP_POLL="${RZ_GATE_TMP_POLL:-30}" \
    --setenv=RZ_TMPDIR="$GATE_TMP" --setenv=RZ_PROBE="$PROBE" \
    --setenv=RZ_STARVE="${RZ_GATE_STARVE:-2700}" \
    --setenv=RZ_TEST_BUDGET_SCALE="$BUDGET_SCALE" \
    --setenv=RZ_CPU_FACTOR="$CPU_FACTOR" \
    "${JOBS_ENV[@]}" \
    /bin/bash "$SCRIPT"

echo "$LOG"
