# Reaping and merge trains (rz-iterate)

Open this page when a REAP arrives, a gate ends, a train goes red or a car
conflicts. `train.sh`'s header documents every subcommand and its refusals;
tests: `bash .claude/skills/rz-iterate/test-train.sh`.

## The model

A **car** is one room's REAPed commit, one squashed commit. A **train** is a
stack of cars cherry-picked onto `main` (train 1) or onto the tail of a
train that is gating (train 2, 3, ...), gated **once, at its tip**. The **tail** is a
train's top commit. A pass of train k's tip tested every car of trains 1..k,
so it lands them all in one push. Rooms smoke-check their car (ROOM.md step
6); the train gate is the full gate; **`main` never moves without a full
gate on the landed SHA**.

- **One train** (Aaron, 2026-12-09): every queued car stacks on one train,
  with no car cap and no split between compiler and non-compiler cars. A
  train holding any car that moves ritz1's build closure is a compiler train
  (its `TRAIN` line ends ` compiler`): its gate runs the compiler steps.
- **Gate the deepest train, one train gate at a time fleet-wide** (Aaron,
  2026-12-04). Cars that arrive while it gates gather on one train behind
  it, which gates once that verdict is in.
- **One train running, one train queueing; nothing else** (Aaron,
  2026-12-16). Any more is waste.
- **Fix forward on the back of the last train, never bisect** (Aaron,
  2026-12-16). A red gate is fixed by a commit on the tail of the **last**
  train, not the red one: if train 2 goes red with trains 3 and 4 behind it,
  the fix goes on 4's tail, and trains 2..4 collapse into one train gated
  once at the fix's tip. Never gate a shorter prefix.
- **Gates run to the end.** A gate doesn't stop at its first failure (never
  set `RZ_GATE_FAIL_FAST`) unless the whole train explodes: the further it
  gets, the more errors one fix round clears.
- **Never** fast-forward rooms one at a time, send a room back because
  `main` moved, broadcast that `main` moved, or send a "newer tail" rebase
  to a room whose REAP already arrived. `build` cherry-picks a car onto
  whatever the tail is (`APPLIED`); the train gate covers it.
- Each train has its own worktree (`~/dev/ritz-lang/rz-train`,
  `rz-train-2`, ...), and every built tail is published as origin
  `refs/heads/rz-train/<tip12>` so new rooms can base on it.
- Every landing is measured per car in `<gate dir>/latency.tsv`;
  `latency.sh report` prints p50/p90 per stage.
- **A room sleeps while its car rides** (Aaron, 2026-12-18): once its car
  boards, `PAUSE` it ([`hosts.md`](hosts.md), "Host room verbs"), which
  frees its slot for new work. It wakes only for a fix-up: `RESUME`, wait
  for `RESUMED` (a message to a stopped room can be lost), then the fix-up
  message. A paused room is clean and equal to
  `origin`, so a host's evacuation loses nothing; a re-spawn elsewhere
  happens only when its car needs a fix.

## The procedure

1. **REAP arrives** (this page, not `/reap-ritz-room`, handles it):
   `append_scratchpad_item` at once, even while a train gates, and say in
   one line what's queued. The scratchpad is the reap queue and nothing
   else: `reap ritz-task-1450 1a2b3c4`. A REAP never joins a train that is
   gating; it rides the next one.
2. **Check each REAP line before it boards.** Every REAP quotes its room's
   check, and the quote must cover the REAP SHA. Once `git fetch` has it,
   run in the main checkout:
   ```bash
   .claude/skills/rz-iterate/smoke-plan.sh check <full-sha> '<quote>'
   ```
   `OK` boards it; `REFUSED: <why>` goes back to the room (step 7). It
   accepts `smoke <sha12> [<targets>] EXIT=0` whose targets cover
   the plan of the car's commits (those on neither `main` nor a train; when an
   earlier one has a REAP of its own, name this REAP's: `check
   <base>..<full-sha>`), a full gate quote `gate <log> SHA=<12>
   [TIER=train] EXIT=0`, a spec-tier gate quote `gate <log> SHA=<12>
   TIER=spec FULL=[<pkgs>] EXIT=0` only when the spec tier runs every
   planned target (a `pkg:` only if FULL names it), or the terminal
   `EXIT=2 budget-only: ...` verdict
   ([`gate-coverage.md`](gate-coverage.md)). A branch that moved after the
   REAP by a clean rebase boards on the **original** REAP line: `build`
   matches it by patch-id and prints `APPLIED`, never `KEPT`; a changed
   patch is `BAD ... not this commit`.
   **Read the diff for added `c"`**: `git show <sha> | grep '^+.*c"'`.
   Bounce any added literal outside an interop boundary (a syscall path or
   argv, an `extern fn`; STANDARD.md S-TEXT-1) back to the room with the
   line. Never bounce a REAP because `main` moved; bounce only a
   `CONFLICT`, a `BAD`, or a car named by a red gate.
3. **Build the train** from the queue, oldest first, read with
   `get_scratchpad(room_id="rz", unchecked_only=True)`, never from memory.
   ```bash
   .claude/skills/rz-iterate/train.sh build ritz-task-2593:3f42ab80 ...        # nothing gating: on main
   .claude/skills/rz-iterate/train.sh build --next ritz-task-2601:9c1d03ee ... # a train is gating: stack behind it
   ```
   `--next` keeps every train up to the last one with a gate (`GATED=` or
   `SPEC=`, any verdict) and stacks one train on its tail: the cars of the
   trains it replaces, in their order, then the given ones (every unchecked
   item in no kept train; `train.sh show` lists `ITEM`s). Re-run it as each REAP arrives so a conflict shows at once;
   the same cars on the same tail give the same SHAs. It prints one line per
   item, `KEPT`, `APPLIED`, `CONFLICT` (step 7), `EMPTY` (already on main:
   close and clean up as in step 5) or `BAD` (`RESUME` the room if it is
   paused, then tell it which check failed), and a `TRAIN <k> base= tip=
   n= gate=` line per train.
   **Pause each room whose car boarded** for the first time (`KEPT`,
   `APPLIED`, or its resolution boarded in its place, step 7) once its
   REAP turn has ended: `PAUSE ritz-task-<id>` to its host room, all of
   them in one `send_room_messages`, or `rooms.sh pause ritz-task-<id>` on
   omegalisk. A `PAUSE-REFUSED` room stays up: tell it in one line to push
   or clean what the answer names, then `PAUSE` it again.
   Then run `train.sh pending` and act on its one line:
   - `GATE train <k> ...: <command>` → step 3b, then step 4.
   - `WAIT train <k> n=<cars> <s>s` → wake in that many seconds, `pending`
     again (the train waits 60 s after its last car for more).
   - `WAIT ... (train <j> is gating: its verdict first)` → nothing to do;
     the verdict or a new car wakes you.
   - `GATE ... (fix forward over red train <r>)` → the fix is on: gate it.
   - `FAIL train <r> n=<cars> tip=<12> last=<12> (red): fix forward on the
     last tail, or eject: train.sh fail <log>` → step 6.
3b. **Precheck a tip of 2+ cars before it gates:** `train.sh precheck <k>`
   runs the guards and ratchets (~15 s) in the train's worktree. EXIT=0:
   gate. Red only because cars' pins, counts or lists disagree on the
   merged tree: a reconcile car (step 6), then precheck again. Any other
   red: step 6, without spending a gate.
4. **Gate:**
   ```bash
   LOG=$(.claude/skills/rz-iterate/train.sh gate --next)   # or: gate --next <host>
   .claude/skills/rz-iterate/train.sh wait "$LOG"          # Bash run_in_background
   ```
   `gate --next` picks the first host in `RZ_TRAIN_HOSTS` with a free train
   slot (stderr says why it passed over each); this host only as the
   fallback. `gate <k>` re-gates train k here (a flake). The
   background wait wakes this room at the verdict; keep the 1800 s fallback
   wakeup and carry on with the loop meanwhile. A dead remote gate:
   `train.sh discard <host>`, then `gate --next` again. A room's own full
   gate of a train's tip (its car boarded `KEPT` last) is that train's
   verdict: pass its log to `land`.
5. **Gate passes:** `train.sh land "$LOG"`. It lands the train the log
   passed and every train below it, cancels their now-redundant gates,
   pushes to `main` (never forced), fast-forwards `~/dev/ritz-lang/rz`, and
   prints `MERGED <branch> <room sha12> as <main sha12>` per car. A red
   train 1 doesn't block a green train 2 (read its failure first). A
   `NEXT ...` line is the new train 1: `pending` and gate it promptly (the
   gate slot is reserved for it for 10 minutes; a `spec=<log>` ending means
   it is already gating: `wait` that log). Then, in two calls, not two per
   car:
   - one `batch_tasks(ops=[{"op": "close", "task_id": <id>, "agent_name":
     "rz", "results": "Merged to main as <main sha8> (train <tip sha8>).
     <REAP line>"}, ...])` for every `MERGED` line (see `/agast`: read the
     reply per op and report every failed op);
   - one `check_scratchpad_items(room_id="rz", indices=[...])`, then
     `clear_scratchpad` once every item is checked.
   Clean up each local room, paused or not (`systemctl --user stop/disable
   adele-agent@ritz-task-<id>`, remove `~/.config/adele/rooms/ritz-task-<id>`,
   `.claude/host-budget.sh --remove ritz-task-<id>`, `git worktree remove`,
   `.claude/provision-room.sh --remove --room ritz-task-<id> <worktree>`,
   `git branch -D`, `git push origin --delete ritz-task-<id>`), then archive
   every landed room in one call:
   `archive_rooms(room_ids=["ritz-task-2593", "ritz-task-1844", ...])`
   (report any `ok: false`). Periodically, not every land:
   `train.sh prune-refs` (`--dry-run` previews). Missed archives:
   `archive-rooms.py --from-git 400` (dry run; `--apply`).
   **Remote room:** send `TEARDOWN ritz-task-<id> merged=<main sha12>` to its host room instead of the local steps, and delete the branch on GitHub **only after the host answers `TORNDOWN`**: the host's `room rm` guard needs the branch intact to see the work (if it is already gone, re-push the room's sha, run plain `room rm`, delete again). Say in the message that the gated commit was cherry-picked and landed as `<main sha12>`, so its SHA legitimately differs from the landed one; never require `git cherry` to print `-` or `merge-base --is-ancestor` to pass. The proof is the commit's own changes: strip the `+++`/`---`/`@@` headers from `git show <gated> --format= --unified=0` and from the same for the landed SHA; the `[+-]` lines and the `--name-only` file set must be byte-identical (`git range-diff <gated>^..<gated> <landed>^..<landed>` is equivalent). The `--unified=0` matters: with context, moved hunks report a false DIFFERS. A matching subject or sibling commit is corroboration only, never the proof; the host's `room rm` guard is the safety gate.
6. **Gate fails: fix forward, never bisect** (Aaron, 2026-12-09). A flake
   (the test passes on a rerun of the same tree, or a host setup error) is
   re-gated once (`train.sh gate <r>`), not fixed. `pending` never names a
   shorter prefix: it says `FAIL` on the deepest red train until a fix is
   on. Otherwise:
   1. **Name the culprit** from the failing lines against each car's diff
      (`git show --stat <car>`): the car touching the failing test, file,
      compiler stage or package (`train.sh gate` prints `PKGS` touched).
      An interaction failure names the pair.
   2. **Ask for the fix on the last train's tail** (the last `TRAIN` line's
      `tip=`, which `pending`'s `FAIL` line names as `last=`), one line to
      the culprit's room (paused: `RESUME` it and wait for `RESUMED`
      first): "fix forward on <last tip12>: `git fetch origin
      rz-train/<last tip12> && git reset --hard FETCH_HEAD`, commit only the
      fix on top, smoke-check it and REAP the fix", with the failing lines.
      The trains stay as they are, the last tail ref published (`train.sh
      hold-tail <tip>` too, so the ref outlives an eject or rebuild: nothing
      but the landing of its fix deletes a held ref). Interaction failure,
      or the room is gone: file a ticket and spawn a fix room on that tip.
   3. **Board the fix on the back of the last train:** `build --next <fix>`
      keeps the red train (it has a gate) and restacks every car behind it,
      then the fix, as one train on its tail: the trains collapse into one.
      `pending` says `GATE ... (fix forward over red train <r>)`: precheck,
      gate. Its pass lands every car. Innocent cars never go back.
   4. **Eject only** when no culprit can be named, the fix isn't one small
      commit, no fix REAP came in 45 minutes, or the fixed train goes red
      again with no second fix in sight: `train.sh fail <log>` drops the
      red train (`HELD` cars, `DROPPED` tails need no message) and restacks
      the trains above it; `build --next` the `HELD` cars without the
      suspect. A single car red on top of `main` goes back to its room
      ("rebase onto <main sha7>: your commit fails the gate"), with the
      failing lines.
   **Reconcile car**, the one fix `rz` writes: only when every failing line
   is a guard or ratchet whose pin, count or list the cars disagree on, each
   car having passed it alone. In the red train's worktree, on its tail, run
   the guard's own update command (or merge the list by hand), **only in the
   allowed direction** (lower a down-only pin to the merged count, drop
   stale entries, union allowlist additions; never raise a pin or add an
   exemption: a count that got worse is a culprit's bug). `git diff --stat`
   must list only pin, baseline and allowlist data files. Commit `train:
   reconcile pins (<guards>)`, push `rz-reconcile/<tail12>`, board it on
   the end of the train like any fix, precheck, gate, and name old → new
   pins in the report.
7. **`CONFLICT <branch> <sha12> with <car> on <file>`: resolve it if it's
   obvious, else bounce it now.** Obvious keeps both sides' intent with no
   new logic: disjoint edits on adjacent lines, both sides appending to a
   list or import block, a pin both changed (re-measure as for a reconcile
   car), a moved line the other side's edit applies to unchanged. To
   resolve: in the train's own worktree on the tail `build` was stacking
   onto, `git cherry-pick <car sha>`, fix only the conflicted hunks, add a
   `Conflict-resolved-by: rz (<car>, <files>)` trailer, check `git diff <car
   sha> HEAD` shows only those hunks, `train.sh hold-resolve <room> <sha>`,
   board `rz-resolve/<room>-<sha12>:<sha>` in the car's place with its
   original REAP line, tell the room in one line it needs no rebase, and
   name the resolved car in the report. Not obvious (same logic changed
   differently, new code needed, a signature one side changed used by the
   other, or you aren't sure): check its item and send the room whose car
   **arrived later** (paused: `RESUME` first) one line, "your commit
   conflicts with <car> on <files>
   in the train, and the resolution isn't mechanical (<why>); rebase onto
   <tail sha12>, resolve, re-check and REAP", where `<tail>` is the last
   `TRAIN` line's `tip=`.
8. **All items checked:** `clear_scratchpad`.

## After a context reset

`train.sh show` prints every train's state (`GATED=`, `SPEC=`,
`PRECHECK=`, `TIP=`); the highest-numbered `gate-logs/train[-<s>]-<sha12>-<n>.log`
holds each gate. Gate slots, the train reservation and the 45-minute
starved-room-gate override are `run-gate.sh`'s (its header); don't hold
trains back by hand.
