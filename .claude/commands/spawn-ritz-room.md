Spawn a new Adele agent room for parallel ritz development tasks.

**Usage:** `/spawn-ritz-room <task-id>`

Arguments: $ARGUMENTS

## The parent room is `rz`

Every `room_id` below that refers to the parent is literally **`rz`**.

**It is NOT `ritz-lang`.** That is the name of the *directory* the monorepo sits
in (`~/dev/ritz-lang/rz`), and it reads like a plausible room name, which is
exactly why it gets used by mistake. A callback addressed to `ritz-lang` goes to
a room the parent is not listening in — the child reports done, the parent never
hears it, and the branch sits unreaped with no error anywhere.

```
room id      rz                     ← what send_room_message / scratchpad take
worktree     ~/dev/ritz-lang/rz     ← a filesystem path, unrelated
child room   ritz-task-<id>
child tree   ~/dev/ritz-lang/rz-task-<id>
```

Do not infer the room id from a path. If unsure, `mcp__adele-context__list_conversations`
names it.

## What to do

Parse the arguments:
- First token: **task-id** (required) — AGAST task ID (e.g., `69`). Room name will be `ritz-task-<id>`.

## Prerequisites

**CRITICAL: Commit all changes before spawning.** The worktree branches from
`--base` (a train tail or `main`), not from the working directory: anything
not on that branch will NOT be in the worktree.

```bash
# Check for uncommitted changes FIRST
git status
# If dirty: commit or stash before proceeding
```

Also: `git fetch origin && git rebase origin/main` to ensure we're on latest.

## Process

The local spawn is **one `adele room spawn` call**. Never hand-run its steps
(`git worktree add`, the hooks, `adele install`, `systemctl --user start`):
spawn also mints the room's agent credential into `room.env` (AGAST #3868),
and a room started without it crash-loops on `server rejected WebSocket
connection: HTTP 403` (AGAST #6101).

1. **Fetch and claim the AGAST task** before creating anything, so a claim
   conflict aborts the spawn (see `/agast`, "Who owns a ticket"). One
   spawn is `claim_task(task_id=<id>, agent_name="ritz-task-<id>")`; a batch
   of spawns is **one** call, and every op's reply must say `executing`:
   ```
   batch_tasks(ops=[
       {"op": "claim", "task_id": <id>, "agent_name": "ritz-task-<id>"},
       ...
   ])
   ```
   A refused op aborts only that spawn; report it. Spawn then runs
   `--no-claim`.

2. **Spawn**, the briefing on stdin (the short template in
   `.claude/skills/rz-iterate/spawn.md`, "### The briefing", at most 150
   words; the standing rules are in `.claude/skills/rz-iterate/ROOM.md`,
   which the room reads from its own worktree, so don't paste them):
   ```bash
   adele room spawn ritz-task-<id> --task <id> --no-claim --callback rz \
       --no-gatekeeper --repo ~/dev/ritz-lang/rz \
       --worktree ~/dev/ritz-lang/rz-task-<id> \
       --base rz-train/<tail12> --description "<20-60 chars>" \
       --briefing-file - <<'BRIEFING'
   <briefing>
   BRIEFING
   ```
   `--base` names a branch: `rz-train/<tail12>` from `train.sh tail`, or
   `main` when no train is built. No `--model` or `--harness`
   (`spawn.md`, "Fleet model").

   In order, spawn makes the worktree on branch `ritz-task-<id>`, runs
   `.claude/provision-room.sh <worktree>` (the branch names the room, so it
   also installs the room's `RZ_ROOM_ACCOUNTS` account drop-in) and
   `.claude/host-budget.sh ritz-task-<id>`, creates the server room with its
   description, mints the agent credential, runs `adele install`, posts the
   briefing (`ask_claude`, before the agent boots), starts the unit, and
   pokes it until its turn starts. A non-zero exit names the failed step;
   fix that and **re-run the same command**: every step is idempotent and
   skips what is done.

   **The worktree is not named for the room.** It is `rz-task-<id>`, not
   spawn's default `rz-ritz-task-<id>`, so teardown's `room rm` refuses with
   `workspace_not_ours` unless it is given `--repo ~/dev/ritz-lang/rz`, as
   is the guarded dry run (seen on bangerang, starbux and huburght,
   2026-11-22).

3. **Verify** the room is running, **can write**, and is on its account
   and budget:
   ```bash
   .claude/provision-room.sh --verify --room ritz-task-<id> ~/dev/ritz-lang/rz-task-<id>
   .claude/host-budget.sh --verify ritz-task-<id>
   .claude/room-account.sh --verify ritz-task-<id>
   systemctl --user show -p Slice adele-agent@ritz-task-<id>   # Slice=ritz-rooms.slice
   adele room credential ritz-task-<id>   # "already has an agent credential"
   ```
   Any failure: re-run step 2's command, which repairs it and restarts the
   unit if it minted a credential. `adele status` reports `active` for a room
   stalled on an approval nobody will answer, as it did for `ritz-task-1373`;
   it is no substitute.

   **Why provisioning matters.** A brand-new worktree is a path Claude Code
   has never seen, so it is an **untrusted workspace**, and Claude Code
   *silently ignores every `permissions.allow` entry* in an untrusted
   workspace. Nothing then shadows adele's `can_use_tool` callback, which
   classifies `Write` as DESTRUCTIVE and blocks on a WebSocket approval from
   a human. **There is no human in a spawned room.** It waits the full
   1800 s and the write is denied:

   ```
   21:35:53  ⚠️ DESTRUCTIVE tool requires approval: Write — /tmp/migrate_amp.py
   22:05:53  ⏰ approval timed out after 1800.0s → deny
   ```

   That is 30 minutes of wall clock, from `ritz-task-1373`, for one file.
   See AGAST **#1378** and the header of `provision-room.sh`.
   `.claude/room-account.sh ritz-task-<id>` says which Claude account a room
   runs on (`RZ_ROOM_ACCOUNTS` in the host's `host.env`, by ticket parity,
   AGAST #4699), and never prints its token.

   **Why the budget matters.** `host-budget.sh` moves the whole room
   (agent, shells, `make`, `pytest`) into `ritz-rooms.slice`: CPUWeight=20,
   MemoryHigh=3.5G / MemoryMax=5G per room, 8G for all rooms together. The
   gate runs in `ritz-gate.slice` at CPUWeight=100 (`run-gate.sh`). Gate
   wall time doubled in a week (21 → 44–54 min) from room builds running
   unthrottled next to it (AGAST **#1811**).

4. **The AGAST task is already claimed** (step 1). Don't claim it again.

A message to several rooms after their spawn (a re-brief, a nudge) is
**one** call:
```
send_room_messages(
    sender_name="rz",
    messages=[
        {"room_id": "ritz-task-<id>", "message": text,
         "ask_claude": True, "sender_name": "rz"},
        ...
    ])
```

## The Scratchpad Is A FIFO Queue, Not A Report

When a child room's `REAP ...` callback arrives, the parent appends **one line** to
the scratchpad. The scratchpad's only job is recording **what order to reap in**.
Everything else about the work lives in AGAST and in git.

**The format is exactly this — one line, nothing more:**

```
reap ritz-task-<id> — rz-task-<id>
```

Example: `reap ritz-task-1321 — rz-task-1321`

```
mcp__adele-context__append_scratchpad_item(
    room_id="rz",
    text="reap ritz-task-1321 — rz-task-1321"
)
```

**NEVER put any of this in a scratchpad entry:**

- Gate results, test counts, pass/fail numbers, CI status
- Commit SHAs, diffstats, file counts, branch comparisons
- Defect lists, ticket numbers, triage notes, "conditions honoured"
- Anomalies, caveats, follow-ups, or anything starting "worth noting"
- The child's callback text pasted verbatim

If you are tempted to write a second sentence, **stop** — it belongs in the AGAST
task (`mcp__agast__update_task`), not here. A scratchpad entry that needs a scroll
bar has already failed at its one job: telling you which room is next.

The queue is FIFO. Reap position 1 to completion, then position 2. Once a
batch is done, tick them all off in one
`check_scratchpad_items(room_id="rz", indices=[...])`; don't check one per
reap.

## Batch Spawning

Commit first, claim every ticket in one `batch_tasks` call, then one
`adele room spawn` per room, each with its own briefing; then verify each:

```bash
# 1. Commit everything first!
git add ... && git commit ...

# 2. One batch_tasks call claims ritz-task-69 and ritz-task-70 (Process, step 1).

# 3. Spawn each: worktree, provision, budget, server room, credential,
#    install, briefing and start, in one idempotent call per room.
adele room spawn ritz-task-69 --task 69 --no-claim --callback rz --no-gatekeeper \
    --repo ~/dev/ritz-lang/rz --worktree ~/dev/ritz-lang/rz-task-69 \
    --base rz-train/<tail12> --description "..." --briefing-file - < /tmp/brief-69.md
adele room spawn ritz-task-70 --task 70 --no-claim --callback rz --no-gatekeeper \
    --repo ~/dev/ritz-lang/rz --worktree ~/dev/ritz-lang/rz-task-70 \
    --base rz-train/<tail12> --description "..." --briefing-file - < /tmp/brief-70.md

# 4. Verify EVERY room (Process, step 3): a batch is where one is skipped.
```

Anything sent to the whole batch afterwards is one call, `ask_claude` per
entry:

```
send_room_messages(
    sender_name="rz",
    messages=[
        {"room_id": "ritz-task-69", "message": text_69,
         "ask_claude": True, "sender_name": "rz"},
        {"room_id": "ritz-task-70", "message": text_70,
         "ask_claude": True, "sender_name": "rz"},
    ])
```
