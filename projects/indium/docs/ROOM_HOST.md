# The Indium room host: `roomd`

A machine running Indium joins Borque as a host with the capability
`harland`. A run that needs real Ritz OS is placed on it. The host checks
out the run's base, starts an agent room as a svcd service, and the agent
edits, builds with ritz1, runs `rz test` and pushes its branch, all on the
guest. Borque pauses, resumes and tears the room down as it does on a Linux
host.

This is the design for milestone H (AGAST #7175), from card H0 (#7176).
Every H build card works from it. Aaron decided the frame on 2026-12-25:

1. A native Ritz host daemon. No Python, no systemd, no `lx` port of hostd.
2. It speaks Borque's hostd protocol (HTTPS, the host dials out), not the
   rz-iterate chat verbs. The wire contract is the JSON schemas in
   `borque/hostd/schemas/` in the Borque repository.
3. First jobs are native only: edit, build with ritz1, `rz test <pkg>` for
   packages that pass on Harland, push the branch. Train gates and boot
   gates stay on Linux hosts.
4. Release 1.1 Afterglow.

The first target is Indium under QEMU/KVM on a fleet host. EC2 waits for
TCP over ENA (#6243).

Related: [SUPERVISOR.md](../../harland/docs/SUPERVISOR.md) sections 15-26
(svcd; section 26 is the instances this design adds),
[SYSTEM.md](../../harland/docs/SYSTEM.md) (jobs, capabilities, the kernel's
tables), [PERSISTENT_TREE.md](../../harland/docs/PERSISTENT_TREE.md) (the
pool, locked homes), [PARITY.md](../../steven/docs/PARITY.md) (steven),
`projects/adele/lib` (the Ritz room client), `borque/hostd/` and
`borque/docs/design/borque-v1-proposal.md` in the Borque repository.

## 1. The shape

```
fleet host (Linux, KVM)
 └── qemu: Indium guest
      kernel ── init ── svcd
                          ├── job system/roomd        ← /etc/services/roomd.toml
                          │     dials Borque over HTTPS; holds svcd.admin `instances` on room@
                          ├── job system/room@ritz-task-7176  ← instance of /etc/services/room@.toml
                          │     adele ── steven ── rzsh, rz, ritz1, deckard
                          └── job system/room@ritz-task-7180
      pool: /var/lib/roomd   mirrors/, rooms/<room>/, secrets/   (machine key)
```

Three pieces, each a card:

| Piece | What it is | Card |
|---|---|---|
| `roomd` | the host daemon: Borque's protocol, the verbs, the mirrors | H6 #7182, H9 #7235 |
| `room@<name>` | one room: an instance of a signed template manifest, its own job, limits and narrowed namespace | H1 #7177, H2 #7178 |
| adele + steven | the room client and the agent inside it | H4 #7180 |

## 2. The daemon

### 2.1 Where it runs

**A system service**, `/etc/services/roomd.toml` in the image, `enabled =
false` so an ordinary Indium boot does not start it. A room host enables
it once (`svc enable --now roomd`) from the provisioning session (§8.3).

Not a user service of a fleet account. A user service starts at login
(SUPERVISOR.md §22.5) and nobody logs in to a fleet host. A `start =
"boot"` user service gets no storage but `/tmp`, so it could keep no
mirror, no worktree and no token, and it can't hold an svcd.admin right
other than `user`.

### 2.2 Its manifest

```toml
name = "roomd"
exec = "/bin/roomd"
args = ["--config", "/var/etc/roomd.toml"]
enabled = false
restart = "on-failure"
after = ["resolver", "net"]
serves = ["roomd.admin"]
memory_mib = 512
procs_max = 24

[[cap]]
kind = "namespace"
path = "/var/lib/roomd"
rights = ["read", "write", "create", "delete", "list", "execute"]

[[cap]]
kind = "namespace"
path = "/var/etc/roomd.toml"
rights = ["read"]

[[cap]]
kind = "namespace"
path = "/bin"
rights = ["read", "execute"]

[[cap]]
kind = "namespace"
path = "/etc"
rights = ["read"]

[[cap]]
kind = "resolver"
rights = ["read"]

[[cap]]
kind = "net"
rights = ["attach"]

[[cap]]
kind = "connect"
service = "svcd.admin"
rights = ["instances"]
template = "room"
```

| It holds | For |
|---|---|
| NAMESPACE `/var/lib/roomd`, all rights | mirrors, rooms' directories, its record, secrets (§8.3) |
| NAMESPACE `/bin` (read, execute) | `deckard` for the mirror and checkout work it does itself |
| NAMESPACE `/etc` (read) | the CA bundle, `resolve.toml`, `os-release` |
| RESOLVER, `net` | Borque, the git remotes (`net` is H-D4's capability, #7230) |
| CONNECT `svcd.admin` with `instances` on the template `room` | create, start, stop, enable, disable, read and remove `room@*`, and nothing else (SUPERVISOR.md §26) |
| serves `roomd.admin` | the operator's commands: enrol, accounts, keys (§8.3) |

`spawns = true` is needed for deckard; its children run in roomd's job.
It holds no CONNECT on a room: it talks to rooms only through svcd and
their files.

**Nothing else on svcd.admin.** Not `view` or `control` on the system
set, not `install`. A compromised roomd can make rooms, which hold no more
than the template grants, and end them.

### 2.3 Its configuration

`/var/etc/roomd.toml`, the analogue of hostd's `hostd.toml`, written at
provisioning:

```toml
borque_url = "https://borque.lab.amazingland.live"
host = "indium-1"
adele_url = "wss://adele.lab.amazingland.live"
room_memory_mib = 2048        # each instance's ceiling (§5)
room_cpu_weight = 100
max_rooms = 6

[projects.ritz]
remote = "git@github.com:ritz-lang/rz.git"
base = "main"
```

### 2.4 Its files

Everything is under `/var/lib/roomd`, a state dataset (`state/roomd`,
SUPERVISOR.md §9.1) under the machine key:

| Path | Holds |
|---|---|
| `secrets/host.token` | the Borque host token, mode 0600 |
| `secrets/adele.token`, `secrets/agast.token` | the Adele and AGAST tokens rooms are given |
| `accounts/<name>.env` | one `CLAUDE_CODE_OAUTH_TOKEN=` line each; names go in hello's `accounts` |
| `keys/<project>/id_ed25519`, `keys/<project>/known_hosts` | the push key and the remote's host key |
| `mirrors/<project>.git` | a bare mirror of the project (§7) |
| `rooms.toml` | roomd's record: each room's run, gen, project, base, account, state. hostd's `rooms.json` |
| `rooms/<room>/` | one room's directory, the instance's `dir` (§8) |

## 3. A room is an instance of a template

**Recommended (H-D1, #7227): a signed template manifest with instances.**
svcd builds it in H1 #7177; SUPERVISOR.md §26 is the svcd half.

The image ships `/etc/services/room@.toml`. roomd asks svcd.admin for
`instance create room <name>` with the parameters the template declares.
svcd makes `room@<name>`, records it in `/var/lib/svcd/instances/`, and the
instance is then a service like any other: `svc status room@ritz-task-7176`,
its states, its log, its crash budget (SUPERVISOR.md §15, §20, §5.3).

```toml
name = "room@"
exec = "/bin/adele"
args = ["agent", "--room", "${instance}", "--server", "${adele_url}",
        "--name", "${instance}", "--model", "${model}",
        "--steven", "/bin/steven", "--state", "${dir}/run/adele.state"]
enabled = false
restart = "on-failure"
spawns = true
health_ms = 60000
memory_mib = 8192            # an instance may ask for less, never more
cpu_weight = 100
procs_max = 24

[instance]
root = "/var/lib/roomd/rooms"     # dir = root/<instance>, made by roomd
params = ["adele_url", "model", "account"]
path_params = ["project"]         # may appear in a [[cap]] path (§7)

[env]
HOME = "${dir}/home"
PATH = "/bin"
TMPDIR = "${dir}/tmp"
STEVEN_WORKSPACE = "${dir}/work"
STEVEN_CONFIG_DIR = "${dir}/home/.steven"
STEVEN_ACCOUNT = "${dir}/secrets/account.env"
ADELE_TOKEN_FILE = "${dir}/secrets/adele.token"
ADELE_AGAST_TOKEN_FILE = "${dir}/secrets/agast.token"
BORQUE_TOKEN_FILE = "${dir}/secrets/run.token"
RITZ_PATH = "${dir}/work/projects"

[[cap]]
kind = "namespace"
path = "${dir}"
rights = ["read", "write", "create", "delete", "list", "execute", "derive"]

[[cap]]
kind = "namespace"
path = "/bin"
rights = ["read", "execute"]

[[cap]]
kind = "namespace"
path = "/var/lib/roomd/mirrors/${project}.git"
rights = ["read", "list"]

[[cap]]
kind = "namespace"
path = "/share"
rights = ["read", "list"]

[[cap]]
kind = "namespace"
path = "/etc"
rights = ["read", "list"]

[[cap]]
kind = "resolver"
rights = ["read"]

[[cap]]
kind = "net"
rights = ["attach"]
```

Why this and not the other two:

| | Template instance | Transient service (a whole manifest over svcd.admin) | roomd writes a user manifest, `svc --user enable --now` |
|---|---|---|---|
| Who approves the capability list | whoever signed the image: it is the template's, fixed | each request: the trusted prompt, which nobody answers on a fleet host, or standing authority to grant anything svcd holds | nobody need: a user service holds a subset of a session |
| Needs a login | no | no | yes: svcd knows a user by an announced session (SUPERVISOR.md §22.2) |
| After a reboot | instances are recorded, and enabled ones start with the boot set | lost, or a second record format | the home is locked until a login (SUPERVISOR.md §22.5) |
| What a caller can vary | the declared parameters, each bounded | anything | anything the account holds |

**Signing and approval.** svcd checks the template's signature as it checks
every image manifest (SUPERVISOR.md §10). An instance adds no capability:
`${dir}` is svcd's, `root/<instance>`, and a path parameter is one path
component (`[a-z0-9-]{1,32}`) in a place the template fixed, so a caller
can't name a path the template did not. The other parameters go only into
`args` and `env`. So no prompt is needed, and the open question of elevating
off the display (O-D4, #7123) is not on this path. An installed template
(SUPERVISOR.md §21.5) is refused in v1: only the image's.

**Names.** An instance serves no name, so a room costs none of the
kernel's 64 service names a boot (SUPERVISOR.md §15.4). roomd's one name is
`roomd.admin`.

## 4. The Borque protocol subset

### 4.1 The exchange

roomd is hostd's client half (`hostd/client.py`, `hostd/transport.py`) in
Ritz: HTTPS only, no redirects, `Authorization: Bearer` with the host
token, bodies under 64 KiB, answers under 1 MiB, and the same reaction to
each status (401 stop, 403 retired, 409 on hello or heartbeat a new hello,
409 or 404 on a lease a lost command, 400 or 413 on a result rejected,
anything else retried). Every message it sends and every one it accepts is
checked against the schema in `borque/hostd/schemas/`; H6 vendors them as
test fixtures and replays them.

| Message | Route | roomd |
|---|---|---|
| enrol | `POST /enroll` with the enrolment code | `roomd enrol` (§8.3), once |
| rotate | `POST /tokens/rotate` | at 60 days, as hostd |
| hello | `POST /hosts/<h>/hello` | at start, and after a 409 |
| heartbeat | `POST /hosts/<h>/heartbeat` | every `heartbeat_secs` the hello answer gives, clamped 5 to 300 s |
| poll | `GET /hosts/<h>/commands?wait=30` | a long poll, 45 s client timeout |
| lease | `POST /commands/<id>/lease` | before running anything |
| run token | `POST /commands/<id>/run-token` | spawn only, once |
| result | `POST /commands/<id>/result` | `ok`, `failed` or `refused`, retried until accepted |

roomd runs one command per room at a time, as Borque already queues them,
and different rooms' commands at once, each in a task of its own on
`ritzlib.async`.

### 4.2 The verbs

| Verb | roomd | Card |
|---|---|---|
| `probe` | §4.4; `ok{capabilities, failed}` | H6 |
| `update_mirror` | `deckard fetch` into `mirrors/<project>.git`; `ok{project, sha}` | H6 |
| `spawn` | §4.5 | H6 |
| `pause` | `svc disable --now room@<r>`; `ok{room, unit, action}`, `unit` = `room@<r>` | H6 |
| `resume` | `svc enable --now room@<r>`; adele resumes the session (§6) | H6 |
| `restart` | `svc restart room@<r>` | H6 |
| `teardown` | §4.6 | H6 |
| `inspect` | the mirror's `<room>` tip, its merge-base with `<base>`, the commit count, `patch-id --verbatim` | H9 |
| `archive_branch` | push the tip to `refs/borque/archive/<room>-g<gen>` | H9 |
| `delete_branch` | push a delete with a lease on the sha | H9 |
| `archive_room` | the Adele server's room archive call over HTTPS | H9 |
| `nudge` | start the instance if it is not running, else post the poke to the room as hostd's `adele room spawn --poke` does | H9 |
| `update_runtime` | refused, `not_implemented`: the runtime is the image, and an image moves by `updated` (SUPERVISOR.md §11) | never |

A verb roomd does not run yet is `refused{not_implemented}`. Borque parks a
run in NEEDS_HUMAN on that today; H-D5 (#7231) recommends hello lists the
verbs a host runs so Borque never sends another. Until H9, a run on an
Indium host stops at its closing steps.

### 4.3 What hello and heartbeat report

| Field | hostd reads | roomd reads |
|---|---|---|
| `hostd_version` | its package | `roomd-<indium version>`, matching `^[0-9A-Za-z.+-]{1,64}$` |
| `runtime_sha` | `git rev-parse HEAD` of its checkout | the image's commit: `SOURCE_SHA`, the full 40 hex, which H6 adds to `/etc/os-release` beside `BUILD_ID` |
| `resources.mem_total_mib` | `/proc/meminfo` MemTotal | `/sys/mem/total_pages` × 4 KiB |
| `resources.mem_available_mib` | MemAvailable | `/sys/mem/free_pages` × 4 KiB, less what running rooms may still take up to their ceilings |
| `resources.load_*` | `getloadavg` | roomd's own 1, 5 and 15 minute averages of RUNNING processes in `/sys/proc/table`, sampled every 5 s |
| `resources.cpus` | `cpu_count` | `/sys/cpu/count` |
| `resources.disk_*` | `disk_usage(home)` | the pool's free and total bytes: `/sys/storage/free_bytes` and `total_bytes`, which H6 adds |
| `capabilities` | the probe | §4.4 |
| `mirrors` | its mirrors' tips | each `mirrors/<p>.git` `refs/heads/<base>` |
| `rooms[].turn` | `adele room health` `turn_in_progress` | `${dir}/run/adele.state` `turn` (H4) |
| `rooms[].health.unit_active` | systemd `active` | svcd state `starting` or `ready` |
| `rooms[].health.connected` | adele | `adele.state` `connected` |
| `rooms[].health.worktree` | the directory exists | `${dir}/work` exists |
| `accounts` | its account files | the names in `accounts/` |
| `commands_switch` | config | always `true`; placement requires it |

`mem_available_mib` is what Borque's placement subtracts a run's
reservation from (`placement.py`), so roomd reports headroom, not free
pages: a room may grow to its ceiling, and two rooms placed on the free
pages of one would starve each other.

### 4.4 The probe

hostd runs its probe in a transient systemd unit; roomd runs its own
checks in its job, each a file or a call:

| Capability | `ok` when |
|---|---|
| `harland` | always; `version` is the Indium version. New in H7 |
| `git` | `/bin/deckard` runs; `detail = "deckard"` |
| `adele` | `/bin/adele` runs, `secrets/adele.token` is present |
| `agast` | `secrets/agast.token` is present |
| `disk` | the pool is `mounted` (`/sys/storage/state`) and writable |
| `mirror.<p>`, `git-ssh.<p>` | the mirror exists; the key and known host exist and `deckard ls-remote` reaches the remote |
| everything else in the vocabulary (`python`, `claude`, `linger`, `llvm*`, `qemu-system-x86_64`, ...) | `ok: false`. `claude` is the Claude Code CLI; steven is not it |

### 4.5 Spawn

hostd's eight steps (`hostd/spawn.py`), one for one:

1. **Checks without git.** The briefing is UTF-8, the deadline is ahead,
   the project is in `roomd.toml`, the room is not a protected name, the
   model is one of Borque's four (every one runs under steven), and
   `rooms.toml` and `rooms/<room>` hold no other placement of it.
2. **The mirror.** `update_mirror`, then `base_sha` must be an ancestor of
   the mirror's `refs/heads/<base>` (`deckard merge-base --is-ancestor`,
   H3).
3. **The profile.** `.borque/profile.toml` at `base_sha` (`deckard show`).
   The same checks: project, `room_prefix`, `needs` within the command's
   `needs`, `min_free_disk_gib` against the pool. Its `[hooks]` are Linux
   shell scripts and are not run: H7 adds a `[platform.harland]` table to
   the profile schema, which may set `reserve_mem_gib` and `hooks` of its
   own (argv, run with no shell in the room's namespace). v1 needs none:
   the budget hook's work is the instance's limits, provision's is the
   image.
4. **Record and check out.** Write the room to `rooms.toml`, make
   `rooms/<room>/{home,tmp,run,secrets}`, and check out `rooms/<room>/work`
   on a new branch `<room>` at `base_sha`, borrowing the mirror's objects
   (§7, H3).
5. **The room's secrets.** Copy into `rooms/<room>/secrets/`, mode 0600:
   the account file the command names, the Adele and AGAST tokens, and the
   run token (fetched now, once). Copy the project's key and known host
   into `rooms/<room>/home/.ssh/`, with a `config` that names them for the
   remote. Write the briefing to `rooms/<room>/run/briefing.md`.
6. **The deadline again.**
7. **Start the room.** `instance create room <room>` with `adele_url`,
   `model`, `account`, `project` and `memory_mib`, then `svc enable --now
   room@<room>`.
8. **Answer.** `ok{room, worktree, branch, base_sha, start_confirmed:
   true}` only once `adele.state` says `"connected": true` and the briefing
   is posted, within the deadline; else `failed{start_unconfirmed}` and
   the instance is stopped.

A failure after step 4 leaves the record and the directory for teardown,
as hostd does, so Borque's cleanup teardown can find them.

### 4.6 Teardown

hostd's teardown calls `adele room rm`, which checks the branch against
`merged_as` (or `given_up`), removes the worktree and archives the room.
roomd does the same work itself: the room's branch tip on the remote must be
`merged_as`'s ancestor or equal (or the command says `given_up`), then `svc
disable --now room@<r>`, `instance remove room <r>`, wipe the room's copied
secrets, delete `rooms/<r>/`, and drop the record. `ok` carries hostd's
fields; `hooks_run` is always 0.

## 5. Limits

### 5.1 What there was

Before H2 a job had no ceiling on memory, CPU or processes. A page fault
that finds no frame ends the process that faulted, exit 137
(`kill_out_of_memory`), and the scheduler was round robin at 100 Hz with no
weights, a process homed on one CPU for its life. One room could take the
machine's memory, its CPUs or its process table.

### 5.2 What H2 added

Three keys any manifest may have, each charged to the job and to every
job above it, so roomd's own job and the `system` job bound the sum:

| Key | Type | Default | At the limit |
|---|---|---|---|
| `memory_mib` | integer, 16 to the RAM | none, no limit | the process whose page would pass it is ended, exit 137, `[oom] job <id> at its limit` (H-D2, #7228) |
| `cpu_weight` | integer, 1 to 1000 | 100 | none: a share, not a cap. Each CPU picks among jobs with runnable processes in proportion to weight, then round robin within the job |
| `procs_max` | integer, 1 to `MAX_PROCS` | none | `Spawn` returns `Again`; the caller sees its spawn fail |

Charged memory is the pages a job's processes hold (`mem_bytes`, summed),
counted at allocation and freed at unmap or exit. `/sys/job/<id>/` gains
`mem_bytes`, `mem_max`, `cpu_ns`, `procs` and `oom_kills`, which roomd
reads and `svc status` prints.

**Decided (H-D2): end the process, not the room.** A build that runs
out of memory is the agent's ordinary failure, not an attack: it sees
`ritz1: out of memory` or exit 137 and runs the build again with fewer
jobs. The room keeps its session. If the process ended is the service's
first (adele), svcd counts it a crash with reason `memory` and restarts it
on the usual budget (SUPERVISOR.md §5.3), and steven resumes the session
(§6). Either way, no other room and not the host are touched, which is the
milestone's DONE WHEN.

### 5.3 How many rooms fit

The kernel's tables were fixed at boot at `MAX_PROCS` 128, `MAX_JOBS` 64,
`PIPE_MAX` 64, `NS_ROOTS_MAX` 64. A room, at its busiest (a build at `-j 2`
under a Bash tool call while steven streams a turn):

| Resource | One room | The base system | Rooms that fit |
|---|---|---|---|
| processes | adele, steven, a shell or two, `rz`, two `ritz1`, a linker, its log collector: about 10 | init, svcd, netd, resolvd, sshd, authd, roomd, svcstore and a collector each: about 20 | (128 - 20) / 10 = 10 |
| jobs | 1 (its own), and a group per tool command steven stops as a whole | about 12 | 190 groups, past the 64 slots kept for jobs |
| pipes | the collector's, each tool command's stdout and stderr, `rz`'s children: about 6 | about 12 | (64 - 12) / 6 = 8 |
| narrowed paths | 1 (`${dir}`; `/bin`, `/share`, `/etc` and its mirror are shared roots) | about 8 | 56 |
| memory | two ritz1 steps at 406 MiB peak (`test_oom_build_boot.sh`), steven, adele, deckard: `room_memory_mib` 2048 | about 512 | (RAM - 512 MiB) / 2048: 7 in 16 GiB |

So pipes bound first, then processes, then memory, at six to eight rooms.
H2 raised the tables, which are arrays of small records: `MAX_PROCS` 512,
`MAX_JOBS` 256, `PIPE_MAX` 256, `NS_ROOTS_MAX` 256. Then memory binds,
which is the limit to have. These are estimates; H8 measures them and
records the numbers in §11.

`procs_max = 24` in the template keeps one room's `rz test -j` from taking
the process table from the rest.

## 6. Pause and resume

**Decided by the frame: stop and start, the session resumed.** There are
no signals and a job can't be frozen (its states are `Free`, `Live`,
`Ending`), and a freeze would not help: a paused room's TLS sessions to
the Claude API and the Adele server would time out under it, and Borque
pauses a room to free the host, which a frozen job does not.

- **pause**: `svc disable --now room@<r>`. svcd stops it (SUPERVISOR.md
  §16.3): adele has no control page, so its job is ended. The worktree, home
  and secrets stay. A turn in flight is lost, as on Linux, where pause stops
  the unit.
- **resume**: `svc enable --now room@<r>`. adele starts, reads the session
  id it recorded in `${dir}/run/adele.state`, and starts steven with
  `--resume <id>` (H4). steven keeps its sessions in
  `${dir}/home/.steven`, so the conversation survives.
- **The state file** is one JSON object on a line, replaced whole on each
  change: `{"connected": true, "turn": "working", "session":
  "1790000000123"}`, `turn` `idle` or `working`, `session` empty before the
  first. A killed adele leaves its last state behind, so roomd trusts
  `connected` and `turn` only while the instance runs.
- **A reboot** is a resume of every enabled instance, and a pause of
  every disabled one: the instance records are on the pool.

## 7. The checkout

**A bare mirror per project per host, and per room a repository that
borrows the mirror's objects.** A full clone of the monorepo took 456 s on
the guest. The mirror is fetched once; each spawn writes only a checkout
and a small `.git`.

- `mirrors/<project>.git` is a bare repository fetched with
  `+refs/heads/*:refs/heads/*`. roomd alone writes it, serialised per
  project, and never prunes it while a room borrows from it.
- `rooms/<room>/work` is `deckard clone --shared --no-checkout` from the
  mirror, then `deckard switch -c <room> <base_sha>`. Its `.git` is a
  directory of its own whose `objects/info/alternates` names the mirror's
  `objects`, git's on-disk form of `git clone --shared`, so git on a Linux
  host reads one and deckard reads one git made. New objects, the index and
  the refs are written in the room's own `.git`.
- **Not a linked worktree.** `git worktree add` keeps each worktree's
  `HEAD` and index in the mirror's `worktrees/<name>/` and writes new
  objects into the mirror, so every room would need write on the mirror,
  and so on every other room's history. With alternates the room needs only
  read on the mirror.
- The clone's `origin` is the project's remote, so the agent's `deckard
  push origin <room>` goes to the remote with the room's key, not into the
  mirror.
- Both are on the pool under `/var/lib/roomd`. The room's namespace adds
  its project's mirror read-only: the template's `[[cap]]` with `path =
  "/var/lib/roomd/mirrors/${project}.git"` and `rights = ["read", "list"]`,
  `project` being a path parameter (SUPERVISOR.md §26.2).

H3 #7179 builds the bare mirror and its fetch, `clone --shared`,
alternates on read and write, `merge-base --is-ancestor` and `show
<sha>:<path>`, the plumbing spawn needs. H9 builds what inspect and the
closing verbs need: `rev-list --count`, `patch-id --verbatim` byte for byte
with git's, `push --force-with-lease` and a delete refspec.

## 8. The agent in a room

### 8.1 Its processes

The instance's first process is `adele agent`, the Ritz room client. It
joins the room over TLS WebSocket, takes each message, runs steven
headless (`-p`, stream-json in and out) in `${dir}/work`, and posts the
reply. adele restarts steven when it dies. steven's Bash tool runs
`/bin/rzsh`, which H4 gives `&&`, `||` and `$(...)`; agent commands use
them constantly. steven's bwrap sandbox is Linux only and is off: the
instance's namespace is the sandbox.

### 8.2 What it holds

The template's list, exactly (§3):

| It holds | So it can |
|---|---|
| NAMESPACE `${dir}`, all rights, with `derive` | edit, build and test its checkout; steven narrows a tool's view from it |
| NAMESPACE `/bin` (read, execute), `/share` and `/etc` (read, list) | run `rz`, `ritz1`, `deckard`, `rzsh`; read the CA bundle and the resolver config |
| the project's mirror, read (§7) | read the objects its checkout borrows |
| RESOLVER, `net` | reach the Claude API, the Adele server, AGAST, Borque and the git remote |
| SPAWN on its own job (`spawns = true`) | run tools and builds, all inside the room's job and its limits |

It holds nothing on svcd.admin, nothing of roomd's, no other room's
directory, no home, no device. Anything it starts is in its job, so a
teardown or a limit takes all of it.

**Network (H-D4, #7230).** NetAttach requires a capability, which a
manifest grants with the `net` kind (SUPERVISOR.md §26.5), so egress is
granted, as everything else is. v1 rooms reach any host, as on a Linux host; an
allowlist is a later card.

### 8.3 Secrets

Every secret a room host holds is a file under `/var/lib/roomd`, a state
dataset under the machine key: no account logs in, so no home is ever
unlocked (PERSISTENT_TREE.md, locked homes), and nothing a room host needs
can be in one.

| Secret | Arrives | Kept | A room gets |
|---|---|---|---|
| enrolment code | `borque host enroll \| ssh op@indium roomd enrol` | never: spent at `/enroll` | nothing |
| Borque host token | the answer to enrol; rotated at 60 days | `secrets/host.token` | nothing |
| run token | `POST /commands/<id>/run-token`, per spawn | the room's `secrets/run.token` | its own run's |
| Claude credential | `roomd account add <name>` from stdin | `accounts/<name>.env` | a copy of the one its spawn names |
| git push key | `roomd key add <project>` from stdin, with the known host | `keys/<project>/` | a copy in `home/.ssh` |
| Adele, AGAST tokens | `roomd token add adele\|agast` from stdin | `secrets/` | a copy |

**Recommended (H-D6, #7232).** The `roomd` commands connect to
`roomd.admin`; CONNECT on it comes from an account bundle grant, `roomd`
(`adduser --roomd`, as `--hypervisor`), so the operator logs in over ssh
with a key and pipes the secret in. No secret is on argv, in a home or in
the image.

**The machine key (H-D3, #7229).** The machine key is a boot passphrase or
a TPM seal (harland `FULL_DISK_ENCRYPTION.md`, "Unlock by TPM"). Until the
fleet host gives each guest a swtpm, recommended: the fleet host
hands the pool's passphrase to the guest at boot (QEMU `fw_cfg` or a
virtio-serial line, read once by init, never written to the pool) from a
file on the fleet host. The hypervisor can read guest memory anyway, so it
adds nothing to what must be trusted. A swtpm seal replaces it.

A room's agent can read its own copies: steven needs the Claude
credential to work and the key to push. That is hostd's exposure too. What
this design adds is that a room can read no other room's, and none of
roomd's own.

## 9. What Borque must change (H7)

In the Borque repository; the borque room builds it, H7 #7183 tracks it.

| Change | Why |
|---|---|
| `harland` in the capability vocabulary (`hostd/probe_unit.py` `UNIT_ITEMS`), so a profile and a run may need it | `borque/runs/api.py` refuses a name no probe produces |
| hello's optional `platform`: `{os: "linux" \| "harland", arch}`, stored on Host and shown in the operator UI | there is no OS field; the UI should say what a host is |
| hello's optional `verbs` (H-D5): Borque enqueues no other, and placement skips a host missing a verb the run will need | today a refusal parks the run |
| no `update_runtime` to a `harland` host | its runtime is its image |
| the profile's `[platform.harland]` table: `reserve_mem_gib`, `hooks` | rz's profile reserves 7 GiB for a Linux room and its gate, and its hooks are bash |
| tests: a host reporting `harland` gets a run that needs it, a Linux host does not | H7's DONE WHEN |

Nothing else in the server assumes Linux: it reads results as opaque
fields, `unit` as a string, and the harness never crosses the wire (hostd
maps every model to `claude`; roomd maps every one to steven).

## 10. The cards, in order

| Card | Builds | Proves in a boot |
|---|---|---|
| H0 #7176 | this document | |
| H1 #7177 | svcd instances of a template (SUPERVISOR.md §26), the `instances` right, the `net` kind and NetAttach's check, the mirror path parameter; manifests that narrow a namespace (today `namespace_path_ok` refuses any path but `/`) | two instances from one template, each sees only its own directory, `svc list` shows both, removing one ends its job, a caller without the right is refused, instances come back after a reboot |
| H2 #7178 | `memory_mib`, `cpu_weight`, `procs_max` in the kernel and the manifest; `/sys/job/<id>/`; the raised tables | one service allocates past its ceiling and only its faulting process ends, with the reason in `svc status`, while a second answers throughout; a CPU-bound service does not starve a second; `test_oom_build_boot.sh` still passes |
| H3 #7179 | deckard bare mirror and fetch, `clone --shared` (alternates), `merge-base --is-ancestor`, `show <sha>:<path>` | a checkout of the monorepo from a mirror, commit, push, timed; git reads it and deckard reads git's |
| H4 #7180 | adele and steven live: a TLS stand-in boot gate, rzsh `&&` `\|\|` `$(...)`, `adele.state`, `--resume` on restart | a room joins, takes a message, edits a file with a compound command, replies; killed steven is restarted; a restarted adele resumes the session |
| H5 #7181 | `rz test <pkg>` on Indium in CI, and the native-passing set (§10.1) | the set a Harland room may be given |
| H6 #7182 | roomd: enrol, hello, heartbeat, poll, lease, result; probe, update_mirror, spawn, pause, resume, restart, teardown; `roomd.admin`; `SOURCE_SHA`; `/sys/storage/free_bytes` | against a local Borque stand-in: enrol, spawn, pause, resume, teardown |
| H7 #7183 | §9, in Borque | Borque's tests |
| H9 #7235 | inspect, archive_branch, delete_branch, archive_room, nudge; deckard `rev-list --count`, `patch-id --verbatim`, `push --force-with-lease`, delete refspecs | the stand-in drives a run through closing |
| H8 #7184 | the proof on a fleet host, against the real Borque | the milestone's DONE WHEN; the numbers in §11 |

H1 waits on O1 #7107 and O2 #7108 and the registry #7021; H6 on H1-H4, O6
#7112 and O8 #7114 (the bundle grant); H8 on H5, H6, H7 and H9.

### 10.1 The native-passing set

A room's own check on a Harland host is build plus `rz test` (§1). These
are the packages whose tests pass under the guest's own `rz test`, built
with ritz1 -> rllvm -> rld on the guest: the set a Harland room may be
given. `projects/indium/rz_test_native.list` is the same list, and CI
proves it on every train: `harland/tools/test_rz_test_boot.sh --set` boots
the dev box once per package, each with a fresh work tree, and every
`rz test` must exit 0 (main.yml, "Boot the dev box and run rz test on each
package of the native-passing set"). One more boot, the ends check, has
`rz test` end a test that spins at `RITZ_TEST_TIMEOUT` and when `rz` is
killed under it. `projects/indium/test/test_rz_test_native.py`
keeps this table, the list and the workflow naming one set.

Measured 2026-12-26 on huburght, KVM, `-smp 4 -m 2G`, three boots at
once, base a390b8b35545: all 90 workspace packages, one boot each. 41 pass,
965 s of boots between them. The seconds are a boot's wall, QEMU and
firmware included (about 10 s of each). This was measured without limits;
once H2 #7178 lands the boot runs each package inside a svcd service with
`memory_mib`, and the set is measured again under a room's limits.
`projects/angelo` was measured alone, the same way, once the user stack
grew to 8 MiB (harland docs/USER_STACK.md).

| Package | Verdict | Seconds |
|---|---|---|
| `projects/angelo` | pass | 54 |
| `projects/audio` | pass | 29 |
| `projects/calc` | pass | 30 |
| `projects/dns/harland` | pass | 15 |
| `projects/fakelan` | pass | 10 |
| `projects/harland/boot_abi` | pass | 14 |
| `projects/harland/driver_abi` | pass | 17 |
| `projects/harland/fat_abi` | pass | 17 |
| `projects/harland/hda_abi` | pass | 20 |
| `projects/harland/libnet` | pass | 16 |
| `projects/harland/net_abi` | pass | 12 |
| `projects/harland/nettools` | pass | 17 |
| `projects/harland/nic` | pass | 45 |
| `projects/harland/nvdisp` | pass | 11 |
| `projects/harland/pcap` | pass | 15 |
| `projects/harland/prof_abi` | pass | 16 |
| `projects/harland/rdb_abi` | pass | 16 |
| `projects/harland/svc` | pass | 19 |
| `projects/harland/sys_abi` | pass | 20 |
| `projects/harland/system` | pass | 86 |
| `projects/harland/trace_abi` | pass | 17 |
| `projects/harland/tracetools` | pass | 18 |
| `projects/harland/usb_abi` | pass | 15 |
| `projects/harland/virtio_abi` | pass | 15 |
| `projects/harland/wifi` | pass | 20 |
| `projects/hexdump` | pass | 10 |
| `projects/imaging` | pass | 27 |
| `projects/imgview` | pass | 31 |
| `projects/indium` | pass | 27 |
| `projects/iris-preview` | pass | 40 |
| `projects/lexis` | pass | 44 |
| `projects/media` | pass | 18 |
| `projects/panic-panda` | pass | 19 |
| `projects/rdb` | pass | 22 |
| `projects/richtext` | pass | 23 |
| `projects/ritz` | pass | 15 |
| `projects/ritz-lsp` | pass | 20 |
| `projects/ritz/tools/ritzgen` | pass | 28 |
| `projects/ritz/tools/unicode-gen` | pass | 49 |
| `projects/ritzunit/inventory` | pass | 34 |
| `projects/venus` | pass | 26 |
| `projects/vidz` | pass | 22 |

**Why every other package is not in the set.** Each row is the first
reason its log gives; a package can have more behind it. "Gap" is a
package that should pass on Harland and doesn't, with its card. "Linux"
is a test that needs what only a Linux host has: a Linux system call or
socket (`ritzlib.net`, io_uring, epoll, signals, `fork`, terminal ioctls),
Linux's `Stat` fields, a Linux executable or host tool, Unix mode bits, or
Linux's answer where Harland gives another. "Python" runs `python3`. No
package's tests needed QEMU.

| Package | Needs | Why |
|---|---|---|
| `projects/ritz/ritzlib/tests` | gap #7264 | test_arena's `mmap` panics the kernel (overflow at memory.ritz:272); then `fork` tests |
| `projects/goliath` | gap #7267 | its `src` reads Linux `Stat` fields: does not build |
| `projects/mausoleum` | gap #7267 | its `lib` reads `st_size`; then sockets |
| `projects/adele` | Linux | builds and runs steven and a fixture server; checks mode 0700 |
| `projects/authd` | Linux | `Stat.st_mode`; asserts Linux's namespace answer |
| `projects/coreutils` | Linux | tests spawn the Linux binaries; `Stat` fields |
| `projects/cryptosec` | Linux | `rt_sigaction`, `protect_pages`, stack-residue probes, the FDE formatter binary |
| `projects/dash` | Linux | sockets, `ioctl` |
| `projects/dns` | Linux | a fixture server over sockets |
| `projects/doom` | Linux | test_audio expects Linux's "no device" |
| `projects/grab` | Linux | sockets |
| `projects/harland` | Linux | timed out at 480 s; test_cap_policy and test_cap_storage assert the host's answers |
| `projects/harland/libvm` | Linux | asserts "Linux makes no VM" |
| `projects/harland/netstack` | Linux | test_slaac's RDNSS lease and a TCP snapshot time budget assert the host's results |
| `projects/http` | Linux | sockets, io_uring |
| `projects/iris` | Linux | runs `/bin/sh` |
| `projects/jamz` | Linux | expects Linux's "no device"; forks a child |
| `projects/larb/tools/ritz-stats` | Linux | spawns its Linux binary |
| `projects/ls` | Linux | spawns its Linux binary |
| `projects/lx` | Linux | 64 of 67 files pass; test_hostpty uses terminal ioctls, test_port runs `/bin/sh`, test_rootfs compares inode numbers |
| `projects/nexus` | Linux | sockets |
| `projects/oci` | Linux | `HOME` for its fixture cache; `Stat` fields |
| `projects/prism` | Linux | `/bin/sh`, sockets, a Linux frame budget |
| `projects/razm` | Linux | spawns a Linux object reader |
| `projects/rld` | Linux | runs the Linux executable it links |
| `projects/ritz-c` | Linux | runs the host's `c89` and its driver |
| `projects/ritzunit` | Linux | `mmap_anon_shared` |
| `projects/rllvm` | Linux | its tests are test.sh against clang; on the guest it finds none |
| `projects/rperf` | Linux | `fork`; asserts Linux has no `/sys/proc/<pid>/home` and maps no shared object |
| `projects/rz` | Python | `python3` key and resolver references; Linux `RangeLocks` |
| `projects/rzsh` | Linux | `fork`, `pipe`, `wait4`; timed out at 480 s |
| `projects/sage` | Linux | test_cli and test_corpus spawn `./sage`, its Linux binary |
| `projects/spire` | Linux | sockets |
| `projects/squeeze` | Python | compares with Python's zlib |
| `projects/ssh` | Linux | sockets; runs `ssh-keygen` |
| `projects/steven` | Python | `python3` runs the stager |
| `projects/tempest` | Linux | sockets; spawns tempest-dump |
| `projects/tome` | Linux | io_uring |
| `projects/valet` | Linux | sockets |
| `projects/vulkan-samples` | Linux | test_memprobe forks |
| `projects/zeus` | Linux | `parent_process_id` and `map_shared`, Linux only in ritzlib |
| `projects/wx` | Linux | 8 of 9 files pass; test_ntkrun asserts Linux makes no VM |
| `projects/z8` | Linux | test_cli and test_test262_runner fork |
| `projects/zloc` | Linux | Unix mode bits (an unreadable directory); spawns its binary |
| `projects/harland/proftools` | no tests | builds; nothing to run |
| `projects/harland/tier1` | no tests | builds; its programs run in harland's boot tests |
| `projects/ritz/ritzlib` | no tests | builds; its tests are `projects/ritz/ritzlib/tests` |
| `projects/ritz/tools/crc32-gen` | no tests | builds; nothing to run |

A package joins the set when its row's cause is fixed: add it to the list
with a timeout three times its boot (at least 120 s), and a row here.
The list's timeouts are hang guards (the CI step keeps its own 45-minute
limit), and a gate runs the boots under the load of a whole train: a limit
is also at least twice the package's slowest wall in a train gate, and is
never lowered. Under gate load `projects/angelo` took up to 162 s,
`projects/calc` 211, `projects/harland/svc` 155 and `projects/audio` 133
(trains 3 to 5, 2026-12-30), hence their 324, 422, 310 and 266.

## 11. Measurements

H8 fills this table on a real fleet host.

| What | Value |
|---|---|
| submit to the room's first turn | |
| a room's checkout of the monorepo from the mirror | |
| a room's build and `rz test` on the guest | |
| a room's memory at its peak | |
| rooms at once before a table or memory binds, and which | |

## 12. Decisions

Decided by Aaron, 2026-12-25 (#7175): the frame in the introduction.
Decided here by what exists: roomd is a system service (§2.1); pause is a
stop and a start with the session resumed (§6); the checkout is a mirror
and a clone that borrows its objects (§7).

Open, each written above as recommended:

| # | Question | Recommended | Card |
|---|---|---|---|
| H-D1 | How svcd starts a room that did not exist at boot | instances of a signed template | #7227 |
| H-D2 | A room at its memory limit | the faulting process ends, not the room | #7228 |
| H-D3 | The machine key with nobody at the console | the hypervisor passes it at boot until the TPM | #7229 |
| H-D4 | A room's network | any host, through a `net` capability; no allowlist in v1 | #7230 |
| H-D5 | A host that runs only some verbs | hello lists them; Borque sends no other | #7231 |
| H-D6 | How secrets reach an unattended host | over ssh into `roomd.admin`, with a `roomd` account grant | #7232 |
