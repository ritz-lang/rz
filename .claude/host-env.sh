# shellcheck shell=bash
#
# Per-host settings for the ritz room budget and the gate.
# Sourced by .claude/host-budget.sh and .claude/skills/rz-iterate/run-gate.sh.
#
#   File: ~/.config/rz/host.env       (override: RZ_HOST_ENV, for tests)
#
#   RZ_ROOMS_MEMORY_HIGH=28G   ritz-rooms.slice MemoryHigh, all rooms together
#   RZ_ROOMS_MEMORY_MAX=32G    ritz-rooms.slice MemoryMax,  all rooms together
#   RZ_ROOM_MEMORY_HIGH=8G     one room's MemoryHigh (default 3500M); High
#   RZ_ROOM_MEMORY_MAX=10G     must be <= Max.  The slice above still caps
#                              every room, so a Max above the slice is clamped,
#                              not an error.  The per-room drop-in
#                              host-budget.sh writes takes these; --room-memory
#                              still overrides one room.
#   RZ_GATE_SLOTS=2            gates run-gate.sh lets run at once on this host
#   RZ_TRAIN_SLOTS=1           of those, how many only merge-train gates may
#                              take (default 0).  Room gates get
#                              the rest; train gates may use any free slot.
#                              Must be below RZ_GATE_SLOTS
#   RZ_TEST_BUDGET_SCALE=1.5   the gate's ritz0 suite budget (check_test_budget.py)
#                              times this, for a host slower than its calibration
#                              shows.  run-gate.sh passes it
#                              to the gate; main.yml hands it to the budget check
#                              alone, never to pytest
#   RZ_CPU_FACTOR=1.67         this host's CPU factor for that budget, fixed.
#                              Unset: cpu_calibrate.py measures
#                              it for a few seconds before each suite, which a
#                              busy box misreads (skronk: 1.054 for ~1.67).
#                              Measure it once, idle: cpu_calibrate.py --runs 5
#   RZ_GATE_JOBS=24            the gate's parallelism: run-gate.sh
#                              hands it to the gate as RZ_GATE_JOBS and as
#                              RITZ1_JOBS, PYTEST_J, RATCHETS_J and
#                              REGRESSION_JOBS, so every -j in it follows: the
#                              ritz1 builds, the pytest suites, rz build/test,
#                              the regression corpus and matrix, the builder
#                              image's bootstrap.  Unset: each keeps its own
#                              default (mostly 8).  A whole number >= 1; per
#                              gate, so RZ_GATE_SLOTS gates may run N each
#   RZ_GATE_TMP_ROOT=/tmp      a tmpfs for the gate's TMPDIR, on a host whose
#                              disk is too slow for its boots.  run-gate.sh
#                              checks the space and RAM and keeps to the disk
#                              without them.  Unset: beside the checkout.  Not
#                              where /tmp is noexec
#   RZ_TRAIN_DEPTH=6           trains the coordinator may queue in flight
#                              (train.sh).  A whole number >= 1.
#   RZ_TRAIN_HOSTS="a b c"     hosts `train.sh gate --next` may start a
#                              speculative train gate on, in order.  A
#                              space-separated host list; no skronk*
#                              by default, as those boxes are ephemeral.
#   RZ_GATE_SHARD_HOSTS="a b"  other hosts a train gate here shards its
#                              ci-local jobs to (run-gate.sh,
#                              tools/shard_gate.py).  A space-separated host
#                              list; unset: the gate runs on this host only.
#   RZ_ROOM_ACCOUNTS=default /a/config/dir
#                              the Claude accounts this host's rooms take turns
#                              on: room <id> gets account <id> % N.  Each is
#                              `default` (~/.claude), a config
#                              dir, or a host-local env file of
#                              CLAUDE_CODE_OAUTH_TOKEN=/CLAUDE_CONFIG_DIR=
#                              lines; absolute paths.  Unset: adele.env decides
#                              for every room.  .claude/room-account.sh applies
#                              it.  The one key that may be "double-quoted".
#
# Every key is optional; a missing key (or no file at all) keeps the script's
# default, which is sized for omegalisk's 15.6 GiB VM (7G / 8G / 1).  Only
# hosts with more memory need the budget keys: huburght (47 GB, 6 rooms) is
# the one.  The coordinator's train keys (RZ_TRAIN_DEPTH, RZ_TRAIN_HOSTS)
# default in train.sh and live on the host that runs it (omegalisk).
# The values are per host because rooms and gates share one machine's RAM
# and cores: they live outside the repo, next to the machine they describe.
#
# The file is PARSED, never sourced: KEY=VALUE lines, '#' comments and blank
# lines only, no quotes, no expansion.  An unknown key or a malformed value is
# an error, not a silent default: a typo'd key would otherwise leave a big
# host quietly running at omegalisk's numbers.

RZ_HOST_ENV_FILE="${RZ_HOST_ENV:-${XDG_CONFIG_HOME:-$HOME/.config}/rz/host.env}"

# rz_host_env_load: fill the associative array HOST_ENV from the file.
# Returns 1 with a message on stderr if the file is malformed.
declare -A HOST_ENV=()
rz_host_env_load() {
    HOST_ENV=()
    [[ -e "$RZ_HOST_ENV_FILE" ]] || return 0
    local line key val n=0
    while IFS= read -r line || [[ -n "$line" ]]; do
        n=$((n + 1))
        # Trim surrounding whitespace; skip blanks and comments.
        line="${line#"${line%%[![:space:]]*}"}"
        line="${line%"${line##*[![:space:]]}"}"
        [[ -z "$line" || "$line" == \#* ]] && continue
        if [[ ! "$line" =~ ^([A-Z_]+)=(.*)$ ]]; then
            echo "error: $RZ_HOST_ENV_FILE:$n: expected KEY=VALUE: '$line'" >&2
            return 1
        fi
        key="${BASH_REMATCH[1]}"
        val="${BASH_REMATCH[2]}"
        # A list key as the ticket writes it, RZ_ROOM_ACCOUNTS="a b": drop
        # one pair of surrounding double quotes.  Nothing else is unquoted.
        if [[ "$key" == RZ_ROOM_ACCOUNTS && "$val" =~ ^\"(.*)\"$ ]]; then
            val="${BASH_REMATCH[1]}"
        fi
        case "$key" in
            RZ_ROOMS_MEMORY_HIGH | RZ_ROOMS_MEMORY_MAX | RZ_ROOM_MEMORY_HIGH | RZ_ROOM_MEMORY_MAX)
                [[ "$val" =~ ^[1-9][0-9]*[KMG]?$ ]] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be a size like 28G: '$val'" >&2
                    return 1
                }
                ;;
            RZ_GATE_SLOTS)
                [[ "$val" =~ ^[1-9][0-9]*$ ]] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be a whole number >= 1: '$val'" >&2
                    return 1
                }
                ;;
            RZ_TRAIN_SLOTS)
                [[ "$val" =~ ^(0|[1-9][0-9]*)$ ]] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be a whole number >= 0: '$val'" >&2
                    return 1
                }
                ;;
            RZ_TEST_BUDGET_SCALE | RZ_CPU_FACTOR)
                rz_budget_scale_ok "$val" || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be a number > 0 like 1.5: '$val'" >&2
                    return 1
                }
                ;;
            RZ_TRAIN_DEPTH | RZ_GATE_JOBS | RZ_GATE_CASE_TIMEOUT_MS)
                # RZ_GATE_CASE_TIMEOUT_MS lifts `rz test`'s per-test wall bound
                # for a loaded gate; run-gate.sh already reads it.
                [[ "$val" =~ ^[1-9][0-9]*$ ]] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be a whole number >= 1: '$val'" >&2
                    return 1
                }
                ;;
            RZ_TRAIN_HOSTS | RZ_GATE_SHARD_HOSTS)
                [[ "$val" =~ ^[A-Za-z0-9._-]+([[:space:]]+[A-Za-z0-9._-]+)*$ ]] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be a space-separated host list: '$val'" >&2
                    return 1
                }
                ;;
            RZ_GATE_TMP_ROOT)
                [[ "$val" =~ ^/[^[:space:]\"\']*$ ]] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be an absolute path: '$val'" >&2
                    return 1
                }
                ;;
            RZ_ROOM_ACCOUNTS)
                [[ "$val" =~ ^(default|/[^[:space:]\"\']*)([[:space:]]+(default|/[^[:space:]\"\']*))*$ ]] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be a space-separated list of" \
                        "\`default\` and absolute paths: '$val'" >&2
                    return 1
                }
                ;;
            RZ_TOOLCHAIN_PUBLISH_DIR)
                # A directory holding toolchain-<key>.{tar.gz,json}.  The
                # gate fetches a published compiler build from it instead of
                # running the bootstrap.
                [ -n "$val" ] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must be a directory path" >&2
                    return 1
                }
                ;;
            RZ_TOOLCHAIN_URL)
                # A descriptor template with {key}, e.g.
                # https://host/rz-toolchain/toolchain-{key}.json.
                [[ "$val" == *"{key}"* ]] || {
                    echo "error: $RZ_HOST_ENV_FILE:$n: $key must contain {key}: '$val'" >&2
                    return 1
                }
                ;;
            *)
                echo "error: $RZ_HOST_ENV_FILE:$n: unknown key $key" \
                    "(known: RZ_ROOMS_MEMORY_HIGH RZ_ROOMS_MEMORY_MAX" \
                    "RZ_ROOM_MEMORY_HIGH RZ_ROOM_MEMORY_MAX RZ_GATE_SLOTS" \
                    "RZ_TRAIN_SLOTS RZ_TEST_BUDGET_SCALE RZ_CPU_FACTOR RZ_GATE_JOBS" \
                    "RZ_GATE_CASE_TIMEOUT_MS RZ_TRAIN_DEPTH RZ_TRAIN_HOSTS RZ_GATE_SHARD_HOSTS" \
                    "RZ_ROOM_ACCOUNTS RZ_GATE_TMP_ROOT" \
                    "RZ_TOOLCHAIN_PUBLISH_DIR RZ_TOOLCHAIN_URL)" >&2
                return 1
                ;;
        esac
        HOST_ENV[$key]="$val"
    done < "$RZ_HOST_ENV_FILE"
}

# rz_budget_scale_ok <v>: is <v> a plain decimal > 0 (1, 1.5, 0.75)?  Exponents,
# signs and inf/nan are refused: Python's float() would take them.  Checks
# RZ_TEST_BUDGET_SCALE and RZ_CPU_FACTOR alike.
rz_budget_scale_ok() {
    [[ "$1" =~ ^[0-9]+(\.[0-9]+)?$ && "$1" =~ [1-9] ]]
}

# rz_size_bytes 28G -> 30064771072 (K/M/G are powers of 1024, as in systemd).
rz_size_bytes() {
    local v="$1" mult=1
    case "$v" in
        *K) mult=1024 ;;
        *M) mult=$((1024 ** 2)) ;;
        *G) mult=$((1024 ** 3)) ;;
    esac
    echo $(("${v%[KMG]}" * mult))
}

# rz_venv_path <path>: <path> with the gate's venv bin dirs in front, as on a
# host's own PATH: ~/dev/.venv (most hosts) first, then ~/dev/nevelis/.venv
# (omegalisk), each only if present.  For a PATH that has no venv on it: a
# hook's clean environment (provision-room.sh) or a remote login shell, whose
# /etc/profile resets PATH (train.sh's remote gate; train.sh sends this function's text to the host with `declare -f`, so keep
# it self-contained).
rz_venv_path() {
    local p="$1" v
    for v in "$HOME/dev/nevelis/.venv/bin" "$HOME/dev/.venv/bin"; do
        if [[ -d "$v" ]]; then p="$v:$p"; fi
    done
    echo "$p"
}

# rz_worktree <repo> <args...>: `git -C <repo> worktree <args>` under the
# repository's lock, <git common dir>/rz-worktree.lock, which every scripted
# worktree add, remove and prune takes (shard_gate.py's WORKTREE_LOCK): git
# makes `.git/worktrees` for a repo's first worktree and deletes it with the
# last, so an unlocked remove can delete it under another's add.  Self-
# contained: train.sh sends it to a host with `declare -f`.
rz_worktree() {
    local repo="$1"; shift
    flock "$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)/rz-worktree.lock" \
        git -C "$repo" worktree "$@"
}

# rz_gate_slots: print "<slots> <train slots>" for this host: RZ_GATE_SLOTS and
# RZ_TRAIN_SLOTS from the environment, else host.env, else 1 and 0.  Returns 2 with a message if host.env is malformed, a value is not a
# whole number, or the train slots would leave room gates none.  Reads
# host.env itself (RZ_HOST_ENV, as above), so train.sh can send it to another
# host with `declare -f` (with rz_host_env_load and rz_budget_scale_ok).
rz_gate_slots() {
    local RZ_HOST_ENV_FILE="${RZ_HOST_ENV:-${XDG_CONFIG_HOME:-$HOME/.config}/rz/host.env}"
    local -A HOST_ENV=()
    rz_host_env_load || return 2
    local s="${RZ_GATE_SLOTS:-${HOST_ENV[RZ_GATE_SLOTS]:-1}}" t="${RZ_TRAIN_SLOTS:-${HOST_ENV[RZ_TRAIN_SLOTS]:-0}}"
    if [[ ! "$s" =~ ^[1-9][0-9]*$ ]]; then
        echo "error: RZ_GATE_SLOTS must be a whole number >= 1: '$s'" >&2; return 2
    fi
    if [[ ! "$t" =~ ^(0|[1-9][0-9]*)$ ]]; then
        echo "error: RZ_TRAIN_SLOTS must be a whole number >= 0: '$t'" >&2; return 2
    fi
    if (( t >= s )); then
        echo "error: RZ_TRAIN_SLOTS ($t) must be below RZ_GATE_SLOTS ($s): room gates would get no slot" >&2
        return 2
    fi
    echo "$s $t"
}

# rz_train_free [<gate dir>]: how many more train gates this host can start
# now (train.sh pick_train_host): the gate slots no gate holds
# (a train gate may take any slot: its reserved ones and free general ones),
# minus the live train gates already queued for one (.gate-queue lines with
# train=1 and a live pid; run-gate.sh).  0 on a malformed host.env.  The
# gate dir defaults to run-gate.sh's.  Self-contained, as rz_gate_slots.
rz_train_free() {
    local dir="${1:-${RZ_GATE_DIR:-$HOME/dev/ritz-lang/gate-logs}}" st s i free=0 waiting=0 u p tr rest
    st="$(rz_gate_slots)" || { echo 0; return 0; }
    read -r s _ <<<"$st"
    for ((i = 0; i < s; i++)); do
        # A lock nobody holds is a free slot; ours is dropped as the subshell
        # exits.  No gate dir yet: nothing has ever run, every slot is free.
        if [[ ! -d "$dir" ]] || (exec 9>>"$dir/.gate-slot-$i" && flock -n 9) 2>/dev/null; then
            free=$((free + 1))
        fi
    done
    if [[ -f "$dir/.gate-queue" ]]; then
        while read -r u p tr rest; do
            [[ "$tr" == 1 ]] && kill -0 "$p" 2>/dev/null && waiting=$((waiting + 1))
        done < "$dir/.gate-queue"
    fi
    echo $((free > waiting ? free - waiting : 0))
}

# rz_lock_pins <requirements.lock | ->: its `name==version` pins, one per line,
# comments, blanks and markers dropped.  Nothing (and success) for a file that
# does not exist: a commit from before the lock pins nothing.
rz_lock_pins() {
    [[ "$1" == - || -f "$1" ]] || return 0
    sed -e 's/#.*//' -e 's/;.*//' -e 's/[[:space:]]//g' "$1" | grep '==' || true
}

# rz_venv_drift <name==version>...: does the python3 on PATH have exactly
# these pins installed?  Exit 0 if so, else 1 with one line on
# stdout naming every pin it misses, e.g. "llvmlite==0.50.0 (installed
# 0.49.0) shellcheck-py==0.11.0.1 (not installed)", so the host can be fixed
# with one `pip install -r projects/ritz/requirements.lock`.  Names compare as PEP 503
# says (shellcheck_py is shellcheck-py); versions compare as strings, as the
# lock's are what pip installs.  A python3 that can't run says so (exit 1).
# Only the pins: tools/python_deps.py reports the rest of the closure.
# No pins: exit 0 without starting python.  Self-contained: train.sh sends it
# to the gate hosts with `declare -f`.
rz_venv_drift() {
    [[ $# -gt 0 ]] || return 0
    local out rc=0
    out="$(python3 -c '
import importlib.metadata as md, re, sys
norm = lambda s: re.sub(r"[-_.]+", "-", s).lower()
have = {}
for d in md.distributions():
    n = d.metadata["Name"]
    if n:
        have.setdefault(norm(n), d.version)
bad = []
for pin in sys.argv[1:]:
    name, _, want = pin.partition("==")
    got = have.get(norm(name))
    if got is None:
        bad.append("%s (not installed)" % pin)
    elif got != want:
        bad.append("%s (installed %s)" % (pin, got))
print(" ".join(bad))
sys.exit(1 if bad else 0)
' "$@" 2>&1)" || rc=$?
    if [[ $rc -ne 0 && -z "$out" ]]; then
        out="python3 ($(command -v python3 || echo none)) did not run (exit $rc)"
    fi
    [[ -z "$out" ]] || echo "$out"
    return $(( rc == 0 ? 0 : 1 ))
}
