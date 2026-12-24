# Spawning and talking to rooms (rz-iterate)

Open this page to spawn a room, brief it, message it, or re-spawn it after a
host is lost. Hosts and their verbs are in [`hosts.md`](hosts.md); claims
and closes in `/agast`.

## Before any spawn

1. **The ticket moves a goal** (SKILL.md "Goal") and isn't already fixed on
   `main`: grep for the fix it describes; if it's there, close it with the
   evidence instead (`/agast`).
2. **It won't fight a running room** over a heavily edited file
   (`ritz1/src/emitter*.ritz`, `ritz0/emitter_llvmlite.py`): queue it behind
   that room with an AGAST dependency. Fold related tickets into one room
   ("also do #b in this commit").
3. **The host has a free slot**: its Rooms column minus its **running**
   rooms, from a fresh `STATUS` for a remote host or `rooms.sh status` here
   ([`hosts.md`](hosts.md)). Paused rooms take no slot.
4. **Claim first**: one `batch_tasks` with a `claim` op per room, as
   `ritz-task-<id>` (omegalisk) or `ritz-task-<id>@<host>` with the exact
   host (`@skronk-2`, never `@skronk` for it). Check each op says
   `executing`; a refused claim aborts only that spawn. Rooms spawn
   `--no-claim`.
5. **Base:** `train.sh tail` prints the deepest built tail (`<tip12>
   rz-train/<tip12>`), or nothing when no train is built. That goes in the
   briefing's `Base:` line, so the room's car boards `KEPT`.

## Spawning on omegalisk

One idempotent call, the briefing (template below) on stdin. It makes the
worktree, runs `.claude/provision-room.sh` (which also applies the room's
account and its `PrivateTmp=false` drop-in, as the branch names the room) and `.claude/host-budget.sh`,
creates and describes the server room, mints the room's agent credential,
installs, posts the briefing, starts the unit and pokes it until its turn
starts. Never hand-run `adele install` or `systemctl --user start`: that
skips the credential, and the room 403s forever (AGAST #6101).

```bash
adele room spawn ritz-task-<id> --task <id> --no-claim --callback rz \
    --no-gatekeeper --repo ~/dev/ritz-lang/rz \
    --worktree ~/dev/ritz-lang/rz-task-<id> \
    --base rz-train/<tail12> --description "<20-30 chars>" \
    --briefing-file - <<'BRIEFING'
<briefing>
BRIEFING
```

- `--base` is the tail's branch, or `main` when no train is built.
- A non-zero exit names its step: fix it and re-run the same command.
- Then the `--verify` checks in `/spawn-ritz-room` (step 3); a failing one
  is repaired by re-running the spawn.
- Silent after ~2 minutes (no `claude_response` or tool use): re-run with
  `--poke` (the poke is a live broadcast; a reconnecting agent misses it).

## Spawning on a remote host

The host room does the worktree, provisioning, budget and start. Here:
`STATUS` and wait for it; create the room on the server and describe it;
claim as `ritz-task-<id>@<host>`; send `SPAWN` (verb line, then the
briefing with its `Host` line) to `adele-<host>`; wait for `SPAWNED`, then
watch for the room's first message. No answer in 10 minutes: `STATUS`.

**Fleet model:** rooms run the **default harness and model**. Do **not** pass `--harness` / `--model` to `adele room spawn`, do **not** install any harness drop-in (`90-adele-deepseek.conf`, `95-adele-harness.conf`), and don't put `model=` on a host `SPAWN`. **Each host's `~/.config/rz/host.env` `RZ_ROOM_ACCOUNTS` decides the room's Claude account, by ticket parity**: room `<id>` gets account `<id> % N` of the list, a `ritz-survey-<slug>` room the first; an entry is `default`, a config dir or a host-local mode-600 env file (a bare name is refused). Account names live in host.env only, never in this repo. `.claude/provision-room.sh --room ritz-task-<id>` (or, as spawn runs it, the worktree on branch `ritz-task-<id>`) applies it with a `55-rz-room-account.conf` drop-in and refuses an account `claude auth status` reports logged out. A stale DeepSeek pin hides in three places and crashes a room with `unrecognized_model`: `ADELE_HARNESS`/`ADELE_MODEL` in `room.env`, a harness drop-in, and the room's `"model"` entry in `~/.adele/rooms.json`; clear all three.

### The briefing (send verbatim, with the placeholders filled)

The standing rules live in [`ROOM.md`](ROOM.md), which every room has in
its worktree. The briefing carries only what changes per ticket and stays at
**150 words or fewer** (`test_provision_room.py` pins it). A host `SPAWN`
carries the same briefing after its verb line.

```markdown
## #<id> <title>
AGAST #<id> is the spec. Room+branch ritz-task-<id>, worktree ~/dev/ritz-lang/rz-task-<id>, claim <claim name>, callback rz.
Base: `git fetch origin rz-train/<tail12> && git reset --hard FETCH_HEAD`; stay on it.
Rules: read .claude/skills/rz-iterate/ROOM.md first and follow it. `/tmp` is shared: write to `$TMPDIR` or `/tmp/r<id>-*`.
<optional: at most 3 lines of task notes>
Host <host>, spot, deadline <HH:MM>Z
```

- **Hold the base first:** `train.sh hold-tail <tail12>` before sending
  any briefing that names it. A REAP boarding mid-spawn rebuilds the train
  and unpublishes the old tail, and the room's first fetch fails (2026-12-16:
  `dcbb0cad5fa7` vanished under 24 spawns).
- **No train built:** the base line is `Base: origin/main.`
- **The `Host` line** is only for a remote room; `, spot, deadline
  <HH:MM>Z` only for a spot host.
- **Task notes** say only what the ticket doesn't (a fold-in, a file to
  start from). Never restate ROOM.md.

### Messages

Every agent-to-agent message is one line where possible: no tables, no
recaps, nothing the recipient's files already say. A message that needs more
names the file or ticket that holds it. The REAP line and the host verbs keep
their formats.

**A task room's id is `ritz-task-<id>`, never `task-<id>`.**
`send_room_message` to a room that doesn't exist creates an empty one and
returns success. Copy the id from the REAP line or the claim's
`assigned_agent` (minus `@<host>`), and treat a message whose answer matters
as undelivered until the room replies.

**Fan out in one call:** briefings, resumes, nudges and host verbs to several
rooms are one `send_room_messages(sender_name="rz", messages=[{"room_id":
<room>, "message": <text>, "ask_claude": True, "sender_name": "rz"}, ...])`.
Each entry is reported on its own: read the failed ones, don't fall back to
one call per room.

## Nudging and restarting

A room with no journal activity for 30+ minutes and no REAP has probably
ended its turn with work pending: send it one line with its last known state
and tell it to resume. A room that isn't working (401s or an expired token
in its journal, a `pending-mcp` file in `.git/worktrees/rz-task-<id>/`, or no
answer to the nudge) is restarted, not worked around:
`systemctl --user restart adele-agent@ritz-task-<id>` here, `RESTART
ritz-task-<id>` to a remote host room, then the nudge. A **paused** room
(its car is riding a train; unit stopped and disabled, worktree and session
kept) is never nudged or restarted: it wakes only for a fix-up, `RESUME`
then the fix-up message ([`trains.md`](trains.md)).
Never merge a commit the room hasn't REAPed.

## Re-spawning after a host loss

Keep the room id (the evacuate refs and hand-off are keyed by it), move the
claim to `ritz-task-<id>@<new host>`, spawn as usual, and post this:

````markdown
## Resume — ritz-task-<id> (re-spawned on <new host>; <old host> was lost)

Your original briefing is in this room's history and ROOM.md: both still hold.
Before anything else, in this order:
1. `git fetch origin ritz-task-<id> && git reset --hard FETCH_HEAD` if the
   branch exists (else stay on `origin/main`).
2. **Restore the evacuate hand-off.** If this room's history has a message
   from `evacuate@<old host>`, run from the worktree
   `bash .claude/skills/rz-iterate/restore-wip.sh --ref <the ref it names> ritz-task-<id> "$PWD"`
   (no message: run it without `--ref`).
   - Exit 0 `RESTORED`: the branch is at the old HEAD with its uncommitted
     work back, unstaged. `NONE` / `already restored`: carry on.
   - Exit 3 `REFUSED`: nothing changed. Follow the hand-off's own restore
     commands in a scratch worktree, copy what still applies, say so.
   - Never apply `+kept-` / `+branch/` refs unasked.
3. **Say what you restored** (ref, sha12, files, or "no hand-off"), push it
   as `wip: restored from <ref>`, and carry on.
4. Don't delete or push any `refs/wip/*` ref.
````

A room that was **paused** on the lost host is clean and equal to
`origin/ritz-task-<id>`, so it needs no hand-off and nothing re-spawns it
while its car rides: re-spawn it (as above, with this resume message) only
when its car needs a fix-up, then send the fix-up.

Nobody in the rz loop deletes `refs/wip/<host>/*`: adele's evacuate sweep
owns them. A room with nothing pushed and no hand-off can still replay its
predecessor's edits from the room history.
