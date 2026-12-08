---
name: rz-iterate
description: Run the rz room as a pure coordinator loop — spawn parallel ritz task rooms, trust their REAP callbacks, merge --ff-only in FIFO order, and keep going until ritz1 is a working self-hosted compiler.
user-invocable: true
---

# rz-iterate — the self-hosting loop

The `rz` room is a **coordinator only**. Rooms do the work and vouch for it; this
room picks the work, spawns rooms, merges their commits and keeps the pipeline
full. It keeps looping until the goal at the bottom of this file is met.

## Operating mode: go fast with optimistic speculative trains (Aaron, 2026-11-24)

This is the default every turn. Aaron shouldn't have to ask for it again. The
sections below give the mechanics; this is the policy they serve:

1. **As much in parallel as the fleet holds.** Every turn, fill every free
   slot on every ready host (see "Hosts") with `ready` tickets that move a
   goal (item 7). Survey rooms only under item 7's cap. **Draining** (no new
   spawns) only when Aaron asks for it, and only until he lifts it.
2. **Up to 8 cars per train — unless Aaron says stack.** The first train waits **60 s** after its last
   car for more to join, then gates. The **second train** queues up to 8
   cars behind the gating first train, stacked on its tail, then gates
   speculatively on another host. A pass of a deeper train lands every
   train below it ("Merge trains", `train.sh pending`). When Aaron calls
   for speed (2026-11-30: "stack them all up on the train, and add
   fix-forward patches to the tip for any issues"), raise `RZ_TRAIN_MAX`
   and stack every queued car into one train; a failure is fixed on that
   tip, not by bisecting the stack.
3. **New work starts from the back of the train**, not `origin/main`.
   While a train is built, every new room is based on the deepest tail
   (`train.sh tail`), so its car boards as `KEPT` ("Spawning a room").
4. **Cars smoke-check, trains gate.** A room runs `smoke-plan.sh run`: smoke
   plus every subsystem its commit touches (the floor), plus what the room
   judges it can break (#4777), each in full. It never runs a full gate
   unless it chooses to. The full gate runs once per train, on its tip.
   `main` never moves without a full gate on the landed SHA.
5. **Rooms rebase once, before they submit; the conductor stacks** (Aaron,
   2026-12-03: "We should be using speculative optimistic merge trains
   with fix forwarding. Don't have the rooms chase the tip - they start
   from the tip, they rebase off the tip & run the smoke before
   submitting to rz, and then rz does the rebase & stack on the queue.").
   A room starts on the deepest tail at spawn (item 3) and does **not**
   rebase while it works. Just before its REAP it fetches, rebases its
   single squashed commit onto the deepest tail, resolves conflicts in
   its own branch, reruns its smoke plan on the rebased tip,
   force-pushes with `--force-with-lease`, and REAPs the rebased SHA.
   `rz` then stacks the car with `train.sh build`, cherry-picking it onto
   whatever the tail is by then (`APPLIED`); the train gate covers it.
   Once submitted, a moved tail is the conductor's: never send a room a
   "newer tail" rebase for a REAP that already arrived (on 2026-11-24,
   #4639 was sent four in two hours -- that is what this forbids). A
   `CONFLICT` whose resolution is obvious is resolved in the train by
   `rz` (Reaping step 7); one that is not goes back to the room, with the
   exact tip, as a single rebase. Rooms never merge, land or gate.
6. **A red train is fixed in the train** (Reaping step 6, "Fix forward
   first"). Name the culprit from the failing lines, hold the train's cars
   with `train.sh fail` (trains behind it keep moving), and have the
   culprit's room commit a fix on the red tail. The held cars and the fix
   then board together. Innocent cars never go back to their rooms.
   Bisect only when no culprit can be named.
   **Pin and count conflicts between cars are the conductor's to fix**
   (Aaron, 2026-11-24): the guards and ratchets precheck the train tip
   before it gates (Reaping step 3b), and a failure that is only cars'
   pins, counts or lists disagreeing on the merged tree gets one
   `train: reconcile pins` car from `rz` itself (step 6, "Reconcile car").
   Anything that needs code still goes to the culprit's room.
7. **Finish work; don't breed follow-ons** (Aaron, 2026-11-24: "We are now
   at 2250 total cards, we were barely at 1000 before the big push started
   ... we are walking in circles instead of walking towards the
   objective"). Every ticket and every room must move one of the six goals
   at the bottom of this file. In practice:
   - **A room finishes its ticket's objective in its own commit**,
     including the small adjacent fixes the change needs: a caller to
     port, a stale comment it touched, a test row next door. "Out of scope"
     is not a reason to file a ticket. Things that don't block a goal
     (style, docs drift, metrics, cleanups, "consider ...") go in the REAP
     line's one-liner or nowhere. A room files **at most one** new ticket,
     and only for a gap that blocks a goal and can't fit in its commit.
     The ticket names the goal (ROOM.md step 4).
   - **`rz` files tickets only** for a new failure on `main` or in a train
     that no running room owns, or when Aaron asks. Spawn and host hiccups
     go in the turn report, not into AGAST. Fold related tickets into one
     room ("do #a and #b in one commit") rather than spawning two.
   - **Survey rooms** run only when the next goal has no `ready` ticket.
     Each files **at most 5 tickets in one `create_tasks(tasks=[...])`
     call**, one item per root cause, ordered by how much of the goal each
     closes (an item may name an earlier one as `parent_task_id` or
     `depends_on` with `"$0"`, `"$1"`, ...). They never file tickets for
     findings that block no goal.
   - **Spawn only for goal work.** A `ready` ticket that moves no goal stays
     parked. Don't spawn it to fill a slot, and don't break it into more
     tickets.

## The loop

Repeat until the goal is met:

1. **Drain the reap queue** (see "Reaping"). Merges first. Queued REAPs land
   together as one merge train with one gate; a room's car joins it without
   the room rebasing, whatever has landed or stacked since it spawned
   (Operating mode item 5).
   **First, recover dropped REAPs:** a REAP turn can be interrupted by the
   next REAP's turn before it queues anything (1485 was lost this way twice).
   `get_conversation_messages(room_id="rz", message_type="chat", since=<last check>)`,
   and queue any REAP whose SHA is not on `origin/main`, not already in the
   scratchpad, and not already superseded by a newer REAP from the same room.
2. **Fill the free slots.** Slots are **per host** (see "Hosts"): omegalisk
   has **2** (user limit, 2026-10-24: 4 parallel rooms kill WSL with OOM
   from agents plus their builds and gates), and each remote host has the
   number in its row. Only hosts marked **ready** count. Never exceed a
   host's slots, survey rooms included. Spawn a new room only when a room
   on that host has merged or been paused. Fill omegalisk first; a remote
   host takes a room only when omegalisk is full.
   - **`rz-larb` (LARB retrospective, #1800) has given up its slot**
     (Aaron, 2026-10-25, after its three reviews merged), so both slots go
     to ritz task rooms. Its unit is stopped and its worktree and branch are
     kept. It's a long-lived room: bring it back for follow-up reviews only
     when Aaron asks. It doesn't take a slot when it runs (Aaron, 2026-11-07:
     the limit is for compiler CPU pressure, and LARB is a decision room), so
     brief it to stay light: no gates, one `ritz1` build or sweep at a time.
     Its REAP lines
     (`REAP rz-larb <sha>`) go through the normal queue, and after merging
     don't remove its worktree, unit or branch.
   - **Test-speed tickets from `rz-larb` (smoke tier, faster suite,
     IR/object caching; priority 90) come first**, ahead of ritz1 bug
     fixes (Aaron, 2026-10-25).
   - **Paused rooms come first.** A room whose agent unit is stopped and
     disabled (`systemctl --user disable --now adele-agent@ritz-task-<id>`) but
     whose worktree still exists is paused, not finished. Resume it
     (`enable --now`, then a message stating `main` and its last state) before
     spawning anything new. A paused remote room gets `RESUME
     ritz-task-<id>` sent to its host room (see "Hosts"), then the same
     message.
   - Otherwise pick `ready` AGAST tickets that move the current milestone
     forward (see "Where to start"), up to the limit.
   - Don't run two rooms that will rewrite the same heavily edited file
     (for example `ritz1/src/emitter*.ritz`, `ritz0/emitter_llvmlite.py`). Queue
     the second behind the first with an AGAST dependency instead.
3. **Nudge idle rooms.** A room with no journal activity for 30+ minutes and
   no REAP has probably ended its turn with work pending (#1533). Send it one
   message (`ask_claude=True`) stating its last known state and the current
   `main`, and tell it to resume.
   **A room that isn't working gets restarted, not worked around.** That
   covers 401 or expired-token errors in its journal, a `pending-mcp` file
   in its git dir (`.git/worktrees/rz-task-<id>/pending-mcp`), or no response
   to a nudge. Run `systemctl --user restart adele-agent@ritz-task-<id>`,
   then send it that nudge. It picks up the current token at startup. Never
   merge a commit the room hasn't REAPed, even with a passing gate log.
   **Remote rooms:** you can't read their journal or git dir. Send `STATUS`
   to the host room (see "Hosts") and judge from its last journal line per
   room. A room that isn't working gets `RESTART ritz-task-<id>` sent to the
   host room, then the same nudge sent to the room itself.
4. **Keep the AGAST tree whole** (Aaron, 2026-11-17 restructure). Every
   open ritz ticket is in project 1 with a parent that leads to one of the
   six roots: #46 Language (M1.1 #1828, M1.2 #1829 + LARB R54–R67 #3786,
   M1.3 #1830 → #1812, M1.4 #1831 + ritz0 maintenance #3787), #48 Kernel
   (M2.1–M2.5), #47 ritzlib, #1833 Tooling & gate, #50 Foundation, or the
   parked #49/#51/#52.
   - **Empty Triage (#3788) every cycle:** re-parent its children in one
     `batch_tasks(ops=[{"op": "update", "task_id": <id>, "parent_task_id":
     <milestone>}, ...])`, fold one into an existing ticket, or close it.
   - **Catch orphans:** `search_tasks(project_id=1, parent_task_id=0,
     completed=False, count_only=True)` should return 8 (the root tickets
     themselves). `search_tasks(project_id=0, completed=False, query="ritz")`
     finds ritz tickets filed with no project. It should return only
     #2508 and #2986 (DOKS work, which has no project of its own). AGAST
     work lives in project 70 "AGAST" (#1297 moved there 2026-11-18).
     Place anything else you find.
   - **Briefing `<milestone>`** is the parent of the ticket being worked
     (Triage #3788 if it has none).
   - **Roll up a run of tickets in one call:** `get_rollups(task_ids=[...],
     recursive=True)`, not a `get_rollup` per ticket.
5. **No tickets for the next goal?** Spawn a **survey room**: it measures
   the goal, files at most 5 tickets, one per root cause (Operating mode
   item 7), and REAPs with only its notes, or no commit at all (see "Survey
   rooms").
6. **Wait.** Schedule a long fallback wakeup (`ScheduleWakeup`, 1800s,
   prompt `/rz-iterate`). REAP messages arrive with `ask_claude=True` and wake
   the room sooner.

Each turn, the report to the user is short: what merged, what's running
(and on which host), what's queued. No long write-ups.

## Hosts

Rooms run on omegalisk (this machine) or on a remote host (project Borque,
AGAST #2609). This room stays the only coordinator, and the reap queue
stays here; remote hosts only run rooms.

**Address a host only by its room id, `adele-<host>` — never the bare host
name.** Bare-name rooms (`bangerang`, `chungus`, `huburght`) also exist as
stale stubs holding a handful of old messages. They accept a message and
deliver it to nobody, so a SPAWN or TEARDOWN sent there vanishes silently and
looks sent. This actually happened on 2026-11-22: the SPAWN for #4528/#4536
went to `bangerang` and sat unread for 7 minutes, leaving both tickets
`executing` with no room and no worktree. Before spawn, `get_conversation_messages`
on the host room and confirm it has live traffic; after sending, do not assume
delivery until the host replies `SPAWNED`/`TORNDOWN`.

| Host | Host room | Ritz slots | Ready | Notes |
|---|---|---|---|---|
| omegalisk | (local: `systemctl`, `git worktree`) | 2 | yes | 12 cores, 15 GB, WSL |
| toffee | `adele-toffee` | 2 | yes (2026-11-10) | 8 cores, 14 GB, ~10 GB free. Linger on, `llvmlite` and `lld` 21 installed, smoke passes. First remote trial host. **2 slots from 2026-11-14** (Aaron) |
| starbux | `adele-starbux` | 2 | yes (2026-11-10) | 8 cores, 14 GB, ~9 GB free beside `adele`'s rooms. Smoke passes; `lld` is a user-local copy (`~/.local/opt/lld-21`). Hold lifted by Aaron 2026-11-11 (first room #2577). **2 slots from 2026-11-14** (Aaron) |
| chungus | `adele-chungus` | 2 | yes (2026-11-12) | 8 cores, 14 GB, ~5-8 GB free (another user's desktop session) and 47 GB disk free (95% used). Smoke passes. `clang`/`lld`/`llvm` 21.1.8; `lld` is a user-local copy (`~/.local/opt/lld-21`). Approved by Aaron 2026-11-12. **1 slot while minecraft is running** (Aaron, 2026-11-14). **2 slots from 2026-11-16 04:50Z** (Aaron, with minecraft stopped). No host.env, so both rooms share the default 7G/8G slice. Watch the disk |
| huburght | `adele-huburght` | 8 | yes (2026-11-11) | 12 cores, 47 GB (~42 GB free), WSL2 (gone if Windows sleeps). ssh `aaron@10.0.0.191` (name doesn't resolve). Smoke 38 s. `clang`/`lld`/`llvm` 21.1.2 installed 2026-11-11. 2 slots from 2026-11-12 (Aaron: "tons of memory free"; #2582 and #2780 merged cleanly). **6 slots from 2026-11-14 01:04Z** (Aaron, 2026-11-13; omegalisk stays at 2): #2998 landed as 62c9082a and huburght's `~/.config/rz/host.env` sets rooms 28G high / 32G max and 2 gate slots (`host-budget.sh --verify <room>` there shows them). **8 slots from 2026-11-15 16:50Z** (Aaron, while bangerang leaves the LAN: "maybe it can handle 8 rooms … even 12 would work"; go to 12 once 8 has run cleanly). **16 slots from 2026-11-16 04:50Z** (Aaron). **12 slots, spawn while load1 < 25, from 2026-11-16 05:47Z** (Aaron: slower rooms and gates are fine, because more run in parallel; at 16 the load sat at 18–25 on 12 cores and load1 < 14 held spawns back). **8 slots from 2026-11-16, draining** (Aaron: "it seems to be struggling … ease back to 8 and don't go over"): the 12 rooms running then finish normally; nothing is cancelled. No new huburght spawn until fewer than 8 rooms are running, then never more than 8. Baseline at 5 rooms + 2 gates: agents ~0.8 GiB RSS each, gates ~2.5–3 GiB each in `ritz-gate.slice` (no memory cap there; `RZ_GATE_SLOTS` bounds it), 35 GiB free. Coarse mtime clock (#2689) |
| bangerang | `adele-bangerang` | 6 | yes (2026-11-16) | 10.0.0.224, 61 GiB, ~39 GB disk free (92% used): watch the disk. Ubuntu 26.04, qemu 10.2.1, OVMF 2025.11. **6 slots** (Aaron, 2026-11-16: "bangerang is up and ready"). `/tmp` is still `noexec` (`findmnt`, 2026-11-21, #4440): see "Exec-capable TMPDIR (bangerang, 2026-11-17)" under the room commands. Host key `SHA256:jEVBo2Sd…mYI6Q` checked. Full gate passes apart from lexis (`bangerang-setup-d43dae956cb1-4.log`). The test-uefi-boot step stalled once in firmware (1 of 6 runs, cause unknown): send `adele` the gate log if it recurs. `host.env` 20G / 24G, 2 gate slots. First room #1540; its gate runs (venv found). Ramp up from 1 room. **Disk: ~20 GB free is enough** (Aaron, 2026-11-18: "20GB is plenty"; no spawn hold for disk at that level). When it gets tight, clear Ritz caches there (`~/.cache/ritz`, old `/tmp/pytest-of-aaron` runs, orphaned `rz-task-*` worktrees) rather than holding spawns: 6 GB freed that way on 2026-11-18 (20 → 26 GB) |
| skronk, skronk-2, skronk-3 | `adele-skronk`, `adele-skronk-2`, `adele-skronk-3` | 8 each | yes (2026-11-18), **ephemeral** | **2026-12-03 (Aaron): skronk and skronk-2 are up — 48 vCPU / 92 GiB, `/dev/kvm` present, deadline 2026-12-04T02:46Z; 8 rooms per box with 8G soft / 10G hard per room (`RZ_ROOM_MEMORY_HIGH`/`RZ_ROOM_MEMORY_MAX`); 6 gate slots with 2 train slots; both are train/gate hosts (`RZ_TRAIN_HOSTS=skronk skronk-2`) and gates no longer go to huburght. skronk-3 is not up.** **28 rooms per box from 2026-11-30 17:30Z** (Aaron: "Each of these machines can support 28 rooms, lets make it so"): at 28, set each room slice to `3G 3.2G` with `host-budget.sh --room-memory` (28 × 3G fits the 84G/88G rooms cap; 8800M/10G does not), and rooms run deepseek/`deepseek-flash` (key at `~/deepseek.key`; the host room itself on deepseek too, or its Claude side answers "Not logged in" and processes nothing). **24 rooms per box from 2026-11-30 08:40Z** (Aaron: "Increase the skronk slots to 24"; 48 vCPU / 92 GB, ~85 GB free at 16 rooms). **One box, 48 vCPU / 92 GB, 16 rooms from 2026-11-29 21:25Z** (Aaron: "The machine is performing fine … increase the capacity to 16"; monorepo work only; rooms run `--harness deepseek` with the default `deepseek-flash` model (Aaron, 21:55Z: "switch to deepseek-flash", **never `deepseek-v4-pro`**), no account drop-in; room units get `RATCHETS_J=6 PYTEST_J=6` (host-local `~/.config/rz/60-ritz-jobs.conf`, copied in before each spawn; not `RZ_GATE_JOBS`, which would override host.env's `RZ_GATE_JOBS=12` for room-started gates) because the nproc defaults (48 on 48 vCPU) OOM a 5G room (5061 killed 21:45Z; real fix is #5076); memory (Aaron, 22:15Z): each room 8800M / 10G via `host-budget.sh --room-memory <room> 8800M 10G` after every spawn (a runtime override, lost on reboot), `host.env` `RZ_ROOMS_MEMORY_HIGH=84G` / `RZ_ROOMS_MEMORY_MAX=88G`; a room that upgrades `~/dev/.venv` past `requirements.lock` makes `gate --next` refuse skronk as a stale venv (22:14Z: pyyaml/packaging, reinstalled from the lock); 8 rooms sat at load1 ~34 with 82 GB free). **skronk-2 joined 2026-11-29 23:03Z** (Aaron: "bring that into the rotation"; c8i.12xlarge, deadline 11:02Z), the same `host.env` as skronk (84G/88G, `RZ_GATE_SLOTS=2`, `RZ_TRAIN_SLOTS=1`, `RZ_GATE_JOBS=12`), and the coordinator's `RZ_TRAIN_HOSTS=skronk skronk-2` (unquoted: host.env strips quotes only from `RZ_ROOM_ACCOUNTS`); adele-skronk moved about half its rooms there. **Three boxes from 2026-11-18 ~21:00Z** (Aaron: "register skronk-2 and skronk-3 for work, same specs as skronk"): skronk-2 was spot-terminated ~20:15Z (us-east-1c again; 10 of its 15 rooms had REAPed, the other 5 were re-spawned on bangerang) and relaunched; skronk-3 is new. Deadlines: skronk and skronk-2 02:54Z, skronk-3 08:55Z (`terraform output deadlines_utc`), so long tickets go on skronk-3. Each host's `public_ips` entry goes in `~/.ssh/rz_hosts`. **16 rooms per box from 2026-11-18 15:42Z** (Aaron). At 24, skronk-2 sat at load 119-126 on 36 vCPUs with memory fine (40G free), and gates went false-red on time-outs (#3554's `[Test workspace]` got SIGTERM with every test passing). A box over 24 drains: its rooms finish, and it takes no SPAWN until it's below 24. Spawn on the box with fewer rooms first. **Relaunched 14:54Z 2026-11-18** after both boxes were lost (likely a spot reclaim, ~09:20Z): new IPs in `~/.ssh/rz_hosts`, deadline 02:54Z (both). **Since 06:54Z 2026-11-18: two boxes, EC2 spot c5.9xlarge (36 vCPU, 72 GiB / 68 usable, 200 GB gp3)**, `instance_count = 2`. skronk dies 15:59Z, skronk-2 18:19Z (each counts from its own first apply). **24 rooms per box** (Aaron, 07:00Z), no load hold (spawn unless MemAvailable < 10 GiB). `host.env` 44G / 50G rooms, `RZ_GATE_SLOTS=6` (4 room + 2 train), the Terraform defaults. **Spot losses on 2026-11-18, all in us-east-1c:** the first c5.9xlarge at about 06:15Z (19 rooms), then a c5.12xlarge pair (06:20–06:50Z, 32 rooms + 2 train slots each, 64 rooms lost within 30 minutes). Pin another AZ at the next launch (Aaron: "elsewhere"; the boxes are ephemeral, so no disk has to follow). After the second loss, 23 of 63 rooms had pushed work. Those plus the 25 highest-priority of the rest came back, and the other 15 were released to ready. 12xlarge sizing, for reference: 60G / 66G rooms. `host.env` gets `RZ_TRAIN_SLOTS=2` (AGAST #4031; Terraform var once it lands): 2 of the 6 gate slots are train-only. (Before #4031 the parser rejected the key and every gate on the box failed to start, `gate --next skronk-2`, 06:33Z.) Train 2's speculative gate can run on a skronk (`train.sh gate --next skronk-2`). **Spot loss (06:15Z):** the first skronk was terminated while Aaron applied the second box and took `adele-skronk` and 19 rooms with it. Those rooms were re-spawned under the same room IDs: a re-spawned room reads its original briefing from its own room history and resets to its pushed `ritz-task-<id>` branch if there is one, then restores its evacuate hand-off (`refs/wip/<host>/<room>`, see "Re-spawning after a spot loss"), and its claim moves to `ritz-task-<id>@<new box>`. That's why briefings tell rooms to push every commit. Long-running tickets go on the box with the later deadline. Before 06:20Z: one c5.9xlarge (36 vCPU, 72 GiB, 200 GB gp3), Ubuntu 26.04, built and torn down by Terraform in `~/dev/nevelis/lab/skronk` (AGAST #3996; Aaron runs `terraform apply`/`destroy`). **It dies at a deadline** (`terraform output deadline_utc`; `/run/skronk-minutes-left` on the box): it powers itself off then, and EventBridge terminates it 10 minutes later. Unpushed work is lost, so every briefing says to push often and to report by deadline − 20 min; tear rooms down (or let them go) before the deadline, and `release_task` anything that didn't REAP. The public IP changes every launch: update `Host skronk` in `~/.ssh/rz_hosts` from `terraform output rz_hosts_entry`. Remotes are https via `gh`. `host.env` 48G / 54G, 4 gate slots. First run 2026-11-18 04:25Z: 12 rooms at load1 ~13. Smoke 28.6 s. **24 slots from 2026-11-18 05:50Z** (Aaron: "crank skronk up … go to 24"): `ttl_minutes` 720 (deadline 15:59Z) and `root_volume_gb` 200 applied in place, root grown online (growpart + resize2fs) |

- **Per-host budget: `~/.config/rz/host.env`** (AGAST #2998), read by
  `.claude/host-budget.sh` and `run-gate.sh`; format and validation in
  `.claude/host-env.sh`. Keys, all optional: `RZ_ROOMS_MEMORY_HIGH` and
  `RZ_ROOMS_MEMORY_MAX` (all of a host's rooms together, the
  `ritz-rooms.slice` caps), `RZ_ROOM_MEMORY_HIGH` and `RZ_ROOM_MEMORY_MAX`
  (one room's default caps, High <= Max; the slice still caps each room,
  and from 2026-12-03 the skronks set 8G/10G), `RZ_GATE_SLOTS` (gates at once on that host)
  and `RZ_TRAIN_SLOTS` (AGAST #4031, default 0: how many of those slots
  only merge-train gates may take; must be below `RZ_GATE_SLOTS`). The
  host that runs `train.sh` also reads its **coordinator** keys there
  (AGAST #4409): `RZ_TRAIN_DEPTH` (default 6: trains in flight) and
  `RZ_TRAIN_HOSTS` (default `omegalisk huburght bangerang starbux toffee
  chungus`: the hosts any train gate may use, no skronk*); an
  environment variable overrides either for one call. Add those two keys to
  a host's file only once the `host-env.sh` it reads has #4409, which is
  what validates them (an older copy rejects unknown keys, as with
  `RZ_CPU_FACTOR`). huburght:
  `RZ_TRAIN_SLOTS=1` with `RZ_GATE_SLOTS=2` (1 room + 1 train gate: the
  same 2 gates, so the same memory; 2 train slots would need a third gate,
  over the 2-per-12-cores limit and ~4.5 GiB short). skronk: 2 of its 6.
  No file means omegalisk's numbers, 7G / 8G / 1, unchanged: omegalisk,
  toffee, starbux and chungus have none. **huburght's file:**
  `RZ_ROOMS_MEMORY_HIGH=28G`, `RZ_ROOMS_MEMORY_MAX=32G`, `RZ_GATE_SLOTS=2`
  (32G rooms + 2 gates at ~3.5 GiB leaves ~8 GiB of 47 for the host; never
  more than 2 gates on 12 cores). After writing it, the host runs
  `.claude/host-budget.sh <room>` for any running room (or spawns one) so the
  slice is rewritten, and `.claude/host-budget.sh --verify <room>` prints the
  values in effect and where they came from. An unknown key or bad value is
  an error in both scripts, never a silent default.
- **A slow host's suite budget: `RZ_TEST_BUDGET_SCALE=1.5` in `host.env`**
  (AGAST #4138, for #4004's budget false reds). This is a number > 0, and
  `host.env` refuses anything else. The gate's ritz0 suite budget
  (`tools/check_test_budget.py`, `[suite] cpu_s` and every per-file cap) is
  multiplied by it on that host. `run-gate.sh` puts it in the gate unit's
  environment and logs it in the header (`BUDGET_SCALE=`). main.yml's ritz0
  step then takes it out of the environment and hands it to the budget check
  alone, as `RITZ_TEST_BUDGET_SCALE`, so no pytest sees it. `RZ_TEST_BUDGET_SCALE`
  in the caller's environment overrides the file for one gate. **Never
  `systemctl --user set-environment RITZ_TEST_BUDGET_SCALE=...`** (what #4004
  did at 17:35Z on 2026-11-18). Every process in every unit inherits it.
  `tools/test_check_test_budget.py` now deletes it per test, but other tests
  may not.
- **A host's fixed CPU factor: `RZ_CPU_FACTOR=1.67` in `host.env`** (AGAST
  #4172). The suite budget divides raw CPU-s by a host factor. Without this
  key, `tools/cpu_calibrate.py` measures that factor for a few seconds just
  before a ~20-minute suite, and a busy box gives a misleading reading:
  skronk (~1.67) read 1.054 and failed two gates whose tests all passed.
  With the key, nothing is measured and the value is used as it stands. It
  must be a number > 0, checked like the scale. Measure it once, on an idle
  box, from `projects/ritz/ritz0`:
  `python ../tools/cpu_calibrate.py --runs 5`. It prints each run's factor
  and a last line `RZ_CPU_FACTOR=<median>` to copy into `host.env`. It EXECs
  the linked binary, so a `noexec` `/tmp` used to give exit 126 on
  bangerang; it now probes `--scratch`, `$TMPDIR` and
  `~/.cache/ritz/exec-tmp` and uses the first that runs a file (AGAST
  #4431). Measure again after a CPU, kernel, Python or clang change.
  `run-gate.sh` puts the value in the unit's environment and logs its source
  in the header: `CPU_FACTOR=1.67 (host.env)`, `(environment)` or
  `CPU_FACTOR=(measured)`. main.yml's ritz0 step passes it to
  `cpu_calibrate.py --factor` and unsets it before pytest runs. The budget
  line then says `factor 1.670 fixed` rather than `measured`.
  `RZ_CPU_FACTOR` in the caller's environment overrides the file for one
  gate. `host-budget.sh --verify` prints `cpu factor=`.
  **Add the key only once every room on the host is based on a commit with
  #4172.** An older `host-env.sh` rejects unknown keys (#4138), so those
  rooms can't gate until they rebase.
- **One room's memory: `.claude/host-budget.sh --room-memory <room> <high>
  <max>`** (AGAST #3971), e.g. `--room-memory ritz-task-3965 10G 12G`, and
  `--clear-room-memory <room>` to go back to 3500M / 5G. **Only with Aaron's
  OK.** The `ritz-rooms.slice` cap is what protects the machine, so the
  override has to fit under it: high ≤ max ≤ the slice's MemoryMax, or it is
  refused. Don't use `systemctl --user set-property --runtime`: its
  `50-Memory*.conf` sorts before `50-ritz-host-budget.conf`, and the next
  `daemon-reload` (every reap's `--remove` runs one) silently puts 5G back.
  The script writes `/run/user/$UID/systemd/user.control/adele-agent@<room>.service.d/90-rz-room-memory.conf`,
  which sorts after the budget file and survives reloads but not a reboot.
  `--verify <room>` reports it, and `--remove <room>` deletes it at the reap.
- **Only Aaron, or `adele` (main) on his behalf, marks a host ready** or
  changes its slots. Edit this table and commit it on `main` when they do.
  A host's first room is a small, low-risk ticket.
- **Before a new host's first room**, check more than smoke: smoke doesn't
  use LLVM, so it passed on huburght with only LLVM 20 and the gate then
  failed at setup. Check `ls /usr/lib/llvm-21/bin/{clang,opt,llc,lld}` and
  `~/dev/.venv/bin/pip show pytest` (must be `<9.2`; 9.2.0 broke the toffee
  gate) as well.
- **No harland/UEFI tickets on remote hosts** until an `lld`-linked harland
  build has passed there. No host has node or docker. No full gate has
  run on a remote host before the toffee trial; if a remote gate can't run,
  the room says so in place of a REAP, and nothing merges ungated.
- **One gate per host.** `run-gate.sh` locks slots under the host's own
  `~/dev/ritz-lang/gate-logs`, so a remote gate never waits on omegalisk's
  gate. Waiting gates get a free slot first come, first served (#3364); the
  train gate goes ahead of room gates (#3317). A gate log's `WAITING` lines
  show its queue position.
- **Never kill anything you did not start.** Run the full suite only
  through `run-gate.sh`: starting `ci_local.py` or `make ci-local` in the
  background bypasses the one gate slot and leaves a tree you cannot
  safely stop. On 2026-11-21 a room on chungus did that, then ran
  `pkill -f` and a negative-PGID `kill`, which killed ritz-task-4295's
  gated pytest 31m18s in (`4295-…-1.log`, mid-pytest); a slot and half an
  hour were burned. Kill only the exact PIDs you spawned; if you cannot
  identify them, tell `rz` instead of widening the kill to another room's
  `ci_local.py` or `pytest` (AGAST #4468).
- **Which host a room is on is recorded in AGAST, in the claim's agent
  name:** `ritz-task-<id>` on omegalisk, `ritz-task-<id>@<host>` on a remote
  host. To see what's running where, list `executing` tickets and read
  `assigned_agent`. Never record hosts in the scratchpad. Search by the
  exact claim name: `assigned_agent="ritz-task-2592"` finds nothing when
  the claim is `ritz-task-2592@toffee` (2026-11-11, a false "never
  claimed"). See "Who owns the ticket" for the whole claim-to-close path.
- **Host room verbs** (always `send_room_message(room_id="adele-<host>",
  ..., sender_name="rz", ask_claude=True)`):
  - `SPAWN ritz-task-<id> repo=rz task=<id> callback=rz` (no `model=`; see "Fleet model"), then
    the briefing. The host answers `SPAWNED ritz-task-<id> on <host>` or
    `SPAWN-FAILED ritz-task-<id> on <host>: <reason>`.
    `SPAWN` creates the worktree off `origin/main`; the room gates with
    its own worktree's `run-gate.sh` (ROOM.md step 6), not the host's
    `~/dev/ritz-lang/rz` checkout (Aaron, 2026-11-16 20:35).
  - `RESTART ritz-task-<id>`: restarts a room that isn't working.
    **Exec-capable TMPDIR (bangerang, 2026-11-17):** bangerang's `/tmp` is
    `noexec` and room units run with `PrivateTmp=yes`, so a hand-run
    `pytest` that execs a built ritz1 from `tmp_path` fails (#1334). Gates
    are fine (`run-gate.sh` sets its own exec-capable TMPDIR, #3704).
    `adele room spawn` does not create this drop-in: it is a host step.
    Before starting the unit the host creates `~/tmp/rz-room-<id>` and
    installs `adele-agent@ritz-task-<id>.service.d/60-rz-room-tmpdir.conf`
    with `TMPDIR=/home/aaron/tmp/rz-room-<id>`. Not `room.env`: `adele
    room spawn` rewrites it at install and starts the unit at once.
    TEARDOWN deletes the drop-in and the dir.
  - `TEARDOWN ritz-task-<id>`: removes the room's unit, budget, worktree and
    local branch after its merge. The host answers `TORNDOWN ritz-task-<id>
    on <host>` (one word, no hyphen); the slot is free from then. Refusal is
    `TEARDOWN-REFUSED ritz-task-<id> on <host>: <blocker>`.
  - `STATUS`: free memory, running rooms, each room's last journal line, and
    any room with a `pending-mcp` file or 401s in its journal.
  - `PAUSE` / `RESUME ritz-task-<id>`: disable and stop the unit, keeping the
    worktree and branch. Answered `PAUSED` / `RESUMED ritz-task-<id> on
    <host>`.
  - Every host answer is sent with `ask_claude=True`.
- **What to spell out in a host message.** All three hosts run the `borque`
  skill (adele `9db5b9a`, confirmed 2026-11-11), so `SPAWN` and `TEARDOWN`
  no longer need their steps written out. Until `adele` says PR #25 has
  landed and been pulled, still spell out inline:
  - the fast-forward of the host's `~/dev/ritz-lang/rz` to `origin/main`
    (first step of every `SPAWN`; refuse with `SPAWN-FAILED` if it won't
    fast-forward);
  - what `PAUSE` / `RESUME` do, if you send them;
  - that `adele room spawn` takes `--repo ~/dev/ritz-lang/rz`. Without it
    spawn branches from the host's adele checkout, leaves a stray
    `ritz-task-<id>` branch there and fails with `fatal: '…/rz-task-<id>'
    already exists` (huburght, 6 stray branches, 2026-11-14). `repo=rz` on
    the verb line isn't enough. It also takes `--worktree
    ~/dev/ritz-lang/rz-task-<id>`. Without it spawn defaults to
    `<repo>-<name>` (`rz-ritz-task-<id>`), and if the host made
    `rz-task-<id>` first it fails with "'ritz-task-<id>' is already used by
    worktree". Spawn reuses an existing worktree when `--worktree` names it
    (huburght, starbux and toffee, 2026-11-18).
  - that `adele room rm` (TEARDOWN, dry run and real) also takes `--repo
    ~/dev/ritz-lang/rz`. Its ownership guard accepts an `rz-task-<id>`
    worktree only through the branch rule inside `--repo`. Without it,
    `rm` refuses with "not named for ritz-task-<id>" (bangerang #1540,
    2026-11-16, then cleaned up by hand). A refusal with `--repo` comes
    back as `TEARDOWN-REFUSED`; never a manual teardown.
  Every `SPAWN` still tells the host to **save the briefing with a Bash
  here-doc, never the `Write` tool**: `Write` outside the host's workspace
  waits on an approval nobody gives, and the host room stalls for up to 30
  minutes (starbux 2026-11-10, toffee 2026-11-11).
- **ssh from this room: always `ssh -F ~/.ssh/rz_hosts <host>`.** The
  sandbox maps only uid 1000 into its user namespace, so root-owned
  `/etc/ssh/ssh_config.d/*.conf` shows up as owned by `nobody` and plain
  `ssh` dies with "Bad owner or permissions". It will keep coming back
  (Aaron, 2026-11-15), so don't try to fix the files. `-F` skips the system
  config entirely. `~/.ssh/rz_hosts` also maps huburght, starbux, toffee and
  chungus to their LAN IPs, which don't resolve by name here, and sets
  `BatchMode yes`. If a host's DHCP lease moves, update the IP there. Use
  ssh only to look (`uptime`, `systemctl --user status`, logs); changes on
  a host still go through its host room's verbs. **One exception:**
  `train.sh gate --next` / `wait` / a discarding `build` run the
  speculative train gate over this ssh (AGAST #3988; "Merge trains" step
  4b). They touch only `~/dev/ritz-lang/rz-train-remote` (a detached
  worktree of the host's `~/dev/ritz-lang/rz`), `run-gate.sh`'s own gate
  dir and the `ritz-gate-train` unit; never run those by hand.
- **Push by refspec on remote hosts.** Plain `git fetch` / `git push` work
  on every host (the `ssh -F /dev/null` workaround from toffee 2026-11-11 is
  no longer needed; don't put it in briefings). Remote rooms push with the
  explicit refspec `git push --force-with-lease origin HEAD:refs/heads/ritz-task-<id>`.
  Host worktrees are created with `-b ... origin/main --no-track`, so the
  branch has no upstream and a bare `git push` has no target (and without
  `--no-track` it would aim at `main`). The explicit refspec is right
  either way; don't tell rooms their branch "tracks `main`" (huburght,
  2026-11-13).
- **Shared hosts.** `adele` runs its own rooms on the same hosts (for
  example `task-2546` on toffee) within the host's slots. Never send
  `PAUSE`, `RESTART` or `TEARDOWN` for a room that isn't `ritz-task-*`. If
  a gate looks starved by one, message `adele` (main) and it will pause it.
  `adele` has ssh to every host; ask it to look if a host room goes quiet.
- **Host answers aren't REAPs.** `SPAWNED`, `SPAWN-FAILED`, `TORNDOWN`,
  `PAUSED`, `RESUMED` and `STATUS` replies never go in the scratchpad. On `SPAWN-FAILED`, release the claim
  (`release_task`), tell Aaron the reason in the turn report, and don't
  retry that host until the cause is fixed.
- **A host that doesn't answer within 10 minutes** (asleep, agent
  disconnected) is treated as not ready until Aaron says otherwise. Its
  rooms' tickets stay claimed; report them as stuck.

## What the main room may and may not do

**May:** read/claim/create/update AGAST tickets; spawn rooms; read the
scratchpad; `git fetch`, `git merge --ff-only`, `git push origin main`; clean
up reaped worktrees, branches and units; send host rooms the verbs in
"Hosts"; glance at GitHub CI (`gh run list`); build, gate and land merge
trains with `train.sh` (see "Reaping"), which cherry-picks REAPed commits
unchanged and runs `run-gate.sh` on the stack.

**Must not:** edit code, run any test or gate other than a train's, resolve a
conflict that isn't obvious, edit, rebase or squash a room's branch, or
investigate a failure.
**The three exceptions** (Aaron, 2026-11-24 and 2026-11-25), all on a train
only, never a room's branch: the ratchet **precheck** of a train tip
(Reaping step 3b); a **reconcile car** that touches only pin, baseline and
allowlist data files, written by the guard's own update command (step 6);
and an **obvious conflict resolution** of a car that won't apply to the
tail (step 7).
Anything like that becomes an AGAST ticket and a room. If CI on `main` goes red with a *new* failure, file it at high priority
and spawn a room for it. Don't fix it here.

## Who owns the ticket

A ticket is closed when its code is on `main`, not when a room thinks it's
done. `rz` holds both ends; the room only works in between.

| Step | Who | What |
|---|---|---|
| Claim | `rz`, **before** anything is created | `claim_task` as `ritz-task-<id>` (omegalisk) or `ritz-task-<id>@<host>`; a batch of spawns is one `batch_tasks` with `claim` ops. Check every reply says `executing` with that name; a claim conflict aborts only that spawn. Spawn with `--no-claim`, and say in the briefing (and the `SPAWN`) which name holds it |
| Work | room | Reads the ticket and files new tickets for anything out of scope. **Never** claims, releases or completes its own ticket when it has a commit to REAP. The evidence goes in the REAP line |
| Close (merged) | `rz`, after `git push origin main` | One `batch_tasks` call with a `close` op per car: `{"op": "close", "task_id": <id>, "agent_name": "rz", "results": "Merged to main as <sha8>. <the REAP line>"}`. `close` claims and completes in one step, and refuses exactly what a claim would |
| Close (already fixed) | room | REAP `none`: the room may `complete_task` with the evidence (ROOM.md step 1). That's final: it makes no commit after it. If a test is still worth landing, `rz` files a new ticket for it |
| Abandon | `rz` | Torn down or `SPAWN-FAILED` without a merge: `release_task`, so the ticket is `ready` again; a batch is one `batch_tasks` with `release` ops |
| Wait on another | `rz` | `add_dependency`. The waiting room keeps its claim (e.g. #2582 holding for #2689); a batch is one `batch_tasks` with `add_dependency` ops |

**A `close` op refused (or `complete_task` says "must be in executing
status")?** Don't move on. `batch_tasks` reports each op on its own, so a
refusal is that op's `error`, never a reason to retry the whole batch. Look
the ticket up by its exact claim name. If the room closed it itself (#2595 at
01:26 and #2592 17 s before its REAP, 2026-11-11), it's already `completed`:
check its `results` name the merged SHA, and if they don't, or say something
that's no longer true (#2595's said "REAP none" for a test that then merged),
append `MERGED to main as <sha8> (<date>)` to its description with
`update_task`. Then tell the room in one line that it broke "Who owns the
ticket". If it's `ready` or unclaimed instead, board it as one `batch_tasks`
`close` op (`agent_name="rz"`), which claims and completes in one step.
Never add a `close` op for a ticket you know is claimed by someone else or
not `ready`: it would be refused, and the refusal is the check, not a licence
to take the claim over.

**After `TORNDOWN`**, the ticket must be `completed` (merged) or `ready`
(released). An `executing` ticket with no room behind it is a leak: fix it
in the same turn.

## Spawning a room

Use the `/spawn-room` skill's mechanics (worktree, `adele install`,
`ADELE_NO_GATEKEEPER=1`, `systemctl --user start`, wait for connect, claim,
brief, verify the agent woke), with these ritz values:

| Parameter | Value |
|---|---|
| Room / branch / unit name | `ritz-task-<agast-id>` |
| Worktree | `~/dev/ritz-lang/rz-task-<agast-id>` (host makes it off `origin/main`; if a train queue exists, the room then resets it to the deepest tail: step 3 above) |
| Install from | `~/dev/nevelis/adele`, `--workspace` pointing at the worktree |
| Model | default harness/model; the host's `host.env` `RZ_ROOM_ACCOUNTS` picks the account by ticket parity (see "Fleet model" below) |
| Callback room | `rz` |

**Pass `--worktree ~/dev/ritz-lang/rz-task-<agast-id>` explicitly.** `adele
room spawn`'s default is `<repo-dir>-<room>`, which for repo `rz` and room
`ritz-task-<id>` gives `rz-ritz-task-<id>` — a worktree name no briefing,
reap, or teardown step expects (2026-11-20).

**Fleet model (Aaron, 2026-11-23: back on Claude).** Rooms use the
**default harness and model**. Do **not** pass `--harness` / `--model` to
`adele install`, do **not** install any harness drop-in (`90-adele-deepseek.conf`,
`95-adele-harness.conf`), and don't put `model=` on a host `SPAWN`.
**Each host's `~/.config/rz/host.env` `RZ_ROOM_ACCOUNTS` decides the
room's Claude account, by ticket parity** (AGAST #4699): room `<id>` gets
account `<id> % N` of the list, so with two accounts even tickets run on
the first and odd tickets on the second. An account is `default`
(`~/.claude`), a config dir, or a host-local mode-600 env file holding a
`CLAUDE_CODE_OAUTH_TOKEN=` setup token. Account names live in host.env
only, never in this repo (a test keeps them out). `.claude/provision-room.sh
--room ritz-task-<id>` applies it: it installs the room's
`55-rz-room-account.conf` drop-in, which beats `adele.env`'s token (an env
token overrides any config dir's stored login), and writes trust into that
account's `.claude.json`. It refuses an account `claude auth status`
reports logged out. Don't hand-edit `CLAUDE_CONFIG_DIR` into a `room.env`.
No key: `adele.env` decides for every room.
Stale DeepSeek pins live in three places, and any one of them keeps a room
on DeepSeek or crashes it with `[claude-code:unrecognized_model]
{"model":"deepseek-flash"}`: `ADELE_HARNESS`/`ADELE_MODEL` lines in
`room.env`, a harness drop-in, and a `"model": "deepseek-flash"` entry for the
room in `~/.adele/rooms.json` (the agent logs `Model: (stored, else CLI
default)` and then the stored value). Clear all three (#203, 2026-11-23).
Hosts in use for rooms (2026-11-24): omegalisk, huburght, starbux, toffee
and chungus. Train gates run on huburght or bangerang, not omegalisk
(Aaron, 2026-11-24: omegalisk's WSL on Windows 10 has no KVM, and the
harland boot tests need it).

**"START poke sent" doesn't mean the room started.** Within ~2 minutes of
`adele room spawn`, check the room has posted a `claude_response` or tool use
(`get_conversation_messages`). If it's silent, re-send with
`adele room spawn <room> … --poke`. The poke is a live broadcast, not a
queued message: #2573's agent connected, lost its socket a second later and
reconnected 5 s after that, and the poke landed in the gap (2026-11-11; Aaron
had to re-poke it by hand). AGAST #2724 (adele) makes `adele room spawn`
wait for the turn to start and re-poke itself; keep this check until it has
landed and been confirmed here.

Create the room on the server **before** `systemctl start`, or the agent
crash-loops on HTTP 400. Use `send_room_message` ("Room initialized for AGAST
#<id>."); `update_room_description` does NOT create a room, it returns "not
found". Once the room exists, give it a description from the ticket:
`update_room_description(room_id="ritz-task-<id>", description="...")`. The
room keeps the description current from then on (ROOM.md step 0).

**Room descriptions** are one concise sentence saying what the room is doing:
about 20-30 characters, 60 at most (Aaron, 2026-10-25). For example "Lower
build priority for rooms" or "Re-gating after rebase".

**Provision every worktree** with `.claude/provision-room.sh --room
ritz-task-<id> <worktree>` after `git worktree add` and before starting the
agent. It must print "room
permissions OK". A plain SSH/login shell is fine: when PATH's own `python3`
cannot gate, the host check probes the room venv (`~/dev/.venv`, or
`~/dev/nevelis/.venv` on omegalisk) and says which interpreter it judged
(#4432). Trust is not per-worktree: for a worktree the CLI checks the
**main checkout's** key (`~/dev/ritz-lang/rz`) in
the room account's `.claude.json` (`--room`; else
`${CLAUDE_CONFIG_DIR:-$HOME}/.claude.json`), so the script trusts that key as
well as the worktree's own (#2746). Without it the room's allow list is ignored,
and every `Write`, `rm` or `git push` waits on an approval nobody gives (#1378).
On cleanup, run `.claude/provision-room.sh --remove --room ritz-task-<id>
<worktree>` after
`git worktree remove`. That drops only the worktree's key. The main key stays,
because the parent room and every live room share it.

**Put every room on the machine budget** with `.claude/host-budget.sh
ritz-task-<id>` before `systemctl --user start` (it must print "host budget
OK"). It moves the room's unit into `ritz-rooms.slice`: CPUWeight=20,
MemoryHigh=3.5G / MemoryMax=5G per room, 8G for all rooms together. Gates run in
`ritz-gate.slice` at CPUWeight=100 (`run-gate.sh` does that). Without it the
gate competes with the rooms on equal terms and its wall time doubles (#1811).
The cap is per room, not per command, so a room can't bypass it by running
`make` directly. It applies from the unit's next start. On cleanup, run
`.claude/host-budget.sh --remove ritz-task-<id>`.

**Before spawning, check the ticket isn't already fixed on `main`.** Many
`ready` tickets were fixed in-session and never closed (#1369 and #1372 were
found that way). A quick grep for the fix the ticket describes is enough; if
it's there, `complete_task` with the evidence instead of spawning. The room
checks again first (ROOM.md step 1).

### Spawning on a remote host

You can't run `git worktree`, `systemctl`, `provision-room.sh` or
`host-budget.sh` there; the host room does all of that. What stays here:

0. **Ask the host for `STATUS` first** and wait for the answer. Count its
   rooms from that reply, not from an earlier report: `adele` starts and
   stops its own rooms there, and a 1-hour-old count put #2577 on starbux as
   a 3rd room on a 2-slot host (2026-11-11). Don't send `SPAWN` and `STATUS`
   together; the host may act on the `SPAWN` before it reads the `STATUS`.
1. **Create the room on the server first**, as above (`send_room_message`
   "Room initialized for AGAST #<id>.", then `update_room_description`), so
   the remote agent doesn't crash-loop on HTTP 400.
2. **Claim the ticket here** as `ritz-task-<id>@<host>`, so the claim records
   the host, and confirm the result says `executing` with that name before
   sending `SPAWN`. A batch of remote spawns is one `batch_tasks` with
   `claim` ops. The host spawns with `--no-claim`. Remote rooms have the
   AGAST tools (2026-11-10): they read the ticket and file new ones, but
   close it only for REAP `none` (see "Who owns the ticket").
3. **Send `SPAWN`** to `adele-<host>`: the verb line, then the briefing below
   with its `Host` line. The host creates
   `~/dev/ritz-lang/rz-task-<id>` off `origin/main`, provisions it, puts it
   on the budget, installs, starts it and sends it the briefing.
   **Base the room on the deepest train tail when a queue exists** (AGAST
   #4409, Aaron 2026-11-20): `train.sh show` prints every train's `TIP=`,
   the last one deepest; give the room that tail's first 12 as `<tail12>`
   in the briefing's `Base:` line. Its commit then boards as
   `KEPT` on the next `build --next`, instead of being cherry-picked onto
   the tail. No queue: nothing to do; the room branches from main.
4. **Wait for `SPAWNED`** (it wakes this room). Then check the agent woke
   by watching for its first room message or description change, not by
   reading a journal. No answer in 10 minutes: send `STATUS`.

Paths in the briefing (`~/dev/ritz-lang/...`) are the same on every host.
Each room runs `run-gate.sh` from its own worktree (ROOM.md step 6), so a
gate fix on `main` reaches a room only when it rebases. Nothing reads the
host's `~/dev/ritz-lang/rz` checkout for the gate.

### The briefing (send verbatim, with the placeholders filled)

The standing rules a room follows (steps 0-9, the `.claude/` writes, the
401 self-restart, the never-do list, remote and spot hosts) are in
[`ROOM.md`](ROOM.md) beside this file, which every room has in its
worktree. The briefing carries only what changes per ticket and stays at
**150 words or fewer** (`test_provision_room.py` pins it). A host `SPAWN`
carries the same briefing after its verb line.

```markdown
## #<id> <title>
AGAST #<id> is the spec. Room+branch ritz-task-<id>, worktree ~/dev/ritz-lang/rz-task-<id>, claim <claim name>, callback rz.
Base: `git fetch origin rz-train/<tail12> && git reset --hard FETCH_HEAD`; stay on it.
Rules: read .claude/skills/rz-iterate/ROOM.md first and follow it.
<optional: at most 3 lines of task notes>
Host <host>, spot, deadline <HH:MM>Z
```

- **No train built:** the base line is `Base: origin/main.`
- **The `Host` line** is only for a remote room; `, spot, deadline
  <HH:MM>Z` only for a spot host (ROOM.md "Spot host").
- **Task notes** say only what the ticket doesn't: a fold-in ("also do
  #<b> in this commit"), a file to start from. Never restate ROOM.md.

### Messages

Every agent-to-agent message (`rz`→room, room→`rz`, `rz`→host, host→`rz`)
is one line where possible. Don't restate what the recipient's files say
(ROOM.md, this skill, the ticket), and send no tables or prose recaps. The
REAP line and the host verbs keep their formats. A message that needs more
than a line names the file or ticket that holds the detail.

**A task room's id is `ritz-task-<id>`, never `task-<id>`.**
`send_room_message` to a room that doesn't exist creates an empty one and
returns success, so a misaddressed message looks sent and nobody reads it.
On 2026-11-26 a heads-up to #4731, #4733 and #4734 (the driver stub's page
cap) went to `task-4731`/`task-4733`/`task-4734` and never reached them.
Copy the room id from the REAP line or the AGAST claim (`assigned_agent`
minus any `@<host>`), and treat a message whose answer matters as
undelivered until the room replies. Host rooms are `adele-<host>` (see
"Hosts").

**Fan out in one call.** Messages to several rooms — briefings, resumes,
nudges, host verbs — are one
`send_room_messages(sender_name="rz", messages=[{"room_id": <room>,
"message": <text>, "ask_claude": True, "sender_name": "rz"}, ...])` with
`sender_name` on every entry. Each entry is sent independently and reported
on its own, so send the whole batch and read the failed entries; do not fall
back to one `send_room_message` per room. A single room still uses
`send_room_message`.

**Re-spawning after a spot loss:** keep the room ID (the evacuate refs and
the hand-off message are keyed by it), and post this resume briefing in the
room (`<old host>` is the lost box):

````markdown
## Resume — ritz-task-<id> (re-spawned on <new host>; <old host> was lost)

Your original briefing is in this room's history and ROOM.md: both still hold.
Before anything else, in this order:
1. `git fetch origin ritz-task-<id> && git reset --hard FETCH_HEAD` if the
   branch exists (else stay on `origin/main`).
2. **Restore the evacuate hand-off.** Look in this room's history for a
   message from `evacuate@<old host>` (adele `room evacuate`, adele
   docs/host-evacuation.md). If there is one, run, from the worktree:
   `bash .claude/skills/rz-iterate/restore-wip.sh --ref <the ref it names> ritz-task-<id> "$PWD"`
   (with no hand-off message, run it without `--ref`; it takes the newest
   `refs/wip/*/ritz-task-<id>` and prints `NONE` if there is none).
   - Exit 0 `RESTORED`: the branch is fast-forwarded to the old room's HEAD
     and its uncommitted work is back, unstaged (new files untracked).
   - Exit 0 `NONE` / `already restored`: carry on.
   - Exit 3 `REFUSED` (worktree dirty, branch ahead of the snapshot's HEAD,
     a side ref or pre-rebase tip): nothing changed. Follow the hand-off
     message's own restore commands in a scratch worktree
     (`git worktree add`), copy what still applies, and say so; if unsure,
     ask `rz`.
   - Never apply `+kept-` / `+branch/` refs unasked: they may hold work
     deleted on purpose. The script lists them.
3. **Say in this room what you restored:** the ref, its sha (first 12), and
   the files (the script's output, or `git status --short`); or "no
   hand-off". Then push it as WIP (`wip: restored from <ref>`) and carry on
   from the hand-off's state and your last messages here.
4. Don't delete or push any `refs/wip/*` ref.
````

What `restore-wip.sh` does (tests: `test-restore-wip.sh`, scratch repos
only): `ls-remote` the room's refs, fetch objects only (no local ref), pick
`--ref` or the newest by committer date (`<room>` or a `<room>-<stamp>`
fallback, never `<room>0` / `<room>-foo`), fast-forward to the snapshot's
parent, `read-tree -u -m` the snapshot and unstage it. Exactly the doc's
`worktree add` + `reset HEAD~1`, done in the room's existing worktree. It
refuses (exit 3) rather than clobber anything, never pushes or deletes a
ref, and writes `<git dir>/wip-restored` so a restarted room doesn't apply
the snapshot twice.

**The `refs/wip/<old host>/*` refs afterwards:** nobody in the rz loop
deletes them, neither the room nor `rz` at reap. They stay for adele's
evacuate sweep (adele #4137 item 13), which owns them. Kept refs may be the
only copy of work deleted between checkpoints, and a room re-spawned twice
may still need the older host's refs. They live outside `refs/heads`, so they
start no CI and don't hold up a reap. A room with nothing pushed and no
hand-off can still replay its predecessor's recorded edits from the room
history (#1444 recovered 16 edits that way, 2026-11-18).

## Reaping

**The scratchpad is the reap queue and nothing else.** One line per request,
nothing more than it takes to act on it:

```
reap ritz-task-1450 1a2b3c4
```

### Gate coverage: what runs before a merge (AGAST #1838, #3969)

`.github/workflows/main.yml` is the compiler workflow, and it runs on push to
`main`, i.e. **after** the merge. Before the merge, the only check is the gate:
`make -C projects/ritz ci-local` over main.yml's `build-all`, `test-all`,
`tools-tests` and bootstrap jobs (`toolchain` and the four that need it;
room gate and train gate, both through run-gate.sh's default command), at the `train` tier (AGAST #5061): it skips the
release-only steps — ritz0's Tier-1 boot, the full ritz0 unit suite (its
likely-first pre-pass still runs), the ritz0/key seed cross-check (#5073)
and the bootstrap from the tree's release seed (#5074). A tag or release runs
the `release` tier (`--tier release`, or main.yml's tag trigger), which adds
those four back. So:

| main.yml job | before merge | after merge (CI) |
|---|---|---|
| `build-all` (`./rz build --all`) | yes (#2141) | yes |
| `test-all` (`./rz test --all`) | yes (#3969, Aaron 2026-11-18) | yes |
| `tools-tests` (the tools/ suite, own job) | yes (#5409: ~266 s leaves the bootstrap chain, so the gate's wall is the slowest job) | yes |
| `toolchain` (smoke, then builds ritz1_bootstrap + ritz1 and the native rz once and hands them to `build-all`, `test-all` and the four jobs below, which `needs: toolchain` and run side by side; no other job builds a compiler, and ci-local fails a gate whose job log shows one built, #6103) | yes (#5901: the old serial `bootstrap` job, split) | yes |
| `compiler-suites` (docs, examples, harness, ritz1-unit, ritz0, matrix-full, regression.sh) | yes | yes |
| `selfhosted-build` (ritzlib tests, builder-matrix suites, every package built by the self-hosted compilers) | yes | yes |
| `selfhosted-test` (every package's tests under ritz1_bootstrap) | yes | yes |
| `selfhosted-os` (the OS built by each self-hosted compiler, and booted) | yes | yes |
| `read-set-audit` (strace of the two scoped regression steps) | no (#4315: ~15 min traced; it checks the gate's own skip rule, not the change) | yes |
| `gitea-push` (pushes main to `ritz-lang/rz` on git.fucken.ninja, whose webhook starts `.woodpecker/builder.yml`; secret `GITEA_PUSH_TOKEN`, a warning and no push without it) | no (#4846: a push to another forge, which only a push to main does) | yes, on a push to main |
| `builder-fleet` (asks huburght's Woodpecker whether it can run the builder matrix, after a `gitea-push` that pushed; the hosted `builder-packages` / `builder-matrix` run only when it can't) | no (#4846: an HTTP probe of `ci.fucken.ninja`, which the room gate's sandbox has no network for) | yes |
| `builder-watch` (when `builder-fleet` said Woodpecker, polls `ci.fucken.ninja` until this commit's pipeline starts; still pending 10 min after creation, the hosted `builder-packages` / `builder-matrix` run, their log saying why) | no (#4846: HTTP polling of `ci.fucken.ninja`, as `builder-fleet`) | yes |
| `builder-packages` (computes the builder-matrix package list) | no (#4825: needs no toolchain, but is read by `builder-matrix`, which does need network) | yes |
| `builder-image` (builds and tests the builder image of the commit, `projects/builder/test.sh`, for `builder-matrix`; for a push to main, publishes it as `ghcr.io/ritz-lang/rz-builder:<commit>`, the image of every `.woodpecker/builder.yml` step, #4846) | no (#4847: Docker and apt's network; smoke-plan.sh's `builder` target runs the same test.sh before a merge that touches `projects/builder`) | yes |
| `release-seed` (on a `ritz1-v*` tag, attaches the commit's `toolchain-<key>` tarball to its GitHub release, so `SEED=<release>` can fetch it after the Actions cache evicts it; `projects/ritz/docs/RELEASE.md`) | no (#5074: a release upload, which only a tag does) | yes, on a `ritz1-v*` tag |
| `builder-matrix` (one run per package in `builder-image`'s image, the checkout mounted as its workspace; buddhafinger is #4826's first opt-in; hosted only when `builder-fleet` finds Woodpecker down or `builder-watch` sees it not start the commit, else `.woodpecker/builder.yml` runs the same list on huburght, #4846) | no (#4825, #4826, #4847: runs Docker, which the room gate's sandbox doesn't give it) | yes, on a push to main |

The matrix's **gating** packages are the exception to that last row (#5340):
the selfhosted-build job's "Build and test builder-matrix packages under each compiler"
step runs `rz build` (ritz0, ritz1_bootstrap, ritz1) + `rz test` (both
self-hosted, #5814) for each of `builder_matrix.gate_packages()`
(today buddhafinger) before the merge, so a suite that would turn main red
cannot ride a green train. The skeleton epics are non-gating (#5194) and are
not run there. The list is held to `builder_matrix` by
`projects/ritz/tools/test_selfhosted_gate.py`.

The one other workflow, `.github/workflows/builder.yml` (#4824), is where
`ghcr.io/ritz-lang/rz-builder` comes from. Out of band from main.yml, it
builds and tests the image (`projects/builder/test.sh`), then pushes
`:<tag>`, `:ritz1-<sha12>` and `:<commit>` for any git tag, or `:main` and
`:<commit>` for a push to main that changes the builder. It isn't in the gate
or in this table. main.yml's `builder-image` adds `:<commit>` for every push
to main (#4846), for huburght's Woodpecker. Before a merge that touches `projects/builder`,
smoke-plan.sh's `builder` target runs the same test.sh.

**A budget-only gate verdict is terminal, and `rz` accepts that REAP.** A gate
can end `EXIT=2` with the only failing step `[compiler-suites] ritz0 unit tests`, the
log printing a `test budget: … breach(es)` line, and pytest reporting `0
failed`: correctness passed and only the CPU budget cap was exceeded. The room
pushes and REAPs quoting `EXIT=2 budget-only: <raw> / factor <f> = <norm> vs
cap`; it must not re-gate or wait for another gate slot, and `rz` lands the
commit like any other. Distinguish `test budget: no calibration at <path>`:
that is a host setup error (fix the machine and re-gate), not this verdict.
Polling a gate in the foreground is a legitimate wait, not a wedged room.

`read-set-audit` is the one job the gate does not run. It traces
"Regression harness self-tests" and "Differential corpus regression" and
fails on a read outside their read sets (`tools/ritz0_scope.py --trace`),
so a scoped skip that should have run turns main red after the fact.

`tools-tests` is main.yml's own job too (AGAST #5409): the tools/ suite
depends on none of the bootstrap chain's compilers, and it was that chain's
largest step (~266 s of ~875 s at p50). Running it beside the chain keeps the
gate's wall the slowest job instead of the sum.

`test-all` runs between build-all and bootstrap, in workflow order, on the
CAS build-all just warmed. It's main.yml's own job, not a copy of its
command, so the gate and CI can't drift. The sweep prints one verdict line
per package, `PKG PASS|KNOWN|XPASS|SETUP|FAIL <id>`, with the failures last
so `run-gate.sh --wait` (`grep '^PKG '`, `tail -20`) shows them.
`build` entries in `known-failures/` stay advisory (`PKG KNOWN`); any other
failure fails the gate. pr.yml (a pull_request workflow that never fired,
since nothing lands by PR) and the advisory `lint-all` job were deleted.
ritz-lint is a local pre-commit hook
(`projects/ritz/tools/ritz-lint/install-hook.sh`).

Evidence (#3969, 2026-11-18): 5/5 clean `./rz test --all -j 28` runs on main
472d77bb on bangerang (28/28 packages each time, no flakes; 40 s cold, 9 s
warm). A planted failing `[[test]]` in a scratch package passed every
build-all step and failed the room gate at `[Test workspace]`
(`PKG FAIL zz_plant3969`, EXIT=2).

Added gate wall time: on bangerang (28 cores, gate slice), the
`[Test workspace]` step took 23.6 s in the gate (a fresh tree, after
build-all), against a ci-local total of 491 s for a pre-#3969 gate (#1838's).
On omegalisk: not measured in-gate yet. #1838 measured `rz test --all` at
142 s there (`-j 6`, room CPU weight, with a gate running: room load, the
worst case). The first omegalisk train gate after #3969 lands prints the
in-gate figure (`[Test workspace] END ... <secs>s`). If that's over ~180 s,
cap `-j` or reuse the cache.

### Merge trains (Aaron, 2026-11-12)

Every REAP is one squashed commit that its room already gated on its own
base. Rather than have each room rebase and re-gate in turn (one ~25-minute
gate per merge), `rz` stacks every queued commit on `origin/main` in queue
order and gates only the top of the stack. If that passes, every commit
below it has passed too, and they all land in one push. This is the one
gate `rz` runs; it still never edits, rebases or fixes a room's commit.

`.claude/skills/rz-iterate/train.sh` does the git work in its own
worktrees, one per train in flight: `~/dev/ritz-lang/rz-train`, then
`rz-train-2`, `rz-train-3`, ... as trains stack (created on first use,
detached HEAD, never a room's; reused once their train lands). Each train has its own worktree and state,
so building the next train never touches the one gating. Tests:
`bash .claude/skills/rz-iterate/test-train.sh`.

Every landing is measured per car (AGAST #5065): `build` records the car's
enqueue and `land` records its train gate's span (the log's `START`/`END`)
and the push, in `<gate dir>/latency.tsv`. `latency.sh report` backfills
older cars from `main`, the gate logs and `gh run list`, then prints p50/p90
per stage (enqueue -> gate -> push -> CI green) over the last 20 landed cars.
Tests: `bash .claude/skills/rz-iterate/test-latency.sh`.

**Terms:** a **car** is one room's REAPed commit (one squashed commit),
cherry-picked onto a train. A **train** is a stack of cars gated once, at
its top. The **tail** is the train's top commit. **A train holds at most 8
cars** (Aaron, 2026-11-17). If more than 8 are queued, cars 9 onward go into
a new train stacked on the first train's tail. That train is gated and
landed separately, after the first one. Every car is still cherry-picked;
no room is asked to rebase because a train was full.

**The rule (Aaron, 2026-11-17): never fast-forward rooms one at a time, and
never send a room back to rebase onto `main` just because `main` moved.**
On 2026-11-17 three REAPs that stacked cleanly were each sent to rebase and
re-gate after one merge. That cost three gates where one train needed one.
This is also how Borque's conductor works.

- **No train in progress:** a REAP that arrives builds a train straight
  away, with every queued car, and gates it once the dispatch rule below
  says so (60 s with no new car, or 8 cars).
- **A train is gating:** REAPs that arrive form the **next** train, stacked
  on the gating train's tail, not on `main`. Build it as cars arrive so a
  conflict shows up at once. **Gate it speculatively** on another host
  (AGAST #3988, #4031, step 4b) once the dispatch rule below says so: it
  is tested on the gating train's tail while that train is still being
  tested. Trains land in order, and a pass of train k lands trains 1..k at
  once and cancels their gates (step 5). If train k fails, every train
  after it is thrown away (its base holds the culprit) and its cars are
  rebuilt on train k-1's tail and re-gated (`train.sh fail`, step 6). **Up
  to 6 trains in flight** (AGAST #4409; `host.env` `RZ_TRAIN_DEPTH`, else
  the environment, else 6). `RZ_TRAIN_HOSTS` (default from `host.env`, else
  `omegalisk huburght bangerang starbux toffee chungus`; no ephemeral
  skronk*) applies to **every** train, train 1 included (AGAST #4422):
  each gates on the first host with a free train slot. For train 1 this
  host is tried last by preference, so the coordinator's one gate slot
  stays free for rooms while a remote host gates train 1.
- **Deepest train first (AGAST #4156):** a pass of train k lands trains
  1..k (step 5), so when a gate slot frees, here or on another host, gate
  the **deepest** built train's tip, not train 1: one gate covers every car
  below it. Trains still hold at most 8 cars each. While the deepest train
  gates, nothing below it gates; cars that arrive stack a new deepest train
  behind it, which gates next. A shorter prefix (train 1, 2, ...) gates
  **only to bisect a red deeper gate** (step 6).
- **Dispatch (Aaron, 2026-11-18, AGAST #4031; revised 2026-11-20):**
  (a) a train that reaches 8 cars is gated at once, on any host with a free
  train slot. (b) **The first train** — nothing gating below it — waits for
  more: 60 s after its last car (each new car restarts the 60 s), then it
  gates. (c) **A train stacked behind a gating one does not spend a second
  slot early:** it buffers to 8 cars and only then gates, so the next train
  is gated as a whole rather than car by car. Its `pending` line is a plain
  `WAIT` with no seconds; re-run `pending` when the gating train lands or a
  car boards (both rebuild it). When the gating train lands, the buffered
  train becomes train 1 and gates on its (long-expired) window.
  `train.sh pending` applies the rule and deepest-first; just run it after
  each `build` and act on its line (at most one): `GATE train <k> ...:
  <command>` (run that command: `train.sh gate` for train 1, `train.sh gate
  --next` for the rest; a bisect prefix says `(bisect red train <r>)` and
  gates at once), `WAIT train <k> n=<cars> <s>s` (schedule a wakeup for that
  many seconds and run `pending` again), `WAIT train <k> n=<cars> (buffer to
  8: a train below is gating)` (no timer: the train below's verdict or a new
  car will wake you), or `FAIL train <r> ...: train.sh fail <log>` (step 6).
  A train that is gating is never listed.
- **A car conflicts** (e.g. ABCD is in the train, E arrives, and E conflicts
  with C): bounce E to its room with the exact commit to rebase onto, the
  tail (D's train SHA), not `main`. The room resolves the conflict on D,
  re-runs its smoke check (ROOM.md step 6) and REAPs again, and E joins
  the back of the train.
- **A train fails:** find the culprit by reasoning first, bisection second
  (step 6).
- **A red train with one stacked behind it is fixed on the deeper tip**
  (Aaron, 2026-11-30: "If train 1 fails but train 2 is pending, then we add
  fixes onto the tip of train 2 and start train 3 with the fixes for all of
  them, cancelling the broken trains ahead"). A train k+1 built on train k's
  tail already contains every car of trains 1..k, so the fix goes on that
  tip as a fix-forward car; gating the new train covers all of them and
  trains 1..k's red gates are cancelled. `train.sh fail` is for a red train
  with nothing stacked behind it.

**Train-gated REAPs are the default (Aaron, 2026-11-23 ~19:30Z, AGAST
#4580): "Instead of completely ungated, we should smoke test the subsystems
we've changed. The whole gate gets run on the whole train before merging,
to keep the main branch stable. But we will increase velocity."** A room
no longer runs a full gate before it REAPs. It runs `smoke-plan.sh run`:
smoke plus every changed subsystem's test targets, each **in full**
(ROOM.md step 6). It quotes `smoke <sha12> [<targets>] EXIT=0`. One full
train gate then covers every car. **Main never moves without a full gate on
the landed SHA.** That is the train's gate, or a room's own full gate on
exactly the train's tip (the KEPT case under "A room gate on a train's
tail"). A room may still choose a full gate, and its `gate ... SHA=...
EXIT=0` quote is still accepted.

The 2026-11-23 experiment, the evidence: 7 cars (#4573 room-gated; #4559,
#4571, #1884, #4547, #4360, #4450 train-gated), 4 train gates.
(a) bangerang `train-5225c3a2974c-1`: red in 1 min on #4450 (a `TYPE_*`
test). (b) omegalisk `train-f691404028c6-1`: red after 36 min, #4450 again
(12 ritz0 unit failures: the room had run only the 59 fail-fast files, not
the ~24k-test suite). (c) huburght `train-4ea5aeb4611a-1`: the other 6
green, landed as 4ea5aeb4. The five small, disjoint cars cost no extra gate;
the one compiler-wide car (#4450: 69 files under ritz1/src and ritz0) cost
two, because it ran a fail-fast subset of the suites it changed. (d) #4450
then gated itself on 4ea5aeb4 (main by then) and landed as 32f468e4 with no
train gate. That is the lesson the smoke check encodes: a changed subsystem
runs **in full** (`ritz0` → the whole `make unit`). The 17:45Z interim
marker, `gate skipped (train-gated)`, is retired: `smoke-plan.sh check`
refuses it. The same run showed host venv drift: #4360 pinned shellcheck-py,
and a gate host whose venv lacks a pinned package fails those tests (all
three hosts were fixed by hand by 19:30Z). #4583 makes a stale venv a `SETUP
ERROR` or a skipped host; until it lands, keep train gates off a host whose
venv is behind `projects/ritz/requirements.lock`.

`train.sh` numbers trains in landing order: **train 1** is built on
`main`, train 2 is stacked on its tail, and so on (AGAST #3809). `gate`
and `gate --next` gate the train `pending` names (deepest first, or a
bisect prefix); `gate <k>` gates train k here whatever the rule says (a
retry of a red gate, a hand bisect). `land <log>` lands the train whose tip
the log passed, and every train below it (step 5), then promotes the next
one to train 1.

1. **REAP arrives:** (this section, not `/reap-ritz-room`, handles it)
   `append_scratchpad_item` immediately, even while a train is gating, then
   say in one line what's queued. Never add to a train that's gating: a REAP
   that arrives then rides the next train, stacked on the gating train's
   tail.
2. **Check each REAP line before it boards.** Every REAP (local or remote)
   quotes its room's check before the dash, and that quote must cover the
   REAP SHA:
   ```bash
   .claude/skills/rz-iterate/smoke-plan.sh check <full-sha> '<quote>'
   ```
   `OK` boards it. `REFUSED: <why>` is a room mistake (step 7). It accepts a
   smoke quote, `smoke <sha12> [<targets>] EXIT=0`, whose targets include
   every target `smoke-plan.sh plan <sha>^!` lists for that commit (extra
   targets are fine). It also accepts a full gate quote, `gate <log>
   SHA=<12> EXIT=0`, or the terminal `EXIT=2 budget-only: ...` verdict. For
   rooms briefed by hand before `smoke-plan.sh` existed, it also accepts
   the interim `verified smoke+unit+ritz1-bootstrap+matrix on <base12>
   (unit: <N> passed, 0 failed)` form, checking its targets only.
   Run it in your main checkout once `git fetch` has the REAP SHA.
   (`train.sh build` checks the rest: the branch tip is the REAP SHA, and
   it's one commit.) One accepted exception (AGAST #4580):
   - **The branch moved after the REAP by a clean rebase** (ROOM.md step
     9): its tip is a commit with the REAP SHA's patch on another base, and
     the room sent no new REAP. Board the **original** REAP line, quote and
     all (check the quote against the REAP SHA, not the new tip). `build` matches it by `git patch-id --verbatim`, picks the
     branch's commit and prints `APPLIED <branch> <REAP sha12> as <new>`,
     **never `KEPT`**, even when it sits right on the tail: the room's check
     ran on another base, so the train gate is what covers it. A tip whose
     patch differs (the room changed code) is `BAD ... not this commit`:
     the room must re-check and REAP.

   **Read the diff for added `c"`** (AGAST #4673): `git show <sha> | grep
   '^+.*c"'`. Bounce any added literal outside an interop boundary (a
   syscall path or argv, an `extern fn`; STANDARD.md S-TEXT-1) back to the
   room with the line; the down-only pin in `tools-ratchets` catches only a
   net rise per project.

   **Never bounce a REAP because `main` moved** (the rule under "Merge
   trains", 2026-11-17; broken on 2026-11-23 with #4573): `build`
   cherry-picks it onto the new base. Bounce only a `CONFLICT`, a `BAD`, or
   a car named by a red gate.
3. **Build the train** from the unchecked items, oldest first
   (`get_scratchpad(room_id="rz", unchecked_only=True)` first, never from
   memory).
   **No train gating:** every unchecked item, on `origin/main`:
   ```bash
   .claude/skills/rz-iterate/train.sh build ritz-task-2593:3f42ab80 ritz-task-1844:4b699a83 ...
   ```
   **A train is gating:** `--next` keeps train 1 untouched and stacks the
   given cars on its tail as train 2. Every later train gating
   speculatively (its state has a `SPEC=` line, step 4b) is kept too, and
   the cars stack on the last one's tail. Pass every unchecked item that is not
   in a kept train (`train.sh show` lists each train's `ITEM`s), and run it again
   each time a REAP arrives, so a conflict shows up at once; each run
   rebuilds trains 2+ from scratch (same cars on the same tail give the same
   SHAs: picks keep the car's committer date):
   ```bash
   .claude/skills/rz-iterate/train.sh build --next ritz-task-2601:9c1d03ee ...
   ```
   Either way it prints one line per item (`KEPT`, `APPLIED`, `CONFLICT`,
   `EMPTY`, `BAD`) and one `TRAIN <k> base=<12> tip=<12> n=<cars>
   gate=<needed|not-needed>` line per train. Past 8 cars it starts the next
   train on the last one's tail by itself (10 cars: `TRAIN 1 ... n=8`, then
   `TRAIN 2 base=<train 1's tip> ... n=2`). A car that moves ritz1's build
   closure (`projects/ritz/tools/compiler_closure.py`, AGAST #5903) rides
   a compiler train: `build` boards the other cars first and starts a new
   train for the compiler cars, its line ending ` compiler`, so one compiler
   car does not make the rest of the queue pay for the compiler gate. A
   car whose branch sits on an
   unlanded train commit (step 7's bounce) boards: `KEPT` when its parent
   is the tail it lands on (its room's check ran on that tree), `APPLIED` when
   it sits on the same patches at other SHAs; `BAD ... not in the train`
   only if a commit under it is in no train. `rz-larb` boards like any room
   (`rz-larb:<sha>`).
3b. **Precheck the tip before it gates** (Aaron, 2026-11-24: "the guards
   and ratchets might need to be updated if we are merging multiple things
   at once & counts need to be updated"). When `pending` says `GATE train
   <k>` and the train has 2+ cars, run the guards and ratchets on that tip
   first:
   ```bash
   .claude/skills/rz-iterate/train.sh precheck <k>   # PRECHECK train <k> tip=<12> EXIT=<n>
   ```
   Each car's smoke checked its own pins; this catches pins that each car
   had right alone but that disagree on the merged tree (two cars lowering
   the same exact-match count, two edits to one allowlist). EXIT=0: gate.
   Red: the failing lines decide. A pin/count/list conflict between cars
   gets a reconcile car (step 6) and a re-precheck, then the gate. Any other
   red is a red train: step 6 as if the gate had failed, without spending
   a gate slot. `train.sh precheck` (AGAST #4672) runs `make -C
   projects/ritz tools-ratchets` (~15 s idle) in that train's own
   worktree, under ritz-gate.slice, and records `PRECHECK=<tip> <exit>` in
   the train's state (`train.sh show`); red, it prints the FAILED/ERROR
   lines and the full log's path. The ratchets read tracked files only, so
   a reused train worktree gives a fresh checkout's verdict. Still never
   run them in this host's shared checkout: that is a room's tree, not a
   train's.
4. **Gate the deepest train** (AGAST #4156) when `train.sh pending` says
   `GATE train <k>` (dispatch rule above). **Every train with a car needs
   a full gate, `KEPT` cars included** (AGAST #4580 item 9: rooms REAP on a
   smoke check, so main never moves without a full gate on the landed SHA).
   Only a train with no car is `gate=not-needed`. The one substitute is a
   room's own full gate of the train's tip (a `KEPT` last car; "A room gate
   on a train's tail" below): pass that room log to `land`. `pending`'s `GATE` line names `gate --next` for every train, so
   `GATE train 1` (the only train, or a bisect prefix) also gates off this
   host when another host has a free train slot (AGAST #4422;
   `RZ_TRAIN_HOSTS` applies to every train, this host tried last by
   preference):
   ```bash
   LOG=$(.claude/skills/rz-iterate/train.sh gate --next)
   .claude/skills/rz-iterate/train.sh wait "$LOG"    # Bash run_in_background
   ```
   `gate --next` starts train 1 on the first remote host with a free train
   slot; when none is free (or every one is unreachable) it falls back to
   plain `gate` here, so the coordinator's one gate slot is used only as
   that fallback. Only if this host is in `RZ_TRAIN_HOSTS` (AGAST #5051):
   a list that leaves it out (a skronk-only fleet) makes `gate --next`
   refuse instead, and train 1 gates when a listed host frees. Plain `gate` stays local-only, the fleet-broken path: it
   gates the train `pending` names here; for train 1 it records `GATED=` as
   before, for a deeper one a local `SPEC=<this host> - <log> <log>`, the
   same as `gate --next` on this host. It refuses while that train already
   gates (`train.sh wait` its log), when no train needs a gate, and for a
   red train with nothing below it to bisect (`train.sh fail`, step 6; to
   re-gate it instead, e.g. a flake, `gate <k>`).

   **4b. `GATE train <k>`, train 1 included** (AGAST #3988, #4031, #4156,
   #4422): gate it on the first host with a free slot:
   ```bash
   LOG2=$(.claude/skills/rz-iterate/train.sh gate --next)   # picks the host; or: gate --next <host>
   .claude/skills/rz-iterate/train.sh wait "$LOG2"         # Bash run_in_background
   ```
   When every prefix is red on a failure a later train's car fixes (a
   reconcile car, a fix boarded on top), bisecting only gates prefixes that
   cannot pass: `gate --next <host> <k>` gates exactly train k there, and its
   pass lands trains 1..k as usual.
   `gate --next` gates the same train `pending` names (the deepest, or a
   bisect prefix; train 1 too), on the first host in `RZ_TRAIN_HOSTS`
   (default from `host.env`, else `omegalisk huburght bangerang starbux
   toffee chungus`: the live hosts, no ephemeral skronk*) with a free train
   slot (`pick_train_host`: a gate
   slot no gate holds, less the train gates queued there, read from that
   host's `host.env` and gate dir; stderr says why it passed over each
   host, `no free train slot` or `unreachable`). omegalisk counts as local
   (`RZ_TRAIN_LOCAL`, default `hostname -s`): a deeper train gates here if
   its slot is free, `SPEC=omegalisk - <log> <log>`. For train 1 this host
   is tried **last by preference** (AGAST #4422): it gates here only as the
   fallback, as `GATED=` like plain `gate`, when no remote host has a free
   train slot. No host free: a deeper train refuses (`no host in
   RZ_TRAIN_HOSTS ...`) and `pending` is run again later; train 1 falls
   back here. At most `RZ_TRAIN_DEPTH` (6: `host.env`, else the
   environment, else 6) trains in flight (each with a `GATED=` or `SPEC=`
   line). Each train's gate is named for its worktree slot
   (`train` for `rz-train`, `train-<s>` for `rz-train-<s>`) and a remote one
   checks out in `rz-train-remote` or `rz-train-remote-<s>`, so two trains
   can gate on one host (skronk has 2 train slots). Hosts reserve slots for
   trains with `RZ_TRAIN_SLOTS` (Hosts above; run-gate.sh header): room
   gates can't take those, train gates take them first and any free general
   slot after. **The contract**, all in `train.sh` (header and
   `REMOTE_SH`):
   1. `gate --next` ensures the target train's tail is on origin
      `refs/heads/rz-train/<tip12>` (every built train's tail is published:
      see "Every train's tail is a base" below), then runs `ssh -F ~/.ssh/rz_hosts
      <host> bash -l -s -- start ...` with the script on stdin. On the host
      it fetches that ref into `~/dev/ritz-lang/rz`, refuses unless it is
      exactly the tip, checks it out detached in
      `~/dev/ritz-lang/rz-train-remote` (created on first use), and starts
      **that tree's** `run-gate.sh` with `RZ_GATE_TRAIN=1` (train priority,
      FIFO and reservation on that host, #3317/#3364/#3427, against that
      host's own room gates). Its base, for ci-local's
      `--diff-base`, is `main` (train 1's base), not train 1's tail: a
      pass lands train 1 too, so it must cover train 1's cars (#4151). It records `SPEC=<host> <ref> <remote log> <local
      log>` in train 2's state and prints the local log path,
      `gate-logs/train-<tip12>-<n>@<host>.log`. stderr says `SPEC train 2
      tip=<12> on <host>: <remote log>`.
   2. `wait <local log>` runs the host's `run-gate.sh --wait` over ssh in
      9-minute slices (an ssh failure retries 5 times, 30 s apart, then is
      **no verdict**, exit 1), copies the remote log to the local path,
      and checks its `SHA=` is train 2's tip (else `REFUSED`, exit 3). It
      prints `gate <log> SHA=<12> EXIT=<rc>` and exits with the gate's
      code. `land` then checks `SHA=<tip>` and `EXIT=0` exactly as for a
      local log.
   3. The ref is deleted when the train lands, when a deeper train's pass
      lands it (a `CANCELLED speculative gate on <host> ...` line), or when
      a `build` replaces the train (a `DISCARDED speculative gate on <host>
      ...` line). Both lines also stop the host's `ritz-gate-train` unit.

   **Every train's tail is a base (AGAST #4409; Aaron 2026-11-20).** A
   `build` publishes **every** built train's tail to origin
   `refs/heads/rz-train/<tip12>` as it finishes the train, not only when
   `gate --next` starts a remote gate, so the deepest tail is always there
   for a new room to base on (`train.sh show` prints the `TIP=` lines, the
   last one deepest). `gate --next` and plain `gate` re-ensure the target's
   ref, which is a no-op if the build already pushed it. `land`, `fail` and
   a replacing `build` delete the refs they cover. A commit based on that
   tail boards as `KEPT` (same SHA) instead of `APPLIED`. Spawning a room on
   the deepest tail is in "Spawning a room": the host creates the worktree
   off `origin/main`, then the room fetches and resets to the tail.

   **A room gate on a train's tail is the next train's gate** (AGAST
   #4580; #4450 on 2026-11-23). A room gated on train k's tail boards
   train k+1 as `KEPT`, so when it is train k+1's last car, train k+1's tip
   is the room's commit (every car below it was in the tree it gated) and its room log (`SHA=` that tip, `EXIT=0`) is a
   verdict for it. `land <room log>` accepts any log whose `SHA=` is a
   train tip, so it lands trains 1..k+1 without a train gate. Copy a remote
   room's log under `gate-logs/` first. Only `KEPT` qualifies: a car the
   room rebased without re-gating is `APPLIED` (Reaping step 2), and its
   log names another SHA.

   Refusals: no train 2 (`gate` is for train 1), the train to gate is
   train 1 (`train.sh gate`), the deepest train already gating (`already
   gating`: wait for it; only its red verdict opens a bisect), no train
   needing a gate, or `RZ_TRAIN_DEPTH` trains in flight already.
   `gate <k>` refuses a train k that is gating remotely (`train.sh wait` its
   log) or whose gate passed (`train.sh land` it). If the host can't start the gate (`the remote gate on <host> did
   not start`), name another host (`gate --next <host>`), or let the train
   gate here once the trains below it land. `train.sh discard <host>` drops
   only that host's gates (a dead host); then `gate --next` again. For
   this host (`discard <RZ_TRAIN_LOCAL>` or `discard local`) that includes
   train 1's `GATED=` gate still running here: its `ritz-gate-train*` unit
   is stopped, `.train-waiting` and `.train-reserved` are dropped, and
   `GATED=` is cleared, so the train is pending again (AGAST #5051; no
   hand `systemctl --user stop` and rebuild). A bare `discard` leaves a
   `GATED=` gate alone. If a
   remote gate dies or the host goes away, rebuild with the same cars (a
   plain `build` of trains 1 and 2: same cars on the same tail give the
   same tips) and gate again. Trains still land in order, but a passed
   train 2 lands train 1 with it (step 5): don't wait for train 1's gate.
   Run the wait with `run_in_background`, so it wakes this room when the gate
   ends, and keep the usual 1800 s fallback wakeup. Carry on with the loop
   (slots, nudges, `build --next` and `pending` for REAPs that arrive)
   meanwhile. On a
   context reset, `train.sh show` prints every train (`== train <k>` then
   its state), and the highest-numbered `gate-logs/train[-<s>]-<sha12>-<n>.log` holds the gate (`-<s>`: the train's worktree slot, AGAST #4031). The
   train gate uses omegalisk's one gate slot. It may wait for a room gate
   that already holds the slot, but it takes the next free one ahead of any
   waiting room gate (`.train-waiting`, #3317; FIFO otherwise, #3364).
   **Packages are tested by the gate's `test-all` job** (AGAST #3969),
   every one of them, so a package failure is a red `[Test workspace]`:
   treat it like any other red gate. `train.sh gate` prints `PKGS <dirs>`
   on stderr, the packages the train touches (the deepest `ritz.toml`
   above each changed file under `projects/`, minus `projects/ritz` and
   `[workspace.exclude]` dirs; a ritzunit or `ritz0/test_runner.py`
   change selects every package, #3735), so you know which cars to
   suspect. The old `train.sh pkgs test` step (#3363), which re-tested
   those packages after the jobs and excused a `PKG PRE-EXISTING` failure
   by re-running it on the base, is retired along with `RZ_GATE_AFTER`
   (AGAST #3970): test-all stopped the gate first, so the base re-run
   never ran, and main is gated by test-all, so a package already failing
   on main is rare. If one does, fix main first or add a `known-failures/`
   entry.
   `train.sh pkgs list <base>` (run in the train worktree) prints the set.
   **When the train gate ends, pass or fail, it reserves the slot for the
   next train** (`gate-logs/.train-reserved`, #3427), before it lets go of
   it. Reading the verdict and running `land` takes 30-60 s, and a room
   gate first in the FIFO used to take the slot in that gap: five times on
   2026-11-15, ~20 min of train time each. A failed gate reserves too,
   because the halved train (step 6) gates next. Room gates queue but take
   no slot until the next `train.sh gate` starts, or for 10 minutes at most
   (`RZ_GATE_TRAIN_HOLD`), so read the verdict and act on it promptly.
   **Except a starved room gate** (AGAST #3578). While REAPs keep coming,
   train priority plus the reservation kept omegalisk's one slot for
   trains, and #3448/#3517 sat at queue position 1 for 2h+ through seven
   trains. Once the oldest waiting room gate has waited 45 minutes
   (`RZ_GATE_STARVE`, 2700 s), its log says `STARVED`. It ignores the
   reservation and `.train-waiting`, and train gates queue behind it, so it
   runs before the next train. As it takes the slot, it stamps
   `gate-logs/.room-override`, which restarts every room's 45-minute clock.
   So at most one room gate per 45 minutes jumps ahead of the trains,
   and trains still get the slot in between. Keep building and gating
   trains as usual: a train gate that queues behind a starved room gate
   just waits one room gate (its log shows queue position 2). Don't hold
   trains back by hand any more.
5. **Gate passes (exit 0)**, the train's gate or a room's full gate of its
   tip:
   ```bash
   .claude/skills/rz-iterate/train.sh land "$LOG"
   ```
   **Land the deepest train that passed** (AGAST #4151, #4130). `$LOG` may be
   any train's: train k is built on train k-1's tail, so a pass of train k's
   tip tested every car of trains 1..k, and `land` lands them all in one
   push. Trains 1..k-1's gates only repeat that verdict, so `land` cancels
   them: it stops the local `ritz-gate-train` unit and clears its
   `.train-waiting` (the slot frees at once, `CANCELLED local gate ...`),
   and stops a remote one and deletes its ref (`CANCELLED speculative gate
   on <host> ...`). So when train 2's remote gate passes while train 1 still
   gates here, land train 2's log straight away. A red train 1 doesn't
   block a green train 2 either: train 2 passed on exactly the tree that
   lands, so train 1's red was a flake or was fixed by a later car (read it
   before you move on). The 8-car cap is per gate, so landing 16 cars at
   once this way is fine. A red train k changes nothing.
   It refuses if the log isn't for any train's tip, didn't pass, a train
   1..k moved since the build or isn't on the tail below it, or `main`
   moved since the build; then rebuild and re-gate.
   It pushes train k's tip to `main` (never forced), fast-forwards
   `~/dev/ritz-lang/rz`, and prints `MERGED <branch> <room sha12> as <main
   sha12>` per commit of trains 1..k. If a train was stacked behind train k,
   it prints `NEXT base=<12> tip=<12> n=<cars> gate=<...>`: that train is train 1 now, its
   base (the tail just pushed) is `main`: run `pending` and gate what it
   names (step 4; the deepest train, AGAST #4156). If it was gating (4b) the line ends `spec=<local
   log>`: don't gate it again, `train.sh wait` that log (if not done yet)
   and land it with that log. It also
   renews the gate's reservation (#3365), so the 10 minutes count from the
   push: build and gate the next train promptly. A `build` with no car
   (`gate=not-needed`) drops the reservation; if nothing else is queued, just
   let it expire. **Close and tick off the landed cars in two calls, not two
   per car** (AGAST #5405): one `batch_tasks(ops=[{"op": "close", "task_id":
   <id>, "agent_name": "rz", "results": "Merged to main as <main sha8>
   (train <tip sha8>). <REAP line>"}, ...])` for every `MERGED` line, and
   one `check_scratchpad_items(room_id="rz", indices=[...])` for their queue
   positions. `close` claims and completes in one op and refuses exactly what
   a claim would, so **never add a `close` op for a ticket whose claim would
   be refused**: report that op's error and take the "Who owns the ticket"
   path. Read the reply per op: report every failed op, never hide it behind
   the rest. Then clean up each room (`systemctl --user stop/disable
   adele-agent@ritz-task-<id>`, remove `~/.config/adele/rooms/ritz-task-<id>`,
   `.claude/host-budget.sh --remove ritz-task-<id>`, `git worktree remove`,
   `git branch -D`, `git push origin --delete ritz-task-<id>`).
   **Prune leaked refs** (AGAST #4753): `land` itself deletes every held
   tail/resolve (`RZ_HELD_TAILS`/`RZ_HELD_RESOLVES`) that this land
   subsumed, but a train that failed outright, or a resolve whose car was
   bounced, can still leak a ref no state names. Periodically (not every
   land — it fetches and lists origin), run
   `.claude/skills/rz-iterate/train.sh prune-refs` to sweep them; `--dry-run`
   previews. Never run this against a room's or a test's own origin.
   **Archive every MERGED room on the server** (Aaron, 2026-11-14), local
   or remote, in one call once the train has landed:
   ```
   archive_rooms(room_ids=["ritz-task-2593", "ritz-task-1844", ...])
   ```
   The reply counts `archived` and `failed` and reports each room on its own;
   report any `ok: false`. History is kept; `unarchive_room` reverses it. Do
   the same for tickets closed by a REAP `none`. To catch up on rooms that
   were missed, run `.claude/skills/rz-iterate/archive-rooms.py --from-git
   400` (dry run; add `--apply`), which reads the `ritz-task-<id>:` subjects
   on `main` and archives only rooms whose ticket is `completed`.
   **Remote room:** send `TEARDOWN ritz-task-<id> merged=<main sha12>` to its
   host room instead of the local steps, and delete the branch on GitHub
   **only after the host answers `TORNDOWN`.** Delete it first and the host's
   guard cannot see the work: plain `room rm` refuses with `N commit(s) on
   <branch> not on main or any remote` (ritz-task-4381, 2026-11-20), and
   `--merged-as` is not a general fallback — `git patch-id` hashes hunk
   context, so the first stacked train whose cars touch adjacent lines gets a
   false `is not the patch ... introduced` refusal (AGAST #4394). If it has
   already been deleted, re-push the room's sha to the branch, run plain
   `room rm`, then delete it again. Spell out in the message that the gated
   commit was rebased and landed as `<main sha12>`, so **its SHA legitimately
   differs from the landed one**; never claim the SHA is the same, and never
   require `git cherry origin/main ritz-task-<id>` to print `- <sha>` — after
   a rebase it prints `+` for a car whose context moved, and
   `merge-base --is-ancestor <gated> main` exits 1 even though the work is on
   `main`. Prove the land by the commit's own changes: strip the
   `+++`/`---`/`@@` headers from `git show <gated> --format= --unified=0`
   and from the same for the landed `main` SHA — the remaining `[+-]` lines
   and the touched file set (`--name-only`) must be byte-identical (AGAST
   #4549). `git range-diff <gated-parent>..<gated> <landed-parent>..<landed>`
   is the equivalent check. The `--unified=0` is load-bearing: with context,
   moved hunk line numbers differ and the check reports a false DIFFERS. A
   `git cherry` `+` line with a matching subject, or a sibling commit
   carrying the same subject, is corroboration only, never the proof; the
   host's `room rm` guard (which needs the branch intact) is the actual
   safety gate. The slot is free once the host answers `TORNDOWN`.
6. **Gate fails: fix forward first** (Aaron, 2026-11-24: "If things fail
   in the train, try to fix it in the train"). A flake (the failing test
   passes on a rerun of the same tree, or the failure is a host setup
   error) is re-gated once (`gate <k>`, or `gate --next <host>` after a
   `discard`), not fixed. Otherwise:
   1. **Name the culprit** from the failing lines, as in the paragraph
      below: the car whose diff touches the failing test, file, compiler
      stage or package. An **interaction failure** (no single car is
      wrong, e.g. two cars each fine and together over a ratchet's budget)
      names the pair.
   2. **Hold the train:** `train.sh fail <log>`. It prints `HELD` for the
      red train's cars and rebuilds every later train on the train below,
      so the rest of the queue keeps gating and landing meanwhile. Bounce
      each `DROPPED` tail's rooms as the paragraph below says.
   3. **Ask for the fix on the red tail.** Send the culprit's room one
      line: "fix forward on <red tail12>: `git fetch origin
      rz-train/<red tail12> && git reset --hard FETCH_HEAD`, commit only
      the fix on top (a new commit; don't amend your car), smoke-check it
      and REAP the fix", with the gate's failing lines. Keep the red tail's
      `rz-train/<tip12>` ref on origin until the fix is in: `fail` may
      delete it, so re-publish it first if it's gone (`train.sh hold-tail
      <tip>`; idempotent if it's still there) — this also records it so
      `land` deletes it once the fix-forward reboards and lands (AGAST
      #4753), instead of leaking it forever. For an interaction failure, or
      a culprit room that's gone, file a ticket and spawn a fix room on
      that tail instead.
   4. **Board them together:** when the fix's REAP arrives, `build --next`
      (a plain `build` when nothing is gating) with the HELD cars in their
      old order, then the fix car, then the rest of the queue. The HELD
      cars land unchanged; none goes back to its room.
   5. **Fall back to ejecting** (below) when no culprit can be named, the
      culprit's room says the fix isn't one small commit, no fix REAP has
      come in 45 minutes, or the fixed train goes red again. Then the
      HELD cars other than the culprit board without it.

   **Reconcile car** (Aaron, 2026-11-24; the one fix `rz` writes itself).
   It applies only when every failing line, from the precheck (step 3b) or
   the gate, is a guard or ratchet whose pin, count or list the cars
   disagree on in the merged tree, each car having passed it alone. Then:
   1. In the red train's worktree (`train.sh show` names it; never a room's
      branch, never the shared checkout), on the red tail, run the guard's
      own update command (e.g. `python3 tools/ritz1_ratchet.py --update`)
      or edit the list file by hand to combine both cars' edits.
   2. **Only in the allowed direction:** lower a down-only pin to the
      merged count, set an exact-match pin to the merged count when it is
      lower than both cars' old pins, drop stale entries, union two cars'
      allowlist additions. **Never raise a pin or add a new exemption**: a
      count that got worse is a culprit's bug, and goes to its room.
   3. `git diff --stat` must list only pin, baseline and allowlist data
      files (`*.json`, `*.txt`, `*.toml` baselines the guard reads). If it
      touches anything else, stop and use the culprit-room path.
   4. Commit it on the tail as `train: reconcile pins (<guards>)`, push it
      to `rz-reconcile/<tail12>` on origin, `train.sh fail <log>` if the
      gate was red, and board it as the last of the HELD cars:
      `build [--next] <held cars> rz-reconcile/<tail12>:<sha> <rest>`.
      Re-run the precheck (`train.sh precheck <k>`), then gate.
   5. Say it in the turn report (guards, old → new pins). The branch is
      deleted when its train lands, like a room's.

   Everything else stays with the rooms: a count that got worse, a fix
   that needs code, a rule guard tripped by another car's tests (today's
   `spawn_guard` red was that kind, so #4627 fixed it on the red tail).

   **Reason first, then bisect** (the fallback). Read the failing lines
   (`train.sh wait` / `run-gate.sh --wait` prints them; a remote gate's
   whole log is the fetched `...@<host>.log`) against each car's diff
   (`git show --stat <car>`, then the hunks near the failure): which car
   touches the failing test, file, compiler stage or package? If one car
   is the clear suspect, rebuild the train without it and gate that. If it
   passes, land it and gate the suspect alone on the new `main`. If no car
   stands out, or the guess was wrong (the train still fails without it),
   fall back to halving. With `k` cars, rebuild with the first `ceil(k/2)`
   and gate that (a plain `build`, which drops every stacked train too;
   pass their cars after the halved ones and the rest stack behind it as
   train 2). If it passes, land it, and the rest ride the next train.
   If it fails, halve again. Reasoning only picks which car to drop; `rz`
   still never edits, fixes or debugs a car. A single car that fails on
   top of `main` goes back to its room: check its item and send it one
   line, "rebase onto <main sha7>: your commit fails the gate on top of
   `main`", with the gate's failing lines. Its fixed REAP goes to the back
   of the queue.
   **A red deeper gate bisects by prefix first** (AGAST #4156). Train r
   red with ungated trains below it: the culprit may be in any of trains
   1..r. Don't `fail` it yet; run `pending`, which says `GATE train <m>
   n=<cars> (bisect red train <r>)` with m half-way between the highest
   green train below r (0: none) and r, once nothing between them is
   still gating. Gate it (step 4/4b). Green: land it (trains 1..m), and
   the red train is now train r-m: `pending` again. Red: it is the new r,
   halve again. Once the red train has nothing ungated below it (train 1,
   or the train above a green one), `pending` says `FAIL train <r> ...:
   train.sh fail <log>`: bisect its cars as below.
   **With several trains in flight** (AGAST #3988, #4031): when **train k
   fails** with nothing below it to bisect, every train after it is
   worthless whatever its gate says (its base holds train k's cars). Don't
   wait for them:
   ```bash
   .claude/skills/rz-iterate/train.sh fail "$LOGK"
   ```
   prints `HELD <branch> <sha12>` for each of train k's cars, stops every
   later train's gate (`DISCARDED speculative gate ...`, ref deleted),
   prints a `DROPPED  tail <tip12> — a room based on it must rebase` line
   for train k's tail and each later train's, and rebuilds their cars on
   train k-1's tail (`TRAIN <k> base=...` lines; main for k = 1). Trains
   1..k-1 and their gates are left alone. Then bisect the HELD cars as above
   with `build --next <halved HELD cars> <the rest of the queue>` (a plain
   `build` for k = 1), and gate per `pending`. A failed train with nothing
   behind it is just dropped. **A `DROPPED` tail needs no message to the
   rooms based on it** (Operating mode item 5): the HELD cars under them
   board again unchanged with the fix, so their REAPs still board
   (`APPLIED`). Only if `build` later answers `BAD ... not in the train` for
   such a car (a car below it was ejected, step 6.5) does its room get a
   "rebase onto <tail>" line, as for a `CONFLICT` (step 7). If
   **train 1 passes and train 2 fails**, land train 1 (step 5), then `fail`
   train 2's log. A stale verdict can't land anything by mistake: it names
   the old tip, and `land` refuses a log for another commit.
7. **`CONFLICT`: resolve it here if it's obvious; otherwise bounce it now**
   (Aaron, 2026-11-25: "Disjoint file edits can come to you to resolve.
   Conflicts can be resolved by you if the resolution is obvious. If it's
   not obvious, it should be sent back to the room that arrived later.").
   The line names what it hit: `CONFLICT <branch> <sha12> with
   <car>[,<car>] on <file>[,<file>]` (the train cars touching the
   conflicted files, or `main` when no train car does).

   **Obvious** means the resolution keeps both sides' intent with no new
   logic:
   - disjoint edits that only touch adjacent or overlapping lines, kept
     side by side;
   - both sides appending to the same list, table or import block (keep
     both, in order);
   - a pin, count or allowlist both sides changed (re-measure on the
     merged tree with the guard's own command, as for a reconcile car,
     step 6);
   - one side's line moved or reworded and the other side's edit applied
     to it unchanged.

   **Not obvious:** both sides changed the same logic differently, the
   merge needs new code, a call or signature one side changed is used by
   the other side's new lines, or you aren't sure. Those go back to the
   room whose car **arrived later**, which is the car `build` was boarding,
   never the car already in the train.

   **To resolve:**
   1. Work in the train's own worktree (`train.sh show` names it; never a
      room's branch, never the shared checkout), on the tail that `build`
      was stacking onto.
   2. `git cherry-pick <car sha>`, then fix only the conflicted hunks, and
      keep the room's commit message with a `Conflict-resolved-by: rz (<car
      it hit>, <files>)` trailer.
   3. `git diff <car sha> HEAD` must show only the conflicted hunks. Run
      `train.sh precheck` after the build.
   4. `train.sh hold-resolve <room> <sha>` pushes it as
      `rz-resolve/<room>-<sha12>` and records it so `land` deletes it once
      the resolution lands (AGAST #4753); board that ref in the car's place,
      keeping the room's original REAP line and quote:
      `build [--next] ... rz-resolve/<room>-<sha12>:<resolved sha> ...`.
   5. Tell the room in one line that it boarded and needs no rebase. The
      train gate is what checks the resolution, so name the resolved car in
      the turn report.
   6. At land, close the room's ticket with both SHAs. Its TEARDOWN says
      that the gated commit landed as rz's resolution `<main sha12>`, so the
      two diffs differ in exactly the named hunks.

   **To bounce:** check its item and send the later room one line: "your
   commit conflicts with <car> on <files> in the train, and the resolution
   isn't mechanical (<why>); rebase onto <tail sha12>, resolve, re-check and
   REAP". `<tail>` is the `tip=` of the last `TRAIN` line, so the rebased
   car stacks onto the back of the trains; `build` then accepts it (step 3).
   Its next REAP joins the back of the queue. **`BAD` or a missing gate quote** leave that
   item out too: tell its room which check failed. **`EMPTY`** means the
   patch is already on `main`: check the item, then close and clean up as
   in step 5.
8. **All items checked:** `clear_scratchpad`.

**Rooms don't chase the train (Aaron, 2026-11-25; replaces AGAST #4413's
per-turn rebase loop).** `train.sh tail` is used **at spawn only**: it
prints the deepest built tail (`<tip12> rz-train/<tip12>`, nothing when no
train is built; exit 2 when origin can't be asked), checking that
`refs/heads/rz-train/<tip12>` is still on origin, and a new room is based
there ("Spawning a room"). After that, `rz` doesn't track running rooms'
bases and sends no rebase when a newer train stacks, lands or is rebuilt.
A car based on an older tail boards `APPLIED` (cherry-picked onto the
current tail), and the train gate is what checks it on that tree. That's
the whole optimistic model: one gate per train covers every catch-up.
`train.sh rebase-plan` still exists. Use it only to work out the exact
`rebase onto` line for a car `build` refused, never as a per-turn sweep.

**When a room does rebase** (only after a `CONFLICT`, `BAD` or red gate that
names it), it rebases onto the tail named in the message, resolves, re-runs
`smoke-plan.sh run` and REAPs again. A room that rebased cleanly on its own
anyway (it shouldn't) pushes and sends no new REAP: its original REAP
boards `APPLIED` by patch-id (Reaping step 2).

**Never broadcast that `main` moved.** Broadcasting made five rooms
re-gate at once, filling both gate slots with work that was stale again by
the next merge. A room doesn't rebase unless its car can't board: a REAP whose commit
conflicted or failed is bounced individually (steps 6 and 7). Committing to
`main` from this room (skill edits and the like) needs no message either; it
just becomes the next train's base.

GitHub CI: glance at `gh run list -L 3` each turn. Red on an already-known
failure set is normal (`known-failures/` reds). A **new** failure becomes a
high-priority ticket and a room. Don't block merges on CI.

## Survey rooms

Only when the next goal has no `ready` ticket (Operating mode item 7).
Spawn `ritz-survey-<slug>` with the same briefing, but its job is: measure
the goal, then file **at most 5 tickets in one `create_tasks(tasks=[...])`
call**, one item per root cause (repro, file:line, suggested fix), ordered by
how much of the goal each closes; dependencies are each item's `depends_on`
on the same call. Findings that block no goal go in the REAP
line's counts, not into AGAST. If it commits nothing, its REAP line is
`REAP ritz-survey-<slug> none`, and reaping it means only cleanup.
(2026-11-24: two uncapped surveys filed 13 and 18 tickets in one pass.)

## Goal: a working self-hosted ritz compiler

Done when all six hold on `main`:

1. **ritz1's known-failure list is empty**: **done.**
   `known-failures/` has no `regression` ritz1 entries
   (`python3 projects/ritz/tools/known_failures.py check` reports 0 entries;
   #4547). Keep it that way: a new entry reopens this goal.
2. **ritz1 builds every package ritz0 builds** (`./rz build --all` with ritz1).
3. **ritz1 rejects everything ritz0 rejects**: same diagnostics for the
   rejection tests (e.g. `#1446`, narrowing; the else-less `if`).
4. **ritz1 has no hard-coded struct copies**; layouts come from the source.
   `#1440` removed the bulk table. What remains are the compiler-supplied
   `Span`/`StrView` built-ins, all built by `view_struct_new`
   (`ritz1/src/types.ritz`): `sema_view_struct` (`sema.ritz`),
   `ensure_string_literal_struct` (`emitter.ritz`), and
   `ensure_builtin_span_template` / `span_view_in_place` (`monomorph.ritz`),
   tracked by `#4545` and `#4546`. The guard test is
   `projects/ritz/ritz0/tests/test_ritz1_builtin_struct_shadow.py`.
5. **ritzlib is proper Ritz, not "C in Ritz's clothing"**: public APIs take
   slices, `String`, `Option`/`Result` and structs, not raw `*u8`/`**u8` and
   out-pointers.
6. **ritz1 is idiomatic Ritz** (M1.5 #4695): no `emit_str` / `*u8` text API
   in ritz1's emitter, `c""` only at interop, arena-backed output, and the
   down-only ratchet at its floor. Pattern slice #4696, structure #4697,
   then #73.

### Where to start: ritzlib basics

Iterate from the bottom up:

1. **Every ritzlib module gets an example** under `projects/ritz/examples/` that
   uses it, and **both ritz0 and ritz1 compile and run it** with identical output.
   Missing examples and ritz1 failures become tickets.
2. **Start with `ritzlib/args.ritz`** (arg parsing built on `**u8` and raw pointers):
   give it an idiomatic API, keep the old one only as long as callers need it,
   and port callers in follow-up tickets.
3. Then work outward: `io`, `fs`, `buf`, `str`/`String`, `hashmap`, `json`,
   and so on, each as its own ticket.
4. In parallel, work down the ritz1 known-failure list and `#1440`.

Prefer many small tickets over one large one: small commits merge cleanly
through a train, and a commit that conflicts or fails sends its room back to
rebase and re-gate while the rest of the train lands.
