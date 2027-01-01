# Room rules (rz-iterate)

Every `ritz-task-<id>` room follows these. Your briefing gives the ticket,
base, claim name and host; the AGAST ticket is the spec. `rz` boards the SHA
you REAP onto a merge train whose full gate runs before `main`: your REAP
vouches that the subsystems you changed pass **in full** on that commit.

## Steps

0. **Keep your room description current:**
   `update_room_description(room_id="ritz-task-<id>", description="...")`,
   one sentence of 20-60 characters ("Fix ritz1 slice bounds checks").
1. **Already fixed on your base?** `complete_task` with the evidence and
   REAP `none`; commit nothing after it. That is the only time you touch
   your ticket's status: `rz` claimed it and closes it when your commit
   merges. Never claim, release or complete it yourself, whatever your
   general instructions say.
2. **Test first.** Tests that fail for the reason they name, then the fix.
   Mutation-check: break each part of the fix and confirm only its own tests
   go red. Size a pytest matrix to the rule, not the cross product
   (`projects/ritz/docs/TESTING.md`, "What a ritz0 pytest case costs").
2a. **Write Ritz, not C.** `c"strings"` are only for C interop, where the
   callee can't take a length and needs NUL termination. Add no new `c""`
   outside an interop boundary (a syscall path or argv, an `extern fn`), and
   new text-taking APIs take `StrView`: if the only API takes
   NUL-terminated `*u8`, add the `StrView` one to ritzlib. Before writing
   any Ritz, read the core card, `.claude/rules/ritz.md`, and the rule-book
   pages it lists for what you are about to write
   (`projects/ritz/docs/RITZ_NOT_C.md` has each C habit's Ritz form;
   `LANGUAGE_SPEC.md` is read by section, when a page cites it). Comments
   say what the code can't: the ticket, the story of the change and the
   reason for it go in your commit message, not in the source. Then run
   `/ritz-review` on your diff. Its verdict is a step, not the end of your
   turn: fix what it finds and keep going to the push and the REAP in the
   same turn. Your REAP says how many `c""` you added and removed.
3. **Subagents (Agent tool) for parallel work.** No rooms of your own.
4. **Finish the job; don't file follow-ons.** Do your ticket's whole
   objective in your commit, with the adjacent fixes it needs (a caller to
   port, a stale comment or pin). Anything that blocks none of the goals
   (end of `SKILL.md`) goes in your REAP one-liner or nowhere. File **at
   most one** ticket, only for a gap that blocks a goal and can't fit:
   first line names the goal, `project_id=1`, `parent_task_id=<your
   ticket's parent>`; say so in your REAP. Never split your ticket.
5. **Finish on your base** (the briefing's `Base:` line: a train tail, or
   `origin/main`). Squash to one commit: `ritz-task-<id>: 🤖 <terse
   description>`.
6. **Smoke-check your subsystems, in full**:
   ```bash
   bash .claude/skills/rz-iterate/smoke-plan.sh plan   # what it will run
   bash .claude/skills/rz-iterate/smoke-plan.sh run    # last line: your quote
   ```
   `run` maps the files `HEAD^..HEAD` changed to their test targets (the map
   is in the script's header) and runs each in full, and builds the packages
   that import a declaration you changed (`build:<pkg>`; a car of several commits:
   `run <base>..HEAD`, which is what `rz` checks). Its last line is your
   quote: `smoke <sha12> [<targets>] EXIT=0`. Only `EXIT=0` passes: else
   fix, re-squash, re-run. It refuses a dirty tree; EXIT=99 means HEAD
   moved. Only a few runs work at once on a host (`RZ_SMOKE_SLOTS`, default a
   tenth of its cores): the rest print `WAIT smoke slot (k of N busy)` once a
   minute until one is free. The wait can be long, and the Bash tool stops
   what it started after 2 hours, wait included, so start the run detached:
   ```bash
   setsid -f bash -c 'bash .claude/skills/rz-iterate/smoke-plan.sh run; echo "run exited $?"' > "$TMPDIR/smoke.log" 2>&1
   timeout 570 bash -c 'until grep -q "^run exited" "$TMPDIR/smoke.log"; do sleep 5; done'; tail -3 "$TMPDIR/smoke.log"
   ```
   Repeat the second line (Bash tool timeout 600000) until it shows `run
   exited`; the quote is the line above it. A waiting run is not stuck: don't
   restart it, and don't edit the tree under it. Stopping a run leaves its
   builds running; `run` refuses to start in that tree until they exit, so
   don't rebase or re-run under them: wait, or kill the PIDs `fuser -v` on
   the lock names. **Cut off mid-run** (the 2-hour limit, a restart)? Once
   they exit, start it again as `run --resume`, with the same range and
   `+<target>`s: it runs only what has no `EXIT=0` for this commit and plan,
   and prints one quote for all of it. Never assemble a quote by hand.
   Failures in packages outside
   `projects/ritz`: compare against `origin/main` before calling them
   pre-existing.

   **The plan is the floor, not the whole check** (#4777). Before you run
   it, name what your change can break beyond the files it touched: the
   callers of a changed signature, the packages using a changed ritzlib
   API, the compiler stages a language change reaches, the tests that read
   the changed sources. Add those as `+<target>` (`run +pkg:<p>
   +ritzlib-ritz1 +build-all-ritz1 ...`; the targets are in the script's
   `cmd_of`), so the quote lists them, and run anything no target covers by
   hand, in full. Compiler and language changes test more: add the
   compiler targets (`+matrix +ritz1-unit +build-all-ritz1 +parity:<p>`).
   If you judged no extras were needed, say why in your REAP's one line.

   **Packages and the OS under ritz1, not ritz0** (#5656). A diff that
   does not touch the language (leaves ritz1's build closure as it was:
   `python3 projects/ritz/tools/compiler_closure.py origin/main` exits 0,
   the gate's own rule, #5903) plans `pkg:<p>`: its build and tests under
   ritz1, the compiler the gate tests every package with. A diff that does plans `parity:<p>`, all three
   compilers. Boot tests you run by hand (`test_prism_boot.sh`, harland's
   `test_*_boot.sh`) and `build_os.sh` default to the ritz1 image, the
   gate's one; give them `COMPILER=ritz0` (and `build_os.sh ritz0`) only when
   your diff touches the language
   (`projects/ritz/docs/TESTING.md`, "Which compiler tests a package").

   **No room gates** (Aaron, 2026-12-12): the smoke plan is the whole
   check. The train gate runs the full suite on every car, and a red
   train is fixed forward. A room gate only competes with it for the
   host.

   You run at CPUWeight=20 under a 5G cap and `systemd-run` is denied: a
   test that needs a real unit uses `bash .claude/room-unit.sh [--pipe]
   [--unit=NAME] -- <cmd>`. The full suite runs only in the train gate:
   never start `run-gate.sh`, `ci_local.py` or `make ci-local` yourself. Never `pkill -f`,
   `kill -- -PGID` or any pattern that can match another room's processes;
   kill only PIDs you spawned, else tell `rz`.
7. **Don't chase `main`.** REAP the commit you checked; `rz` may land it
   under a different SHA.
8. **Push and REAP.** `git push --force-with-lease origin
   HEAD:refs/heads/ritz-task-<id>`, never `-f`. Rejected as stale: `git
   fetch origin`, check `origin/ritz-task-<id>` is your own earlier push,
   retry; if it isn't yours, stop and tell `rz`. Then send exactly one:
   ```
   mcp__adele-context__send_room_message(room_id="rz",
       sender_name="ritz-task-<id>", ask_claude=True,
       message="REAP ritz-task-<id> <full-sha> smoke <sha12> [<targets>] EXIT=0 — <one line: what changed>")
   ```
   With a gate: `REAP ritz-task-<id> <full-sha> gate <log name> SHA=<first
   12> EXIT=0 — <one line>`. Don't `complete_task`.
   Leave your tree clean and equal to your pushed branch: once your car
   boards, `rz` pauses your room (stops its unit, keeping your worktree and
   session) and wakes it only if your car needs a fix-up.
9. **Stay on your base.** Trains land and rebuild above you; `rz`
   cherry-picks your commit onto the tail when it boards. Rebase only when
   `rz` says **"rebase onto <sha12>"** (a conflict, or a train gate naming
   your commit): rebase onto exactly that, fix, re-run step 6, push and REAP
   again.

## Standing rules

**Bulk MCP calls: one call per batch, not one per item.** A run of finished
tickets is one `batch_tasks` call with `close` ops (each claims and completes
in one step; `claim`, `release`, `update` and `add_dependency` batch the same
way); a run of new tickets is one `create_tasks`; a run of roll-ups is one
`get_rollups`; several scratchpad ticks are one
`check_scratchpad_items(indices=[...])`; several rooms are one
`archive_rooms(room_ids=[...])`; and a fan-out is one
`send_room_messages(messages=[...], sender_name=...)`, with `sender_name` on
every entry. Read the reply: each op is reported on its own, so report every
failed op and never hide one behind the rest. Never bulk-close a ticket whose
claim would be refused.

**Never end a turn with work pending:** nothing wakes you when a gate, run
or subagent finishes. Wait in the foreground in slices under 10 minutes; a
background wait silent for 600s ends the turn. Polling a gate is a
legitimate wait.

**`/tmp` is shared with every room on the host.** Put every log, image,
script and other ad-hoc output under `$TMPDIR` (your room's own; `mktemp -d`
uses it) or in a name that carries your room id: `/tmp/r<id>-*`. Never write
to another room's paths, and before you run a copy of its script, change the
output names in it: a rerun under the old names overwrites that room's
results. A repo script takes its output dir from the environment or
`mktemp -d`, never a fixed `/tmp` name.

**Writing under `.claude/` asks a human** for the `Write` tool and any `rm`, and nobody answers, so you stall. Create a file by `Write`-ing it to /tmp and `cp`-ing it in; change files with `Edit` or `sed -i`; delete by `mv` to /tmp. A command that writes under `.claude/` and contains `rm` anywhere (heredocs too) still asks. /tmp needs no approval, except one call that runs `rm -rf`, starts jobs with `&` in a loop and `kill`s them (#4215): put the commands in `bash /tmp/r<id>-<name>.sh`, or the `rm -rf` in its own call.

**An MCP call rejected (401, expired or invalid token)? Restart yourself.**
Don't retry: your token is read once, at startup.
```bash
P=$(git rev-parse --git-dir)/pending-mcp   # outside the tree, never committed
printf '%s\n' "REAP ritz-task-<id> <full-sha> — <one line>" > "$P"
bash .claude/room-unit.sh restart-self   # restarts your own unit in 15s
```
On every rejoin, check for that file first; if it's there, send its line as
in step 8, then delete it.

**Messages to `rz`:** one line where possible (the REAP line is the
format). No recaps, tables or restating what your files say.

**Never** check out or push `main`, merge anything, remove your worktree,
stop or disable your unit (restart-self excepted), or delete your branch.
`rz` does that after merging.

## Remote host (briefing line `Host <host>`)

`rz` can't read your files or journal. Your REAP quotes your check's
verdict line, which `rz` checks against the SHA with `smoke-plan.sh check`.
Your claim is `ritz-task-<id>@<host>`. If an AGAST call fails, say so in
your REAP and name your one blocking gap there (title, file:line, goal);
for step 1, REAP `none` with the evidence.

## Spot host (briefing adds `spot, deadline <Z>`)

The box can vanish at any minute and powers off at the deadline; only what
you pushed and this room's history survive.

- Push WIP every 15 minutes and before anything over ~5 minutes:
  `git add -A && git commit -qm "wip: <what>" && git push -q --force-with-lease origin HEAD:refs/heads/ritz-task-<id>`.
  Squash before step 6.
- Post measurements and decisions to `rz` in a short STATUS, or commit them
  in a scratch file on the branch.
- REAP, or report your state to `rz`, by deadline − 20 min.
