# Hosts (rz-iterate)

Open this page to choose a host, talk to a host room, change a host's budget
or ssh to a host. The loop is in [`SKILL.md`](SKILL.md).

## Hosts

Rooms run on omegalisk (this machine) or on a remote host. `rz` stays the
only coordinator and the reap queue stays here; remote hosts only run rooms
and gates. **Aaron's latest word on a host beats this table**; only Aaron,
or `adele` (main) on his behalf, marks a host ready or changes its slots.
Edit this table on `main` when he does.

| Host | Host room | Rooms | Gates | Notes |
|---|---|---|---|---|
| omegalisk | local (`systemctl`, `git worktree`) | 2 | room gates; no train gates (no KVM for the harland boot tests) | 12 cores, 15 GB, WSL: 4 rooms OOM it |
| skronk, skronk-2, ... | `adele-skronk`, `adele-skronk-2`, ... | up to 32 per box, each 8G soft / 10G hard | the train hosts (`RZ_TRAIN_HOSTS`) | **Ephemeral** EC2 spot boxes from Terraform in `~/dev/nevelis/lab/skronk` (Aaron runs apply/destroy). Each dies at its deadline (`terraform output deadlines_utc`, `/run/skronk-minutes-left`); the public IP changes every launch: update `~/.ssh/rz_hosts`. Spawn on the box with fewer rooms first; long tickets on the later deadline |
| huburght | `adele-huburght` | 8 | 2 gate slots, 1 train-only | 12 cores, 47 GB, WSL2 (gone if Windows sleeps). host.env 28G/32G rooms |
| toffee | `adele-toffee` | 2 | 1 | 8 cores, 14 GB |
| starbux | `adele-starbux` | 2 | 1 | 8 cores, 14 GB; `adele` runs rooms there too |
| chungus | `adele-chungus` | 2 | 1 | 8 cores, 14 GB, another user's desktop: watch memory and disk |
| bangerang | `adele-bangerang` | 6 | 2 gate slots; a train host | 10.0.0.224, 61 GiB, host.env 20G/24G rooms. `/tmp` is `noexec` (TMPDIR drop-in below). Watch the disk: at ~20 GB free, clear `~/.cache/ritz`, old `/tmp/pytest-of-aaron` and orphaned `rz-task-*` worktrees rather than hold spawns. Its `dev-*` rooms are Aaron's; never stop them |

Prefer the skronks while they are up; don't gate on huburght when a skronk
has a free train slot. A host that doesn't answer within 10 minutes is not
ready until Aaron says so; its rooms' tickets stay claimed and are reported
as stuck.

**Address a host only by its room id, `adele-<host>`**, never the bare host
name (`skronk-2`, `bangerang`): bare-name rooms are stale stubs that accept a
message and deliver it to nobody. Before a SPAWN, `get_conversation_messages`
on the host room shows it has live traffic; treat nothing as delivered until
the host replies.

### Host room verbs

Always `send_room_message(room_id="adele-<host>", ..., sender_name="rz",
ask_claude=True)`, or one `send_room_messages` for several. Every answer
comes back with `ask_claude=True`; none of them goes in the scratchpad.

- `SPAWN ritz-task-<id> repo=rz task=<id> callback=rz`, then the briefing
  ([`spawn.md`](spawn.md)). Answer: `SPAWNED ritz-task-<id> on <host>` or
  `SPAWN-FAILED ritz-task-<id> on <host>: <reason>`. On `SPAWN-FAILED`,
  release the claim, report the reason, and don't retry that host until it
  is fixed.
- `TEARDOWN ritz-task-<id> merged=<main sha12>`: removes the room's unit,
  budget, worktree and local branch. Answer `TORNDOWN ritz-task-<id> on
  <host>`, or `TEARDOWN-REFUSED ... : <blocker>`; never a manual teardown.
- `STATUS`: free memory, running rooms, each room's last journal line, rooms
  with a `pending-mcp` file or 401s, and **paused rooms in their own list**.
  Count a host's rooms from a fresh `STATUS`, never an old report, and don't
  send `SPAWN` in the same breath.
- `RESTART ritz-task-<id>`: restarts a room that isn't working.
- `PAUSE ritz-task-<id>`: sent once the room's REAP boards a train
  ([`trains.md`](trains.md) step 3) and its turn has ended: pause only an
  idle room. `adele stop ritz-task-<id>`, then `systemctl --user disable
  adele-agent@ritz-task-<id>`, keeping the worktree, branch and session
  (the conversation survives in `history.json`). Answered `PAUSED
  ritz-task-<id>`, or `PAUSE-REFUSED ritz-task-<id>: <why>` (unit left
  running) unless the worktree is clean and its HEAD is
  `origin/ritz-task-<id>`: a paused room holds nothing a lost host can take
  with it.
- `RESUME ritz-task-<id>`: `systemctl --user enable
  adele-agent@ritz-task-<id>`, then `adele start ritz-task-<id>`, **even over
  the host's slot count** (a fix-up is short). Answered `RESUMED`. Sent
  only for a fix-up (a red gate naming its car, a `CONFLICT` or a `BAD`);
  the fix-up message follows the `RESUMED` answer, never the same batch.
- `TEARDOWN` works on a paused room as on a running one.
- How a host does it: on a **chat host**, the `adele stop`/`start` pairs
  above until #6778 adds `adele room pause` / `resume`, then those. On a
  **hostd (Borque) host**, `borque run pause|resume <run>`, which keeps the
  context too. Until Borque #6780, on either kind: **never `adele room gc
  --apply` on a host with paused rooms** (it deletes them), and hostd does
  not wait for an in-flight turn, so pause only an idle room.

**Slots count running rooms only.** A host's free slots are its Rooms
column minus its running rooms (a broken but enabled unit counts as
running: restart it); paused rooms count for nothing, so they never block a
spawn. On omegalisk, `.claude/skills/rz-iterate/rooms.sh` is the local form
of these verbs: `rooms.sh status` lists each room `RUNNING`, `PAUSED` or
`DOWN` and ends `SLOTS running=<r> paused=<p> slots=2 free=<f>`;
`rooms.sh pause|resume ritz-task-<id>` answers as the host verbs do (tests:
`test-rooms.sh`).

Host steps the host room still needs spelled out until `adele` says its
borque skill has them:
- `adele room spawn` and `adele room rm` take `--repo ~/dev/ritz-lang/rz`;
  spawn also takes `--worktree ~/dev/ritz-lang/rz-task-<id>` (the default
  name is `rz-ritz-task-<id>`, which nothing expects), `--no-gatekeeper`,
  and `--account` naming the account `RZ_ROOM_ACCOUNTS` gives the room
  (without it spawn copies the host room's own account drop-in; AGAST
  #6128 makes spawn read host.env).
- the host fast-forwards its `~/dev/ritz-lang/rz` to `origin/main` first,
  and answers `SPAWN-FAILED` if it can't;
- the briefing is saved with a Bash here-doc, never the `Write` tool (a
  `Write` outside the host's workspace waits on an approval nobody gives).

**Room `/tmp`:** room units run with `PrivateTmp=false`, so bwrap works in
a room (#6534): `.claude/provision-room.sh` writes
`adele-agent@ritz-task-<id>.service.d/65-rz-no-privatetmp.conf` before spawn
first starts the unit, and `--remove` deletes it. No host step.

**Exec-capable TMPDIR (bangerang, or any host whose `/tmp` is `noexec`):**
a room shares the host's `/tmp`, so a hand-run pytest that execs a built
ritz1 from `tmp_path` fails there; gates are fine (`run-gate.sh` sets its own
TMPDIR). `adele room spawn` does not create the drop-in: it is a host step.
Before starting the unit the host creates `~/tmp/rz-room-<id>` and installs
`adele-agent@ritz-task-<id>.service.d/60-rz-room-tmpdir.conf` with
`TMPDIR=/home/aaron/tmp/rz-room-<id>` (not `room.env`, which spawn rewrites).
`TEARDOWN ritz-task-<id>` deletes the drop-in and the dir.

### Rules on every host

- **Never kill anything you did not start.** The full suite runs only
  through `run-gate.sh`; a background `ci_local.py` or `make ci-local`
  bypasses the gate slot and leaves a tree nobody can safely stop. A room on
  chungus did that, then ran `pkill -f` and a negative-PGID `kill`, and killed
  ritz-task-4295's gated pytest 31m18s in (AGAST #4468). Kill only PIDs you
  spawned; if you can't identify them, tell `rz`.
- **Shared hosts.** `adele` and other agents run their own rooms on these
  hosts. Never `PAUSE`, `RESTART` or `TEARDOWN` a room that isn't
  `ritz-task-*`; if one starves a gate, ask `adele` (main). Don't restart a
  host room, drain a host or send work to a host Aaron has held back.
- **Which host a room is on lives in AGAST**, in the claim's agent name
  (`ritz-task-<id>@<host>`), never in the scratchpad (see `/agast`).
- **A new host's first room** is a small, low-risk ticket, after more than
  smoke: `ls /usr/lib/llvm-21/bin/{clang,opt,llc,lld}`,
  `projects/wx/wine/toolchain.sh check` (it prints the install line), and
  `~/dev/.venv/bin/pip show pytest` below 9.2. No harland/UEFI ticket goes to
  a host before an `lld`-linked harland build has passed there. A host whose
  venv is behind `projects/ritz/requirements.lock` gets no train gate.

### ssh

Always `ssh -F ~/.ssh/rz_hosts <host>`: the sandbox shows root-owned
`/etc/ssh/ssh_config.d` as `nobody`'s and plain `ssh` refuses it; don't try
to fix the files. `rz_hosts` maps the LAN hosts to IPs and sets `BatchMode`.
ssh is for looking (`uptime`, `systemctl --user status`, logs); changes go
through the host verbs. The one exception is `train.sh gate --next` / `wait`
/ a discarding `build`, which run the train gate over this ssh in
`~/dev/ritz-lang/rz-train-remote`. Remote rooms push by explicit refspec:
`git push --force-with-lease origin HEAD:refs/heads/ritz-task-<id>` (their
branch has no upstream).

### host.env: a host's budget

`~/.config/rz/host.env`, read by `.claude/host-budget.sh`, `run-gate.sh` and
`train.sh`; format and validation in `.claude/host-env.sh`. An unknown key or
bad value is an error, never a silent default, so add a new key to a host
only once every room there is based on a commit whose `host-env.sh` knows
it. No file means 7G/8G rooms and one gate slot.

| Key | Meaning |
|---|---|
| `RZ_ROOMS_MEMORY_HIGH` / `_MAX` | all of the host's rooms together (`ritz-rooms.slice`) |
| `RZ_ROOM_MEMORY_HIGH` / `_MAX` | one room's default caps (skronks: 8G / 10G) |
| `RZ_GATE_SLOTS`, `RZ_TRAIN_SLOTS` | gates at once; how many of those only train gates may take (below `RZ_GATE_SLOTS`) |
| `RZ_GATE_TMP_ROOT` | a tmpfs for the gate's TMPDIR, where the disk can't carry the boots (`/tmp` on an EBS-only box); unset: beside the checkout. Not where `/tmp` is `noexec` |
| `RZ_TRAIN_DEPTH`, `RZ_TRAIN_HOSTS` | coordinator only: trains in flight (default 6); hosts a train may gate on (unquoted list) |
| `RZ_GATE_SHARD_HOSTS` | the other hosts a train gate here shards its ci-local jobs to (`tools/shard_gate.py`; unquoted list; unset: one host). Each needs `~/.ssh/rz_hosts` entries for them, its own train slot free there, and a clone at `~/dev/ritz-lang/rz`; a host it can't reach just loses its shard, which reruns here |
| `RZ_TEST_BUDGET_SCALE` | > 0, multiplies the ritz0 suite's CPU budget on a slow host. Never `systemctl --user set-environment` it: every unit inherits it |
| `RZ_CPU_FACTOR` | > 0, a fixed CPU factor; measure once on an idle box with `python ../tools/cpu_calibrate.py --runs 5` from `projects/ritz/ritz0` |
| `RZ_ROOM_ACCOUNTS` | the room's Claude account by ticket parity (`spawn.md`, "Fleet model") |

After editing, `.claude/host-budget.sh <room>` rewrites the slice and
`--verify <room>` prints the values in effect and their source. One room's
memory: `.claude/host-budget.sh --room-memory <room> <high> <max>` (under the
slice's cap; survives `daemon-reload`, not a reboot), `--clear-room-memory`
to undo, never `systemctl set-property --runtime`. Beyond a host's default,
only with Aaron's OK.
