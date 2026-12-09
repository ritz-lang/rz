---
name: agast
description: AGAST task conventions for the rz monorepo - who claims, closes and releases a ticket, how to name the claim, when to file a ticket and when not to, the bulk calls to use, and keeping the ritz ticket tree whole. Load before any AGAST call that creates, claims, closes, releases or re-parents a ticket.
---

# AGAST: ticket conventions

Work is tracked in AGAST, never in `TODO.md`/`DONE.md`. This page is how the
`rz` coordinator and its task rooms use it. The MCP tools document their own
parameters; this page is what they don't say.

## Projects and the tree

- **Project 1** is ritz. Every open ritz ticket has a parent leading to one
  of its roots: #46 Language (milestones M1.1 #1828 … M1.5 #4695), #48
  Kernel, #47 ritzlib, #1833 Tooling & gate, #50 Foundation, or the parked
  #49/#51/#52. Triage is #3788. AGAST's own work is project 70.
- `project_id` is the number (`project_id=1`), never a name, and every
  `create_task`/`create_tasks` item carries one.
- **Search before you create**: `search_tasks(project_id=1, query=...)`; a
  ticket that already exists gets a note or a fold-in, not a twin.

## Who owns a ticket

A ticket is closed when its code is on `main`, not when a room thinks it is
done. `rz` holds both ends; the room works in between.

| Step | Who | What |
|---|---|---|
| Claim | `rz`, before the room exists | `claim` op as `ritz-task-<id>` (omegalisk) or `ritz-task-<id>@<host>`, the exact host room's host (`@skronk-2`, never `@skronk` for it). Rooms spawn `--no-claim` |
| Work | room | Reads the ticket; never claims, releases or completes its own ticket when it has a commit to REAP. Evidence goes in the REAP line |
| Close (merged) | `rz`, after the push to `main` | `close` op: it claims and completes in one step, and refuses exactly what a claim would. Results: `Merged to main as <sha8> (train <tip8>). <REAP line>` |
| Close (already fixed) | room, REAP `none` | `complete_task` with the evidence; final, no commit after it |
| Abandon | `rz` | Torn down or `SPAWN-FAILED` without a merge: `release` op, so it is `ready` again |
| Wait on another | `rz` | `add_dependency`; the waiting room keeps its claim |

`close` is `rz`'s verb at a merge; `complete_task` is a room's verb for REAP
`none`. Don't mix them.

**A refused `close`** is that op's own error, never a reason to retry the
whole batch. Look the ticket up by its exact claim name. Already `completed`
by its room: check its `results` name the merged SHA, else append `MERGED to
main as <sha8>` to its description with `update_task`, and tell the room in
one line. `ready` or unclaimed: board a fresh `close` op. Never add a `close`
op for a ticket whose claim would be refused (claimed by someone else, not
`ready`): the refusal is the check, not a licence to take the claim over.

**No leaked claims.** After a `TORNDOWN` the ticket is `completed` or
`ready`, in the same turn. Each cycle, list `executing` tickets and match
each `assigned_agent` to a live room: one whose room is gone is closed with
its `main` SHA if its commit landed, else released.

## Bulk calls

A run of tickets is one call, never one per ticket:
- `batch_tasks(ops=[{"op": "claim" | "close" | "release" | "update" |
  "add_dependency", "task_id": <id>, ...}, ...])`. The key is `ops`. Each op
  is reported on its own: read the reply per op and report every failed op,
  never hide it behind the rest.
- `create_tasks(tasks=[...])` for several new tickets; an item may name an
  earlier one as `parent_task_id` or `depends_on` with `"$0"`, `"$1"`, ...
- `get_rollups(task_ids=[...], recursive=True)` for a run of milestones.

## Filing: finish work, don't breed tickets

Every ticket moves one of the goals at the end of
`.claude/skills/rz-iterate/SKILL.md`. Things that block no goal (style, docs
drift, metrics, "consider ...") go in a REAP line's one-liner or nowhere.

- **A room** finishes its ticket in its own commit, small adjacent fixes
  included ("out of scope" is not a reason to file). It files **at most
  one** ticket, for a gap that blocks a goal and can't fit its commit, and
  the ticket names the goal.
- **`rz`** files only for a new failure on `main` or in a train that no
  running room owns, or when Aaron asks. Spawn and host hiccups go in the
  turn report, not into AGAST.
- **A survey room** files at most 5 tickets in one `create_tasks` call, one
  per root cause (repro, file:line, suggested fix), ordered by how much of
  the goal each closes.
- **Known failures**: a `known-failures/<agast>.toml` entry cites its AGAST
  ticket (`projects/ritz/tools/known_failures.py` checks it).

## Tree hygiene, each `rz` cycle

- **Empty Triage (#3788):** re-parent its children in one `batch_tasks` of
  `update` ops with `parent_task_id`, fold one into an existing ticket, or
  close it.
- **Orphans:** `search_tasks(project_id=1, parent_task_id=0,
  completed=False, count_only=True)` returns only the root tickets;
  `search_tasks(project_id=0, completed=False, query="ritz")` finds ritz
  tickets filed with no project. Place what you find.
- **Leaked claims:** the sweep above.
