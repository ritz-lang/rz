Spawn a new Adele agent room for parallel ritz development tasks.

**Usage:** `/spawn-ritz-room <task-id> [model]`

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
- Second token (optional): **model** — `haiku`, `sonnet` (default), or `opus`

## Prerequisites

**CRITICAL: Commit all changes before spawning.** The worktree gets a snapshot of HEAD,
not the working directory. Uncommitted changes will NOT be in the worktree.

```bash
# Check for uncommitted changes FIRST
git status
# If dirty: commit or stash before proceeding
```

Also: `git fetch origin && git rebase origin/main` to ensure we're on latest.

## Process

1. **Fetch and claim the AGAST task** before creating anything, so a claim
   conflict aborts the spawn (see `rz-iterate` "Who owns the ticket"). One
   spawn is `claim_task(task_id=<id>, agent_name="ritz-task-<id>")`; a batch
   of spawns is **one** call, and every op's reply must say `executing`:
   ```
   batch_tasks(ops=[
       {"op": "claim", "task_id": <id>, "agent_name": "ritz-task-<id>"},
       ...
   ])
   ```
   A refused op aborts only that spawn; report it.

2. **Create the room(s)** (each must exist before its agent connects). One
   room is `send_room_message(...)`; a batch is **one** call:
   ```
   send_room_messages(
       sender_name="rz",
       messages=[
           {"room_id": "ritz-task-<id>", "message": "Room initialized for AGAST #<id>.",
            "sender_name": "rz"},
           ...
       ])
   ```
   Each entry is independent and reported on its own; read the failed ones.

3. **Create a git worktree** as a sibling to the monorepo:
   ```bash
   cd ~/dev/ritz-lang/rz
   git worktree add ~/dev/ritz-lang/rz-task-<id> -b ritz-task-<id>
   ```

   **Location convention:** `~/dev/ritz-lang/rz-task-<id>` — sibling to `rz/`.

   **This path is not named for the room.** Because it is `rz-task-<id>`, not
   the default `rz-ritz-task-<id>`, teardown's `room rm` refuses with
   `workspace_not_ours` unless it is given `--repo ~/dev/ritz-lang/rz`. The
   same applies to the guarded dry run. Either use the default worktree name,
   or make the TEARDOWN message spell out `--repo ~/dev/ritz-lang/rz` (seen on
   bangerang, starbux and huburght, 2026-11-22).

4. **Provision room permissions — MANDATORY, and it is not optional plumbing:**
   ```bash
   .claude/provision-room.sh --room ritz-task-<id> ~/dev/ritz-lang/rz-task-<id>
   ```

   The script exits non-zero unless both facts hold afterwards. **If it fails,
   stop — do not start the agent.** A room that cannot write is worse than no
   room: it looks healthy, burns budget, and produces nothing.

   `--room` also puts the room on its account: the host's `host.env`
   `RZ_ROOM_ACCOUNTS`, by ticket parity (`.claude/room-account.sh`, AGAST
   #4699). It installs the account's unit drop-in before the unit starts,
   writes trust into that account's `.claude.json`, and refuses an account
   that `claude auth status` reports logged out. `.claude/room-account.sh
   --describe ritz-task-<id>` says which account a room would get.

   **Why this step exists.** A brand-new worktree is a path Claude Code has
   never seen, so it is an **untrusted workspace**, and Claude Code *silently
   ignores every `permissions.allow` entry* in an untrusted workspace. Nothing
   then shadows adele's `can_use_tool` callback, which classifies `Write` as
   DESTRUCTIVE and blocks on a WebSocket approval from a human. **There is no
   human in a spawned room.** It waits the full 1800 s and the write is denied:

   ```
   21:35:53  ⚠️ DESTRUCTIVE tool requires approval: Write — /tmp/migrate_amp.py
   22:05:53  ⏰ approval timed out after 1800.0s → deny
   ```

   That is 30 minutes of wall clock, from `ritz-task-1373`, for one file. The
   parent room never hits it because `~/dev/ritz-lang/rz` was trusted long ago.
   Every worktree we spawn starts without it. See AGAST **#1378** and the header
   of `provision-room.sh` for the measured chain and two rule-syntax traps that
   look like typos and are not.

4b. **Put the room on the machine budget — MANDATORY, before step 6:**
   ```bash
   .claude/host-budget.sh ritz-task-<id>
   ```

   Must print "host budget OK". It installs a drop-in on
   `adele-agent@ritz-task-<id>.service` that moves the whole room (agent,
   shells, `make`, `pytest`) into `ritz-rooms.slice`: CPUWeight=20,
   MemoryHigh=3.5G / MemoryMax=5G per room, 8G for all rooms together. The gate
   runs in `ritz-gate.slice` at CPUWeight=100 (`run-gate.sh`). Per room, not
   per command: a wrapper is bypassed the moment a room runs `make` directly.
   A drop-in only takes effect when the unit starts, so do this first.

   **Why:** gate wall time doubled in a week (21 → 44–54 min) from room
   builds running unthrottled next to it on the 12-core / 15 GB VM (AGAST
   **#1811**; the numbers are in the script's header).

5. **Install the room** using `adele install`:
   ```bash
   adele install --room ritz-task-<id> \
       --name ritz-task-<id> \
       --workspace ~/dev/ritz-lang/rz-task-<id> \
       --model <model> \
       --display-name "Adele" \
       --server wss://adele.lab.amazingland.live
   ```

6. **Start the agent**:
   ```bash
   systemctl --user start adele-agent@ritz-task-<id>.service
   ```

7. **The AGAST task is already claimed** (step 1). Don't claim it again.

8. **Send the briefing**: the short template in
   `.claude/skills/rz-iterate/SKILL.md` ("### The briefing"), at most 150
   words. The standing rules (verification, REAP line, never self-merge)
   are in `.claude/skills/rz-iterate/ROOM.md`, which the room reads from
   its own worktree; don't paste them.

   Send with `ask_claude=True`; a batch of briefings is **one** call:
   ```
   send_room_messages(
       sender_name="rz",
       messages=[
           {"room_id": "ritz-task-<id>", "message": briefing_message,
            "ask_claude": True, "sender_name": "rz"},
           ...
       ])
   ```

9. **Verify** the room is running **and can write**:
   ```bash
   adele status
   .claude/provision-room.sh --verify --room ritz-task-<id> ~/dev/ritz-lang/rz-task-<id>
   .claude/host-budget.sh --verify ritz-task-<id>
   systemctl --user show -p Slice adele-agent@ritz-task-<id>   # Slice=ritz-rooms.slice
   ```

   `adele status` reports `active` for a room that is stalled on an approval
   nobody will answer — it did exactly that for `ritz-task-1373`. Both checks,
   every spawn.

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

When spawning multiple rooms, commit first, then create all worktrees, install all,
start all, then send all briefings. Order matters:

```bash
# 1. Commit everything first!
git add ... && git commit ...

# 2. Create worktrees
git worktree add ~/dev/ritz-lang/rz-task-69 -b ritz-task-69
git worktree add ~/dev/ritz-lang/rz-task-70 -b ritz-task-70

# 2b. Provision EVERY worktree — a batch spawn is where this is easiest to
#     forget, and a room that cannot write still reports `active`.
.claude/provision-room.sh --room ritz-task-69 ~/dev/ritz-lang/rz-task-69
.claude/provision-room.sh --room ritz-task-70 ~/dev/ritz-lang/rz-task-70

# 2c. Machine budget for EVERY room, before it starts.
.claude/host-budget.sh ritz-task-69
.claude/host-budget.sh ritz-task-70

# 3. Install + start
adele install --room ritz-task-69 ...
adele install --room ritz-task-70 ...
systemctl --user start adele-agent@ritz-task-69.service
systemctl --user start adele-agent@ritz-task-70.service

# 4. Send every briefing in ONE call (ask_claude per entry)
send_room_messages(
    sender_name="rz",
    messages=[
        {"room_id": "ritz-task-69", "message": briefing_69,
         "ask_claude": True, "sender_name": "rz"},
        {"room_id": "ritz-task-70", "message": briefing_70,
         "ask_claude": True, "sender_name": "rz"},
    ])
```
