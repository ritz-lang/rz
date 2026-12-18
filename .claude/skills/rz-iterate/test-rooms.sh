#!/usr/bin/env bash
# Tests for rooms.sh: omegalisk's PAUSE / RESUME / STATUS for ritz-task rooms
# and its slot count from running rooms only.
# Run: bash test-rooms.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fails=0
ok()  { echo "ok   - $1"; }
bad() { echo "FAIL - $1"; fails=$((fails + 1)); }
has() { grep -qF -- "$2" <<<"$1" && ok "$3" || { bad "$3"; echo "$1" | sed 's/^/     | /'; }; }
hasnt() { grep -qF -- "$2" <<<"$1" && { bad "$3"; echo "$1" | sed 's/^/     | /'; } || ok "$3"; }
eq()  { [[ "$1" == "$2" ]] && ok "$3" || bad "$3 (got '$1', want '$2')"; }

ROOMS="$HERE/rooms.sh"

# systemctl stub: a unit is active while $ST/<unit>.active exists and enabled
# while $ST/<unit>.enabled exists.  Every call is logged.
ST="$T/units"; mkdir -p "$ST" "$T/bin"
cat > "$T/bin/systemctl" <<'STUB'
#!/usr/bin/env bash
echo "$*" >> "$RZ_TEST_ST/log"
[[ "$1" == --user ]] && shift
verb="$1"; shift
now=0; [[ "${1:-}" == --now ]] && { now=1; shift; }
[[ "${1:-}" == -q ]] && shift
u="$1"
case "$verb" in
    is-active)  [[ -e "$RZ_TEST_ST/$u.active" ]] ;;
    is-enabled) [[ -e "$RZ_TEST_ST/$u.enabled" ]] ;;
    disable)    rm -f "$RZ_TEST_ST/$u.enabled"; ((now)) && rm -f "$RZ_TEST_ST/$u.active"; exit 0 ;;
    enable)     touch "$RZ_TEST_ST/$u.enabled"; ((now)) && touch "$RZ_TEST_ST/$u.active"; exit 0 ;;
    *)          exit 1 ;;
esac
STUB
# adele stub: `adele stop|start <room>` stops or starts the room's unit, as
# the real one does (it keeps the session: history.json).
cat > "$T/bin/adele" <<'STUB'
#!/usr/bin/env bash
echo "adele $*" >> "$RZ_TEST_ST/log"
u="adele-agent@$2.service"
case "$1" in
    stop)  rm -f "$RZ_TEST_ST/$u.active" ;;
    start) touch "$RZ_TEST_ST/$u.active" ;;
    *)     exit 1 ;;
esac
STUB
chmod +x "$T/bin/systemctl" "$T/bin/adele"
# calls <room>: the stop/start/enable/disable calls rooms.sh made for <room>,
# in order, on one line; the log is then emptied.
callv() { grep -E "^(adele (stop|start)|--user (enable|disable))" "$ST/log" | grep -F "$1" \
              | awk '{print ($1=="adele") ? "adele-"$2 : $2}' | tr '\n' ' '; : > "$ST/log"; }
export PATH="$T/bin:$PATH" RZ_TEST_ST="$ST"
export RZ_ROOMS_DIR="$T/rooms" RZ_ROOM_WT_ROOT="$T/wt"
mkdir -p "$RZ_ROOMS_DIR" "$RZ_ROOM_WT_ROOT"
unit() { echo "adele-agent@$1.service"; }
running() { mkdir -p "$RZ_ROOMS_DIR/$1"; touch "$ST/$(unit "$1").active" "$ST/$(unit "$1").enabled"; }
paused()  { mkdir -p "$RZ_ROOMS_DIR/$1"; rm -f "$ST/$(unit "$1").active" "$ST/$(unit "$1").enabled"; }

# A room worktree whose branch is pushed to a bare origin: clean = origin.
git init -q --bare "$T/origin.git"
mkworktree() {   # mkworktree <id>
    local wt="$RZ_ROOM_WT_ROOT/rz-task-$1"
    git init -q -b "ritz-task-$1" "$wt"
    git -C "$wt" -c user.name=t -c user.email=t@t commit -q --allow-empty -m base
    git -C "$wt" remote add origin "$T/origin.git"
    git -C "$wt" push -q origin "HEAD:refs/heads/ritz-task-$1"
}

# --- 1. status: running and paused listed apart; free slots count running ---
running ritz-task-1; running ritz-task-2; paused ritz-task-3; paused ritz-task-4
mkdir -p "$RZ_ROOMS_DIR/adele-other"; touch "$ST/$(unit adele-other).active"
out="$(bash "$ROOMS" status --slots 2)"; rc=$?
eq "$rc" 0 "status exits 0"
has "$out" "RUNNING ritz-task-1" "running room listed"
has "$out" "PAUSED ritz-task-3" "paused room listed"
has "$out" "PAUSED ritz-task-4" "second paused room listed"
hasnt "$out" "adele-other" "non ritz-task rooms are not ours"
eq "$(tail -1 <<<"$out")" "SLOTS running=2 paused=2 slots=2 free=0" "two running fill two slots; paused ones count for nothing"

paused ritz-task-2
out="$(bash "$ROOMS" status --slots 2)"
eq "$(tail -1 <<<"$out")" "SLOTS running=1 paused=3 slots=2 free=1" "pausing a room frees its slot"

# A failed-but-enabled unit is not paused: it still holds its slot (restart it).
mkdir -p "$RZ_ROOMS_DIR/ritz-task-5"; touch "$ST/$(unit ritz-task-5).enabled"
out="$(bash "$ROOMS" status --slots 2)"
has "$out" "DOWN ritz-task-5" "an enabled unit that is not running is DOWN, not paused"
eq "$(tail -1 <<<"$out")" "SLOTS running=2 paused=3 slots=2 free=0" "a DOWN room still holds its slot"
rm -rf "$RZ_ROOMS_DIR/ritz-task-5" "$ST/$(unit ritz-task-5).enabled"

# --- 2. resume: may go over the slot count ---------------------------------
running ritz-task-2
: > "$ST/log"
out="$(bash "$ROOMS" resume ritz-task-3 2>&1)"; rc=$?
eq "$(callv ritz-task-3)" "enable adele-start " "resume enables the unit, then adele start (#6778 brings adele room resume)"
eq "$rc" 0 "resume exits 0 even with every slot full"
eq "$out" "RESUMED ritz-task-3" "resume answers RESUMED"
[[ -e "$ST/$(unit ritz-task-3).active" && -e "$ST/$(unit ritz-task-3).enabled" ]] \
    && ok "resume enables and starts the unit" || bad "resume enables and starts the unit"
out="$(bash "$ROOMS" status --slots 2)"
eq "$(tail -1 <<<"$out")" "SLOTS running=3 paused=1 slots=2 free=0" "over the cap: free is 0, never negative"

# --- 3. pause: a clean room whose HEAD is pushed ---------------------------
mkworktree 6; running ritz-task-6
: > "$ST/log"
out="$(bash "$ROOMS" pause ritz-task-6 2>&1)"; rc=$?
eq "$(callv ritz-task-6)" "adele-stop disable " "pause is adele stop, then disable (#6778 brings adele room pause)"
eq "$rc" 0 "pause of a clean, pushed room exits 0"
eq "$out" "PAUSED ritz-task-6" "pause answers PAUSED"
[[ ! -e "$ST/$(unit ritz-task-6).active" && ! -e "$ST/$(unit ritz-task-6).enabled" ]] \
    && ok "pause stops and disables the unit" || bad "pause stops and disables the unit"
[[ -d "$RZ_ROOM_WT_ROOT/rz-task-6" && -d "$RZ_ROOMS_DIR/ritz-task-6" ]] \
    && ok "pause keeps the worktree and room config" || bad "pause keeps the worktree and room config"
out="$(bash "$ROOMS" pause ritz-task-6 2>&1)"; rc=$?
eq "$rc" 0 "pausing a paused room is a no-op success"
eq "$out" "PAUSED ritz-task-6" "pausing a paused room still answers PAUSED"

# --- 4. pause refusals: nothing is stopped ---------------------------------
mkworktree 7; running ritz-task-7
echo x > "$RZ_ROOM_WT_ROOT/rz-task-7/dirty"
out="$(bash "$ROOMS" pause ritz-task-7 2>&1)"; rc=$?
eq "$rc" 3 "a dirty worktree refuses with 3"
has "$out" "PAUSE-REFUSED ritz-task-7" "dirty worktree: PAUSE-REFUSED"
has "$out" "uncommitted" "dirty worktree: says why"
[[ -e "$ST/$(unit ritz-task-7).active" ]] && ok "refused pause leaves the unit running" \
    || bad "refused pause leaves the unit running"
rm -f "$RZ_ROOM_WT_ROOT/rz-task-7/dirty"
git -C "$RZ_ROOM_WT_ROOT/rz-task-7" -c user.name=t -c user.email=t@t commit -q --allow-empty -m unpushed
out="$(bash "$ROOMS" pause ritz-task-7 2>&1)"; rc=$?
eq "$rc" 3 "an unpushed HEAD refuses with 3"
has "$out" "not origin/ritz-task-7" "unpushed HEAD: says why"
running ritz-task-8
out="$(bash "$ROOMS" pause ritz-task-8 2>&1)"; rc=$?
eq "$rc" 3 "a room with no worktree refuses with 3"
has "$out" "no worktree" "missing worktree: says why"

# --- 5. only ritz-task rooms, only known ones ------------------------------
for verb in pause resume; do
    out="$(bash "$ROOMS" "$verb" adele-other 2>&1)"; rc=$?
    eq "$rc" 2 "$verb refuses a room that isn't ritz-task-*"
done
[[ -e "$ST/$(unit adele-other).active" ]] && ok "someone else's room is untouched" \
    || bad "someone else's room is untouched"
out="$(bash "$ROOMS" resume ritz-task-99 2>&1)"; rc=$?
eq "$rc" 2 "resume refuses a room with no config"
out="$(bash "$ROOMS" bogus 2>&1)"; rc=$?
eq "$rc" 2 "an unknown verb exits 2"
out="$(bash "$ROOMS" status --slots x 2>&1)"; rc=$?
eq "$rc" 2 "--slots must be a whole number"

echo
if ((fails)); then echo "$fails FAILED"; exit 1; fi
echo "all passed"
