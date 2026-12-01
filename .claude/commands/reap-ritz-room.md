Integrate completed task room work back into main with linear history.

**Usage:** `/reap-ritz-room <room-name>`

Arguments: $ARGUMENTS

> **STOP — superseded for `REAP ritz-…` callbacks.** When the incoming message
> is a one-line `REAP ritz-task-<id> <sha>` (or `REAP ritz-survey-<slug> none`),
> `rz` is running the `rz-iterate` loop: invoke `/rz-iterate` and follow its
> **Reaping** section instead of this file. That means: append to the scratchpad,
> run only the SHA / on-main / one-commit checks, `git merge --ff-only`, push.
> Do **not** stop the room's agent, rebase or squash its branch, run a gate or
> tests, review the diff, or wait for GitHub CI. If `main` moved, send the room
> one line ("rebase: main moved to <sha7>; re-gate and REAP again") and check
> the item. The procedure below is for legacy, non-`rz-iterate` reaps only.

## The parent room is `rz`

Scratchpad calls below take `room_id="rz"`. **Not `ritz-lang`** — that is the
directory the monorepo sits in (`~/dev/ritz-lang/rz`), not a room. Addressing a
room that isn't listening fails silently: no error, no queue entry, no reap.

## What to do

Parse the arguments:
- First token: **room-name** (required) — e.g., `ritz-task-69`

## Process

**One room at a time, each to full completion.** Do not start reaping the next
room until the current one is merged, pushed, and verified.

1. **Verify the room has work**:
   ```bash
   cd ~/dev/ritz-lang/rz
   git log --oneline main..ritz-task-<id>
   ```

2. **Stop the agent**:
   ```bash
   systemctl --user stop adele-agent@ritz-task-<id>.service
   ```

3. **Fetch latest and update main**:
   ```bash
   cd ~/dev/ritz-lang/rz
   git fetch origin
   git rebase origin/main  # ensure main is up to date
   ```

4. **Rebase the task branch onto main**:
   ```bash
   cd ~/dev/ritz-lang/rz-task-<id>
   git rebase main
   ```
   Resolve any conflicts carefully.

5. **Squash into a single commit** (if multiple commits):
   ```bash
   # Count commits above main
   COMMITS=$(git rev-list --count main..HEAD)
   if [ "$COMMITS" -gt 1 ]; then
       git reset --soft main
       git commit -m "ritz-task-<id>: <summary of all changes>"
   fi
   ```

   Commit message format:
   ```
   ritz-task-<id>: Terse description of changes

   * Summary bullet points
   * Keep it brief
   ```

6. **Run the gate** (HARD GATE — run it, do not recite it):

   **6a. Everything CI's `bootstrap` job runs, in CI's own order:**
   ```bash
   cd ~/dev/ritz-lang/rz-task-<id>
   make -C projects/ritz ci-local
   ```

   `-C projects/ritz` is **required** — there is no root `Makefile`, so running
   `make ci-local` from the repo root fails with `No rule to make target`
   (exit 2, which reads like a test failure and is not one). `ci_local.py`
   parses `.github/workflows/main.yml` and executes each `run:` step in its
   declared `working-directory`, so this cannot drift from CI (AGAST #1363).

   This subsumes the old gate. `pytest` alone was step 9 of 11 — it never ran
   the doc examples, the regression harness self-tests, the 5-stage corpus
   regression, or the bootstrap chain. A green pytest with a red corpus was
   indistinguishable from a clean reap.

   **6b. The project suites the diff actually touches.** `ci-local` covers the
   *compiler*; it does not run the workspace projects. Derive the list from the
   diff, don't guess it:
   ```bash
   git diff --name-only main | grep '^projects/' | cut -d/ -f2 | sort -u
   ```
   Then for each project `P`: `./rz test P`

   **Compare against `main`, not against zero.** Several projects have
   pre-existing compile failures (see `known-failures/`, gate `build` and
   the CI `test-all` set). A residual failure is only acceptable if it is
   present on `main` too, so run the same command on both sides and diff the
   counts. "N failed" is not a verdict; "N failed on both sides" is.

   **Nested packages are invisible to `./rz test`.** A `ritz.toml` nested
   inside another project (e.g. `projects/ritzunit/inventory`) is not
   discovered by the workspace globber, so `./rz test <parent>` silently
   skips it and `./rz test <path>` answers "Project not found" (AGAST #1383).
   If the diff touches one, build it directly:
   `python3 projects/ritz/build.py test <path-to-nested-pkg>`

   **Beware the pipeline exit code.** `./rz test P | tail` reports `tail`'s
   status, not `rz`'s. Capture the exit code before piping, or use
   `set -o pipefail`.

   **If any gate fails: DO NOT merge. Fix the issue, re-run, repeat.**
   A failure here is a release-blocking defect caught before it reached main
   — that is the gate working, not an obstacle to route around.

7. **Merge into main** with fast-forward only:
   ```bash
   cd ~/dev/ritz-lang/rz
   git merge --ff-only ritz-task-<id>
   ```

   If `--ff-only` fails, the rebase in step 4 wasn't done correctly. Go back and fix.

8. **Push**:
   ```bash
   git push origin main
   ```

9. **Clean up**:
   ```bash
   # Stop and remove systemd unit
   systemctl --user disable adele-agent@ritz-task-<id>.service
   rm -rf ~/.config/adele/rooms/ritz-task-<id>
   systemctl --user daemon-reload

   # Remove worktree and branch
   cd ~/dev/ritz-lang/rz
   git worktree remove ~/dev/ritz-lang/rz-task-<id>
   git branch -D ritz-task-<id>

   # Drop the workspace-trust entry /spawn-ritz-room added to ~/.claude.json.
   # Safe to run after the directory is gone — that is the expected ordering.
   # Left behind, these accumulate one dead absolute path per reap and quietly
   # grant trust to whatever later occupies that path.
   .claude/provision-room.sh --remove --room ritz-task-<id> ~/dev/ritz-lang/rz-task-<id>

   # Drop the room's machine-budget drop-in (AGAST #1811). The shared slices stay.
   .claude/host-budget.sh --remove ritz-task-<id>
   ```

10. **Close the AGAST ticket(s)** (if not already done by the child room).
    A single room is one `batch_tasks` `close` op, which claims and completes
    in one step; a batch of rooms is **one** call:
    ```
    batch_tasks(ops=[
        {"op": "close", "task_id": <id>, "agent_name": "rz",
         "results": "Merged to main, tests green at <commit>"},
        ...
    ])
    ```
    Each op is reported on its own: report every `ok: false`, and never add a
    `close` op for a ticket whose claim would be refused.

11. **Archive the room(s)** in one call:
    ```
    archive_rooms(room_ids=["ritz-task-<id>", ...])
    ```

## Batch Reaping

Process sequentially — each merge advances main, so the next room must rebase
onto the updated main. Order by risk: smallest/safest first.

The scratchpad is the FIFO queue and holds **one line per pending reap**
(`reap ritz-task-<id> — rz-task-<id>`; see `/spawn-ritz-room`). Work it in order:

1. `get_scratchpad(room_id="rz", unchecked_only=True)` — re-read the open
   queue, always. Never address an item by a remembered index; positions are
   stable but your memory of them is not.
2. Reap position 1 to **full completion** — merged, pushed, CI green.
3. Only then move to the next. Tick off a whole finished batch with **one**
   `check_scratchpad_items(room_id="rz", indices=[...])`, never one call per
   item; a bad index is reported on its own and the rest are still checked.

A callback that arrives mid-reap is **queued, not an interrupt**: append the
one-line entry immediately (so a context reset can't lose it), then carry on with
the reap in flight. Do not write the reap's findings into the scratchpad when you
check it off — outcomes go in the AGAST task.

## Post-Reap Verification

```bash
cd ~/dev/ritz-lang/rz
git log --oneline --graph -10  # verify linear history
git status                      # verify clean
```

## Conflict Resolution

### .ritz.sig files
These are generated cache files. Take whichever version exists, or regenerate
by running the compiler.

### emitter_llvmlite.py / parser.py
Large files that multiple tasks may touch. Resolve carefully — check both
the task's changes and main's changes for overlapping regions.

## Linear History Policy

**No merge commits. Ever.** The rebase + squash + ff-only pattern ensures
every commit on main is a single logical change. This makes `git bisect`
work perfectly and keeps the history readable.
