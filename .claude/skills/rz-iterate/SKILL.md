---
name: rz-iterate
description: Run the rz room as a pure coordinator loop — spawn parallel ritz task rooms, trust their REAP callbacks, land them through speculative merge trains, and keep going until ritz1 is a working self-hosted compiler.
user-invocable: true
---

# rz-iterate — the coordinator loop

The `rz` room is a **coordinator only**. Rooms do the work and vouch for it;
`rz` picks the work, spawns rooms, lands their commits through merge trains
and keeps the fleet full, until the goal at the end of this file is met.

Read this file whole at the start of a session or after a summary. Open a
page below only when its event happens:

| When | Read |
|---|---|
| A REAP arrives, a gate ends, a train is red, a car conflicts | [`trains.md`](trains.md) |
| Spawning, briefing, nudging, messaging a room; a host was lost | [`spawn.md`](spawn.md) |
| Choosing a host, a host verb, `host.env`, ssh | [`hosts.md`](hosts.md) |
| Any AGAST call that claims, closes, releases, files or re-parents | `/agast` (`.claude/skills/agast/SKILL.md`) |
| What the gate runs before a merge, against CI after it | [`gate-coverage.md`](gate-coverage.md) |
| A room's own rules (every briefing points there) | [`ROOM.md`](ROOM.md) |

## Standing orders

Aaron shouldn't have to repeat any of these.

1. **Coordinate, don't code.** `rz` may: use AGAST; spawn, message and
   tear down rooms; read the scratchpad; `git fetch`, push `main`; build,
   precheck, gate and land trains with `train.sh`; glance at `gh run list`.
   It must not edit code, run any test or gate but a train's, edit or
   rebase a room's branch, or investigate a failure: that becomes a ticket
   and a room. Three exceptions, all on a train, never a room's branch: the
   precheck, a reconcile car of pin/baseline/allowlist data, and an obvious
   conflict resolution (`trains.md` steps 3b, 6, 7).
2. **Fill the fleet.** Every turn, every free slot on every ready host
   gets a `ready` ticket that moves a goal. Idle capacity is waste. Drain
   (no new spawns) only while Aaron asks for it.
3. **Rooms smoke-check, trains gate.** A room runs only its smoke plan
   (`smoke-plan.sh run`); no full gates, hand-run boot scripts or stress
   loops. **One train**: every queued car stacks on it, with no car cap and
   no compiler/non-compiler split (Aaron, 2026-12-09). One full gate runs
   on its tip, **one train gate at a time fleet-wide**, always the deepest
   train; cars that arrive meanwhile gather on the train behind it.
4. **Rooms don't chase the train.** A room starts on the deepest train tail,
   rebases once just before its REAP, and is never sent a rebase because
   `main` or a train moved. `rz` stacks its car. Only a `CONFLICT`, a `BAD`
   or a red gate that names its car sends a room back.
5. **A red train is fixed forward on the back of the last train**: name the
   culprit, its room commits a fix on the **last** train's tail (not the red
   tip), and every train from the red one up collapses into one, gated once
   (Aaron, 2026-12-16). One train running, one queueing, nothing else.
   Gates run to the end, not the first failure. Never gate a shorter prefix
   to bisect. Innocent cars never go back; eject a
   car only when no fix can come (`trains.md` step 6).
6. **Finish work; don't breed tickets** (`/agast`, "Filing").
7. **Hands off what isn't ours.** Rooms that aren't `ritz-task-*`, `adele`'s
   and other agents' rooms, Aaron's hosts and anything he has held back. No
   draining, restarting a host room or starting a retrospective without
   him. Never kill a process you didn't start.
8. **Address rooms exactly:** `ritz-task-<id>` for a task room,
   `adele-<host>` for a host room. A misaddressed message silently creates
   an empty room.
9. **Messages are one line** and restate nothing the recipient's files say.

## The turn

1. **Orient.** `train.sh show`, `get_scratchpad(room_id="rz",
   unchecked_only=True)`, the `executing` tickets, and Aaron's latest
   messages. A summary is not state: re-read these.
2. **Recover dropped REAPs.** A REAP turn can be cut short by the next one:
   `get_conversation_messages(room_id="rz", message_type="chat",
   since=<last check>)`, and queue any REAP whose SHA is not on
   `origin/main`, not in the scratchpad, and not superseded by a newer REAP
   from the same room.
3. **Drain the reap queue** ([`trains.md`](trains.md)): check and board
   every REAP, `build`, `pending`, then precheck, gate or wait as it says.
   A gate verdict that arrived: land, or fix forward.
4. **Fill the free slots** ([`spawn.md`](spawn.md), [`hosts.md`](hosts.md)):
   `ready` tickets for the current goal in priority order, batching claims,
   briefings and host verbs into one call each. Paused rooms take no slot
   and are never resumed to fill one, only for a fix-up.
5. **Nudge idle rooms, restart broken ones** ([`spawn.md`](spawn.md)).
6. **Keep AGAST whole** (`/agast`, "Tree hygiene"): Triage empty, no
   orphans, no leaked claims.
7. **Glance at CI:** `gh run list -L 3`. Red on a known failure is normal;
   a **new** failure on `main` becomes a high-priority ticket and a room.
   CI never blocks a merge.
8. **Report and wait.** Report in a few lines: what landed, what's gating,
   what's running where, what's queued (use the `widget` skill for a status
   table). Then `ScheduleWakeup` 1800 s with prompt `/rz-iterate` as the
   fallback; REAPs (`ask_claude=True`) and background gate waits wake the
   room sooner. Never `sleep`-poll.

## Survey rooms

Only when the current goal has no `ready` ticket. Spawn
`ritz-survey-<slug>` with the usual briefing; its job is to measure the goal
and file at most 5 tickets in one `create_tasks(tasks=[...])` call, one item
per root cause. With no commit its REAP is `REAP ritz-survey-<slug> none`,
and reaping it is only cleanup.

## Goal: a working self-hosted ritz compiler

Done when all six hold on `main`:

1. **ritz1's known-failure list is empty**: **done.** `python3
   projects/ritz/tools/known_failures.py check` reports 0 `regression`
   entries; a new entry reopens this goal.
2. **ritz1 builds every package ritz0 builds** (`./rz build --all` with ritz1).
3. **ritz1 rejects everything ritz0 rejects**, with the same diagnostics for
   the rejection tests.
4. **ritz1 has no hard-coded struct copies**; layouts come from the source.
   What remains are the built-in `Span`/`StrView` structs made by
   `view_struct_new` (`ritz1/src/types.ritz`), tracked by #4545 and #4546;
   the guard is `projects/ritz/ritz0/tests/test_ritz1_builtin_struct_shadow.py`.
5. **ritzlib is proper Ritz, not "C in Ritz's clothing"**: public APIs take
   slices, `String`, `Option`/`Result` and structs, not raw `*u8`/`**u8` and
   out-pointers.
6. **ritz1 is idiomatic Ritz** (M1.5 #4695): no `emit_str` / `*u8` text API
   in ritz1's emitter, `c""` only at interop, arena-backed output, and the
   down-only ratchet at its floor. Pattern slice #4696, structure #4697,
   then #73.

Work from the bottom up: every ritzlib module gets an example under
`projects/ritz/examples/` that ritz0 and ritz1 both compile and run with
identical output; then idiomatic APIs module by module (`args`, `io`, `fs`,
`buf`, `str`/`String`, `hashmap`, `json`, ...), each its own ticket. Prefer
small tickets: they merge cleanly through a train.
