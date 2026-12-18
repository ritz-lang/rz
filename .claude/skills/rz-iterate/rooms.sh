#!/usr/bin/env bash
#
# omegalisk's host verbs for ritz-task rooms: what a remote host room answers
# to PAUSE, RESUME and STATUS (hosts.md, "Host room verbs"), done here.
#
#   rooms.sh status [--slots <n>]   one line per ritz-task room, then
#                                   SLOTS running=<r> paused=<p> slots=<n> free=<f>
#                                   (default --slots 2: hosts.md's Rooms column)
#   rooms.sh pause <room>           `adele stop` and disable the room's unit,
#                                   keeping its worktree, branch, config and
#                                   session (history.json): PAUSED <room>.
#                                   Pause only an idle room (its turn ended)
#   rooms.sh resume <room>          enable the unit and `adele start` it:
#                                   RESUMED <room>
# open #6778: `adele room pause/resume` will replace those two pairs.
# Never `adele room gc --apply` while a room is paused: it deletes paused
# rooms.
#
# A room's state comes from its unit, never from a list kept on the side:
#   RUNNING  active
#   PAUSED   inactive and disabled (what `pause` leaves)
#   DOWN     inactive but enabled: broken, restart it (spawn.md)
# Free slots count RUNNING and DOWN rooms only, so a paused room never blocks
# a spawn.  `resume` ignores the slot count: a resume is a fix-up, and short.
#
# `pause` refuses (exit 3, PAUSE-REFUSED <room>: <why>, unit untouched) unless
# the room's worktree is clean and its HEAD is origin/ritz-task-<id>: a
# paused room holds nothing that isn't on origin, so losing the host loses
# nothing.  Exit 2: usage, or a room that isn't a known ritz-task room.
#
# Environment (tests): RZ_ROOMS_DIR (default ~/.config/adele/rooms),
# RZ_ROOM_WT_ROOT (default ~/dev/ritz-lang).
set -uo pipefail

ROOMS_DIR="${RZ_ROOMS_DIR:-$HOME/.config/adele/rooms}"
WT_ROOT="${RZ_ROOM_WT_ROOT:-$HOME/dev/ritz-lang}"

die() { echo "rooms.sh: $*" >&2; exit 2; }
unit() { echo "adele-agent@$1.service"; }

# state <room>: RUNNING, PAUSED or DOWN.
state() {
    if systemctl --user is-active -q "$(unit "$1")"; then echo RUNNING
    elif systemctl --user is-enabled -q "$(unit "$1")"; then echo DOWN
    else echo PAUSED
    fi
}

# known <room>: a ritz-task room with a config dir here, else exit 2.
known() {
    [[ "$1" =~ ^ritz-task-[0-9]+$ ]] || die "not a ritz-task room: '$1'"
    [[ -d "$ROOMS_DIR/$1" ]] || die "no such room here: $1"
}

cmd_status() {
    local slots=2 room st running=0 paused=0 free
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --slots) [[ "${2:-}" =~ ^[0-9]+$ ]] || die "--slots needs a whole number"; slots="$2"; shift 2 ;;
            *) die "status: unknown argument '$1'" ;;
        esac
    done
    for dir in "$ROOMS_DIR"/ritz-task-*; do
        [[ -d "$dir" ]] || continue
        room="${dir##*/}"
        [[ "$room" =~ ^ritz-task-[0-9]+$ ]] || continue
        st="$(state "$room")"
        echo "$st $room"
        if [[ $st == PAUSED ]]; then paused=$((paused + 1)); else running=$((running + 1)); fi
    done
    free=$((slots - running)); ((free < 0)) && free=0
    echo "SLOTS running=$running paused=$paused slots=$slots free=$free"
}

cmd_pause() {
    local room="$1" wt head origin
    known "$room"
    if [[ "$(state "$room")" != PAUSED ]]; then
        wt="$WT_ROOT/rz-task-${room#ritz-task-}"
        refuse() { echo "PAUSE-REFUSED $room: $*"; exit 3; }
        git -C "$wt" rev-parse -q --verify HEAD >/dev/null 2>&1 || refuse "no worktree at $wt"
        [[ -z "$(git -C "$wt" status --porcelain)" ]] || refuse "uncommitted changes in $wt"
        git -C "$wt" fetch -q origin "$room" 2>/dev/null || refuse "origin has no branch $room"
        head="$(git -C "$wt" rev-parse HEAD)"
        origin="$(git -C "$wt" rev-parse FETCH_HEAD)"
        [[ "$head" == "$origin" ]] || refuse "HEAD ${head:0:12} is not origin/$room ${origin:0:12}"
        adele stop "$room" >/dev/null 2>&1 || refuse "adele stop failed"
        systemctl --user disable "$(unit "$room")" >/dev/null 2>&1 \
            || refuse "stopped, but systemctl disable failed: still enabled"
    fi
    echo "PAUSED $room"
}

cmd_resume() {
    local room="$1"
    known "$room"
    systemctl --user enable "$(unit "$room")" >/dev/null 2>&1 \
        || { echo "RESUME-FAILED $room: systemctl enable failed"; exit 1; }
    adele start "$room" >/dev/null 2>&1 \
        || { echo "RESUME-FAILED $room: adele start failed"; exit 1; }
    echo "RESUMED $room"
}

case "${1:-}" in
    status) shift; cmd_status "$@" ;;
    pause|resume)
        [[ $# -eq 2 ]] || die "usage: rooms.sh $1 <room>"
        "cmd_$1" "$2" ;;
    *) die "usage: rooms.sh status [--slots <n>] | pause <room> | resume <room>" ;;
esac
