# The supervisor: services, manifests, live swap and rollback

Harland's system services (authd, netd, resolvd, prismd) should run each
in its own job, holding only what a manifest says, and be replaced with a
new build while the machine runs. Rollback should be the same operation in
reverse, and nobody should need root to start it, because there is no root.

This is the design for stage S0 of the service-update epic (AGAST #6009),
from `USERS.md` part 2b, "Updating services while running". Section 1
records what main does today. Sections 2-12 give the design. Section 13
lists the decisions, each decided on its card. Section 14 maps the work
onto the S1-S4 cards.

Related: `USERS.md` (jobs, authd, sessions, keys; stages U1-U6 and K0-K8),
`prism/docs/ELEVATION.md` (the trusted prompt, `sudo`, P1-P5),
`KERNEL_CONTRACT.md` (capability gating, service registration),
`DNS.md` (resolvd), `RING1_DRIVER.md` and `RING2_NET.md` (netd),
`goliath/docs/GOLIATH2_PROPOSAL.md` §6.8 (snapshots and clones) and §8.5
(the system image).

## 1. What exists today

### 1.1 Who starts what

| Service | Started by | Capabilities, and how they arrive | On a crash |
|---|---|---|---|
| init | the kernel, as pid 1 | POWER, DISPLAY, CHANNEL, NAMESPACE, RESOLVER (all rights), INPUT | the machine powers off |
| netd | the kernel, at the seat handoff after the boot self-tests (`kernel/src/main.ritz`, `net_seat_handoff`) | IRQ, MMIO and the link and address pages, granted by the kernel (`net/ring1.ritz`) | the kernel resets the NIC and answers NoDev to NetAddr; svcd, where it runs, restarts netd (§4.3), and a boot with no svcd has no network until reboot |
| resolvd | init (`start_resolvd` in `indium/src/init_modes.ritz`), fire and forget | the ambient three; it becomes the resolver with `ResolverServe`, which needs RESOLVER with GRANT | resolvd supervises itself: `resolvd` runs `resolvd --serve` and restarts it on a failing exit, 3 times, the pause doubling from 250 ms (`dns/harland/src/resolvd.ritz`) |
| prismd | init (`run_split_session`) | DISPLAY and INPUT by `CapGrant` to its pid, the broker channel's end by packed handle down a stdin pipe | init stops prism-session and falls back to the v1 session; no restart |
| prism-session | init, after a 700 ms window in which prismd must not exit | the broker channel's other end, down its stdin pipe | init stops prismd and falls back to the v1 session |
| prism_session (v1) | init (`run_session`) | DISPLAY and INPUT, seeded at spawn | init stays alive and shows the last frame |
| rzsh | init, in `mode=shell` | the ambient three | init returns its status, which powers off |
| apps | prism-session, from `/etc/prism/apps.conf` (`broker/registry.ritz`) | a bundle per registry role; revoked when the app exits | nothing restarts them |

init finds its own DISPLAY and INPUT handles by constant: their packed
index and generation follow `cap_init_bootstrap`'s insertion order
(`INIT_DISPLAY_HANDLE`, `INIT_INPUT_HANDLE`). init's `supervise` loop
polls both split-session processes every 100 ms; when either exits it stops
the other.

### 1.2 How clients find a service

The kernel's registry of service names (§6), and three mechanisms that are
older:

- **By name.** A server calls `ServiceServe` and a client `ServiceConnect`,
  each with a SERVICE capability for the name. `svcd.admin` is reached this
  way.
- **resolvd** serves the name `resolver`. `ResolverServe` and
  `ResolverAttach` are its calls: they take the RESOLVER capability, which
  carries a profile, and give a client the resolver's shared page instead of
  a channel. When resolvd exits, each client's exchange gets
  `EVENT_PEER_CLOSE`; a restarted resolvd serves again and clients attach
  again.
- **netd** is "the registered service" in a kernel slot; tools reach it
  with `NetAttach`, and a restarted netd takes the same slot.
- **sysfs** services call `sysfs_register(prefix)` and get a SERVICE
  capability as their token. Any process can register any free prefix.
- **prismd and prism-session** are joined by a channel that init creates
  and hands to both.

### 1.3 What is missing

- No process runs in a job: jobs are U1 (#5950), not built.
- Spawn is ambient (U4, #5953): any process can start any binary.
- NAMESPACE can't be narrowed (U5, #5954): every service sees the whole
  tree with every right.
- No manifest: what each service holds is written into init's code, the
  kernel's netd path and the services themselves.
- Two restart policies outside svcd's (resolvd's own, none in init), and
  netd's slot and the sysfs prefixes beside the registry of names.
- No signed packages, no clone of the system (Goliath G3, #5622, not
  built), no way to run two builds of one service side by side.

## 2. The model

```
 kernel ── init (root job: mode, bootstrap caps, restarts svcd)
             │
             └── svcd (supervisor; holds JOB on `system` and `users`)
                   ├── job system/authd    ← /etc/services/authd.toml
                   ├── job system/resolvd  ← /etc/services/resolvd.toml
                   ├── job system/prismd   ← /etc/services/prismd.toml
                   ├── job system/updated  ← /etc/services/updated.toml
                   └── job system/netd     ← /etc/services/netd.toml (DEVICE, §4.3)
   users job (created by svcd; authd holds CREATE on it)
       ├── job users/1  (a session)
       └── job users/2
```

Five rules:

1. **A service is a job started from a manifest.** The manifest is the
   whole list of what the service holds. Nothing it isn't given reaches it.
2. **A service is found by name, never by pid or by a handle someone
   passed it.** A name can move from one job to another atomically.
3. **A swap is a new job beside the old one.** The new build starts from a
   new snapshot of the system dataset, proves it is healthy, takes the
   name, and only then is the old job ended. Rollback is a swap to the
   previous snapshot.
4. **State that changes lives outside the system dataset.** The system
   dataset holds only what packages put there, so cloning it for an update
   loses nothing.
5. **An update is a capability, granted on the trusted prompt.** There is
   no root, so there is no user who may update by default.

## 3. The supervisor

### 3.1 init starts it

**Decided: init starts a supervisor, `svcd`, rather than becoming one**
(S-D1, #6024). init's exit powers the machine off, and updating init needs
a reboot. The manifest parser, the health checks and the swap are the code
most likely to change, so they don't belong in pid 1: one extra process is
worth never needing a reboot to update the swap logic.

init keeps only what can't move:

- the boot mode (`boot_mode.ritz`) and the console fallbacks;
- the root job and the bootstrap capabilities (POWER, DISPLAY, INPUT,
  the whole NAMESPACE, RESOLVER);
- the `system` job: it creates it, starts svcd in it, and seeds svcd with
  JOB on `system` (all rights), the capabilities that some manifest may
  grant (§4.3), and a channel back to init;
- svcd's restart: when svcd exits, init starts it again with the same
  seeds, after the same backoff as any service (§5.3).

svcd starts the services. The mode-specific programs stay init's: rzsh in
`mode=shell`, the test suite, `run=`. In the Prism modes, init starts svcd
and svcd starts prismd and the greeter path; the v1 fallback stays in init
until the split session replaces it.

### 3.2 svcd crashing does not stop services

A job must live until it is killed or its last process exits, not end
when the process holding a handle to it does; U1 has to keep that
property (§14). When svcd
dies, its handles go, the services keep running, and init starts a new
svcd. The new svcd **adopts** them:

1. It lists `system`'s child jobs (JOB INSPECT on `system`), and takes a
   handle to each (a kernel call, `JobOpen(parent, child id)`, needing
   INSPECT and handing back the rights the parent handle has).
2. It reads its own record of which job runs which service from
   `/run/svcd/state` (memory only, written before each change).
3. A job in the record and alive is adopted; a job not in the record is
   killed; a record whose job is gone is a crash, and restarts that
   service.
4. It reconnects the control channels by asking each service, by name,
   for a new one (§5.1).

### 3.3 The jobs

- **`system`**, under root: owned by init, delegated to svcd. One child job
  per service, named after the service.
- **`users`**, under root: created by svcd at boot and held by svcd. authd
  gets a handle with CREATE and nothing else (§4.2). Because svcd holds
  `users`, ending authd's job ends no session.
- A service's helpers (a resolvd worker, a future netd TCP worker) are
  spawned into its own job, so a restart takes them with it.

## 4. Capability manifests

### 4.1 The format

**Decided: one TOML file per service at `/etc/services/<name>.toml`, in
the system dataset** (S-D4, #6027). A manifest arrives in the same signed package as
its binary, so a swap changes both together and an attacker who can't
sign can't change either. TOML because the tree already parses it
(`/etc/resolve.toml`, `dns` loader).

```toml
name = "authd"
exec = "/bin/authd"
args = []
after = []                   # names that must be ready first
restart = "on-failure"       # on-failure | always | never
swap = "overlap"             # overlap | stop-start | reboot (§8)
health_ms = 5000             # how long it has to become ready
drain_ms = 2000              # how long the old one has to finish
serves = ["authd"]           # the names it may take (§6)

[[cap]]
kind = "namespace"
path = "/etc/authd"
rights = ["read", "write", "create", "delete", "list"]

[[cap]]
kind = "namespace"
path = "/bin/session"
rights = ["read", "execute"]

[[cap]]
kind = "job"
job = "users"
rights = ["create"]

[[cap]]
kind = "connect"
service = "prismd"
```

A `connect` cap may name rights too: words the service it names defines,
which its server reads in the grant word (§6.2). `svcd.admin` has one,
`swap`. svcd's own names can't be in `serves`.

The rules:

- **The list is exact.** svcd spawns the service with the exact-caps flag
  (U4): no ambient CHANNEL, NAMESPACE or RESOLVER. A service that needs
  `/bin` or a resolver says so.
- **Its own binary** is the one capability not listed: svcd spawns from
  the snapshot the service runs from (§7), and that NAMESPACE stays svcd's.
- **A parse error is a refusal to start**, not a guess: an unknown key, an
  unknown `kind`, a right the kind doesn't have, a path that isn't
  absolute or contains `..`, or a never-grantable kind. Never grantable,
  in any manifest: SPAWN on `system` or root, BLOCK, IRQ, MMIO and SHM.
  These are the kernel's or svcd's own.
- **A manifest can't grant what svcd doesn't hold.** svcd checks each
  `cap` against its own table before it starts a job; one it can't
  satisfy fails the start and names the line.
- **A seed index is not an interface.** A service finds a capability by
  kind and scope (`cap_find(kind, scope)`), as prismd already finds INPUT
  and DISPLAY by kind. No more packed-handle constants and stdin pipes.
- **Every service gets one channel more:** its control channel to svcd,
  seeded at spawn (§5.1).

### 4.2 Today's services

| Service | Holds | Notes |
|---|---|---|
| authd | NAMESPACE `/etc/authd` (rw); NAMESPACE `/bin/session` (read, execute); JOB CREATE on `users`; serves `authd`; connects to `prismd` | the only process that can make a session; `/etc/authd` is a state dataset (§9.1) |
| netd | DEVICE ASSIGN on the NIC, which gives it the IRQ, MMIO, DMA window and link page (§4.3); serves `net` | |
| resolvd | connects to `net`; NAMESPACE `/etc/resolve.toml` (read); RESOLVER GRANT; serves `resolver`; sysfs prefix `/sys/net/dns` | its own restart loop goes: svcd does that |
| prismd | DISPLAY (write); INPUT (read); serves `prismd` and `prismd.broker` | `swap = "stop-start"`: DISPLAY and INPUT can't be held twice |
| updated | DATASET CLONE and SNAPSHOT on the system dataset; WRITE on the clones it made; connects to `net`, `resolver` and `svcd.admin` | §11 |
| sshd | NAMESPACE `/` (read, write, create, list, execute, derive); `spawns = true` | `projects/ssh/etc/sshd.toml`, shipped at `/etc/sshd/sshd.toml`: the boot word `sshd=on` makes init start a second svcd (`svcd /etc/sshd`) beside the mode. It narrows (`derive`) a login's view from its namespace and starts the user's shell in its own job (`spawns`: SPAWN on that job, one seed) |
| svcd | started by init, not from a manifest | holds the union of what manifests may grant; reads `/etc/services`, or the directory its one argument names |

The `sysfs` kind replaces ambient `sysfs_register`: a service may
register only the prefixes its manifest lists (`kind = "sysfs"`,
`prefix = "/sys/net/dns"`).

### 4.3 Capabilities only the kernel can grant

Device capabilities (IRQ, MMIO, BLOCK, a DMA window) are the kernel's to
give: no manifest grants one. What a manifest can grant is the device as
a whole: **a DEVICE capability with an ASSIGN right** (S-D5, superseded).
init holds it (the tenth capability of its bootstrap table) and seeds it
into svcd, which seeds it, narrowed to ASSIGN, into the service whose
manifest lists `kind = "device"`, `rights = ["assign"]`. That service
calls `DeviceAssign` (ritzlib.driver `device_assign`) before it maps
anything, and the kernel gives it the device's IRQ, MMIO windows, link
page and address page, as it gave them to the netd it spawned. The
kernel keeps its safety checks; only the choice of process moved:

- **A new owner.** A live owner is told to exit (`DeviceAssign` answers
  `Again` until it has), and the device goes over only if every quiesce
  confirmed its reset and quarantined no DMA. The new owner's bring-up
  resets it.
- **A frozen owner.** An owner that called `DeviceFreeze` hands the device
  over whole: its DMA runs are mapped in the caller at the same addresses,
  the domain and IOVAs untouched, and the device is not reset
  ([NETD_LIVE_SWAP.md](NETD_LIVE_SWAP.md) section 3). If any run can't move,
  the owner is told to exit and the new-owner path applies.

The kernel never restarts netd: svcd does, from netd's manifest
(`restart = "on-failure"`), on the §5.3 backoff and budget. On a boot that
never runs svcd, a netd that dies leaves networking down. `managed = "kernel"`
still parses, for a service svcd should list and not start; no manifest
uses it. `tools/test_netd_svcd_boot.sh` is the gate: svcd starts netd, a
`kill -9` of netd is restarted by svcd, and DHCP and ping work after it;
`tools/test_netd_crash_boot.sh` kills it under an rperf stream and an ssh
session, then until svcd gives up;
`tools/test_nic_handover_boot.sh` hands the NIC between two test
processes and checks its RX ring indices survive.

## 5. Start, health and restart

### 5.1 The control channel

svcd and each service share one channel. The messages:

| From | Message | Meaning |
|---|---|---|
| service | `Ready` | started, and holding its names (as standby during a swap) |
| svcd | `Ping(n)` / service `Pong(n)` | alive and its loop turning |
| svcd | `Activate` | the name is yours: you may write state now |
| svcd | `Drain` | stop taking new work, finish what is in flight, then `Drained` |
| service | `Drained` | nothing in flight, nothing more will be written; kill me |

A service that serves a name says `Ready` after `ServiceServe` succeeds;
one that serves none says it when its loop starts.

### 5.2 Start-up

svcd reads every manifest, orders them by `after` and starts them in that
order. A service is started when its `after` list is ready. A cycle or a
missing name is reported and those services are not started; the others
are. A service not `Ready` within `health_ms` is killed and counts as a
crash.

### 5.3 Restart on crash

A crash is: the job's first process exits non-zero or faults; three
`Ping`s in a row unanswered (each after 1 s); or `Ready` not sent within
`health_ms`. On a crash svcd:

1. kills the whole job, so no helper outlives it;
2. waits a backoff: 250 ms, doubling, at most 8 s;
3. starts a fresh job from the same manifest and snapshot.

The budget is five restarts in ten minutes. Past it the service is
`failed`: its name stays unregistered, so clients get `NoDev` instead of
hanging; svcd logs it and leaves it until `svc restart <name>` or a reboot.
A clean exit (status 0) restarts only under `restart = "always"`.

A service's clients are not restarted with it. They reconnect (§7.2).

## 6. Service names

### 6.1 One registry, in the kernel

**Decided: one kernel registry replaces the per-service mechanisms**
(S-D2, #6025). It is `harland/kernel/src/ipc/service.ritz`, called through
`ritzlib.service`; [KERNEL_CONTRACT.md](KERNEL_CONTRACT.md) has the calls'
arguments and errors.

| Call | Needs | Does |
|---|---|---|
| `ServiceServe(name, standby)` | SERVICE for `name` with SERVE | registers the caller's inbox for `name`. With no live server it is active; with one it is `Exist`, unless `standby` is set, when it waits as the standby. A name has one standby at most |
| `ServiceHandover(name)` | SERVICE for `name` with HANDOVER | makes the standby the active server, in one step. New connections go to the new server; existing ones stay with the old one |
| `ServiceConnect(name)` | SERVICE for `name` with CONNECT | a channel to the active server, with the grant word of the caller's capability stamped on the attach, as `ResolverAttach` does |
| `ServiceNarrow(any, name, rights, grant)` | SERVICE for any name with DERIVE | a capability for `name` alone, with `rights` at most the caller's and that grant word |

A server's exit frees its name. A standby takes over only by a handover,
never by itself: whoever holds HANDOVER decides.

SERVE comes from the manifest's `serves`, CONNECT from `kind = "connect"`,
and HANDOVER only svcd holds: init starts with SERVICE for any name and
seeds svcd alone with it, and svcd narrows one capability a name into each
service. A process can't serve a name it wasn't given.

Why not a userspace name service: the name service would itself be a
service that needs swapping, and nothing could find it while it swapped.
The registry is small, holds no policy, and its gating is the same
capability check every other syscall makes.

The registry is not the resolver. resolvd resolves DNS names for clients;
service names are the kernel's. resolvd serves the name `resolver`:
`ResolverServe` and `ResolverAttach` are wrappers over the registry. netd's
slot is still its own; it becomes the name `net`.

### 6.2 The grant word

A client's grant word comes from the capability it connected with, never
from its message. resolvd serves profiles and the admin right this way,
`svcd.admin` the swap right (§11), and `updated` will the apply right.

svcd serves `svcd.admin`; a svcd given another directory serves
`svcd.admin<dir>` (`svcd.admin/etc/sshd`). `svc` connects, sends one
request and gets one verdict (`harland/svc/src/svc_admin.ritz`). svcd
refuses a client whose grant word lacks the swap right before it reads what
the client sent. The right reaches:

- a service whose manifest says `kind = "connect"`,
  `service = "svcd.admin"`, `rights = ["swap"]`;
- the console session of a machine without accounts, which init seeds with
  it. A session authd makes has none.

## 7. The swap

### 7.1 The protocol

A swap moves one service from snapshot A to snapshot B. B is a sealed
snapshot of the system dataset that `updated` wrote and verified (§10).

1. **Check the manifest.** svcd reads B's manifest. If it asks for any
   capability A's didn't, the swap needs that addition approved on the
   trusted prompt (§11.2). A parse error ends the swap here.
2. **Start beside.** svcd creates a fresh job `system/<name>.next` and
   spawns B's binary from B's snapshot into it, with B's manifest's
   capabilities.
3. **Standby.** The new process starts, calls `ServiceServe(name,
   standby)` and sends `Ready`. It may read its state; it must not write
   it.
4. **Health.** svcd waits for `Ready` within `health_ms`, then a `Pong`.
   A failure here **aborts**: svcd kills the new job; the old one never
   noticed.
5. **Hand over.** svcd sends the old process `Drain`, then calls
   `ServiceHandover(name)`, then sends the new one `Activate`. From the
   handover on, new connections reach B.
6. **End the old job.** The old process finishes in-flight requests, stops
   writing, and sends `Drained`. svcd kills its job on `Drained`, or at
   `drain_ms`, whichever is first. Its clients' channels get
   `EVENT_PEER_CLOSE` and they reconnect (§7.2).
7. **Watch.** For 30 s after the handover, a crash or a missed `Ping` of
   the new service is not restarted: it rolls back (§9.2).
8. **Record.** svcd writes the result to `/run/svcd/state` before each
   step and appends one line to its log: service, snapshot A, snapshot B,
   who asked, and the outcome (aborted, swapped, rolled back).

Between `Drain` and `Activate` (steps 5 and 6) neither process writes:
the old one has stopped, the new one hasn't started. That is the only way
two builds of a service share its state, and it is why a standby must not
write.

`swap = "stop-start"` services (prismd) can't run twice: the device or
display is exclusive. Their swap is `Drain`, kill the old job, then steps
2-4 with the name free. There is a gap, and health failure rolls back
instead of aborting. netd's device is exclusive too, but it is swapped
live: the old netd freezes and serializes, and its successor takes the
device, the app exchanges and the state whole ([NETD_LIVE_SWAP.md](NETD_LIVE_SWAP.md)
section 3).

### 7.2 The callers' reconnect contract

Every client of a named service:

- treats `EVENT_PEER_CLOSE` on a service channel as "reconnect", not as
  an error;
- reconnects with `ServiceConnect(name)`, waiting 10 ms, doubling, up to
  1 s, for at most 10 s in all, then reports `Unavailable`;
- re-sends a request that was in flight only if it is idempotent. A
  request that changes state (`passwd`, `adduser`) carries a request id,
  and the service records ids it has applied in its state, so a
  re-sent request is answered, not applied twice;
- sets up again whatever the connection held: subscriptions, a session's
  registration with authd, a Prism client's surfaces.

This goes in ritzlib once, as a `ServiceConn` that wraps the channel, the
reconnect loop and the request ids, so no client writes it twice. It is
part of S3.

## 8. Which services swap cleanly

| Service | Class | What survives | What is lost, and what to do about it |
|---|---|---|---|
| authd | clean, `overlap` | accounts and wrapped keys (on disk); sessions (they hold their own jobs and keys); the `users` job (svcd holds it) | the job-to-account map: persisted in `/run/authd` (decided, S-D9, #6032), checked against INSPECT on `users` at start. Rate-limit counters: persisted beside it, or a swap resets a guesser's delay. Sessions' control channels: reconnect. An unlock typed during the gap waits for the reconnect |
| resolvd | clean, `overlap` | `/etc/resolve.toml`, the lease's servers (re-read) | its cache, which refills |
| netd | clean, live (`svc swap`) | its connections, sockets, caches, lease and app exchanges: the frozen netd serializes them into its successor, which adopts the NIC without a reset ([NETD_LIVE_SWAP.md](NETD_LIVE_SWAP.md) section 3) | a blackout of about 10 ms; a NIC with no resume (e1000e, igb, a steering virtio-net) refuses the swap, and `svc restart` drops state: clients see PEER_CLOSE and reconnect |
| prismd | drops state, `stop-start` | nothing on screen | every surface: Prism clients reconnect and redraw. **Decided: a restarted prismd starts with every session locked** (S-D8, #6031): it can't know which were unlocked, and fail-closed costs a password |
| svcd | clean, by init | its state in `/run/svcd`, and every service (§3.2) | nothing: the new svcd adopts |
| updated | clean, `overlap` | its downloads and progress, in its state dataset | an apply in flight is refused by the old one at `Drain` and retried |
| init, the kernel | reboot | | an unattended reboot with TPM unlock (USERS.md K7) |

## 9. State and rollback

### 9.1 State lives outside the system dataset

An update writes into a **clone** of the system dataset. Anything the
system writes while it runs would fork at the clone: an account added
after the clone is on the old side only, and lost when the new side
becomes the system. So:

**Decided: mutable state lives in per-service state datasets, never in
the system dataset** (S-D3, #6026). `/etc/authd` is a mount of dataset `state/authd`,
under the machine key; likewise `/var/lib/<svc>` for any other service
with state. The system dataset holds what packages put there and nothing
else, and services see it read-only. This amends USERS.md part 2b's
table: "/etc" there means the read-only configuration packages ship, and
`/etc/authd` is a state dataset mounted inside it.

A state format is versioned in the data. A new build reads the old format
and keeps writing it until the update is **confirmed** (§9.3); then it may
upgrade. A rollback before confirmation therefore finds state its old
build reads.

### 9.2 Rollback

A rollback is a swap (§7.1) from B back to A. A is still there: svcd keeps
the previous snapshot of every service until the update is confirmed.

- **Automatic**, during the watch window (§7.1 step 7): svcd rolls back
  without asking, because the update was just approved and has just
  failed.
- **Requested**, after it: `svc rollback <name>`, approved on the trusted
  prompt like an update (§11). A rollback to a snapshot older than the
  one before is a downgrade, and the prompt says so.

Rolling back state is a separate act. svcd snapshots a service's state
dataset before each swap (cheap, G3). Restoring it loses every write made
since, so it is never automatic, and it is its own prompt.

### 9.3 From a live swap to the next boot

The machine boots one system dataset. Live swaps must not leave the next
boot running something else:

1. `updated` clones the current system dataset (snapshot S0) to `S1`,
   writes the package into it, verifies it, seals it and snapshots it.
2. svcd swaps each service the package changed, one at a time, in `after`
   order, each from S1.
3. If every swap passes its watch window, `updated` marks S1 the boot
   dataset. The update is now **confirmed**, and S0 is kept as the
   fallback boot entry (GOLIATH2_PROPOSAL §8.5).
4. If any swap fails, svcd rolls back the ones already swapped to S0, in
   reverse order, and S1 is discarded.
5. A package that changes init or the kernel swaps nothing live: step 3
   marks S1 and the machine reboots into it, unattended with TPM unlock.
   A boot that does not reach `svcd` ready falls back to S0.

So a package is the unit of update: all of its services move, or none.

## 10. Signed packages

A package is an **index** and the files it names:

```toml
name = "authd"
version = "0.4.0"
sequence = 1742           # rises with every release, never reused
replaces = ["/bin/authd", "/bin/session", "/etc/services/authd.toml"]

[[file]]
path = "/bin/authd"
sha256 = "…"
mode = "exec"
```

The index is signed with Ed25519 (`cryptosec`) by a release key. `updated`:

1. checks the release key's chain to the root key (below) and the index's
   signature against that release key **before** it parses the
   index past its header;
2. refuses a `sequence` at or below the installed one, unless a downgrade
   was approved on the prompt (§9.2);
3. writes each file into the clone, hashing as it writes, and refuses the
   package on the first mismatch (the clone is discarded, nothing half
   applied);
4. refuses a path outside `replaces`, a path that leaves the clone, and a
   file in a state dataset.

**Decided: a two-tier key chain from the start** (S-D6, #6029), rather
than a single release key rotated by a package:

- An offline Ed25519 **root** key signs the online **release** keys. A
  package index is signed by a release key and carries that key's
  certificate from the root.
- The root public key ships on the install media and in the system
  dataset at `/etc/keys/root/`. Replacing a release key needs only the
  root, not a package signed by the outgoing key.
- A developer who builds their own packages adds their own public key with
  `sudo`, through the trusted prompt. The prompt says that packages signed
  by that key will be trusted for this machine.
- A revocation list is deferred until the format carries more than one
  key.
- Today a local, insecure development root key exists for reference only:
  nothing is released on it, and a reinstall is acceptable when it
  changes. The signing tooling is `tools/pkgkeys.py`; production custody
  of the root (offline, or a cloud KMS) is #6035.

### The chain's format

Three fixed-layout records, little endian. Each opens with its own magic,
a `u16` version (1), a `u16` flags word and a `u32`, and ends with an
Ed25519 signature over every byte before it, so no signature over one kind
can be replayed as another. Flag bit 0 is **DEV**: an insecure development
key. Any other flag bit, or a nonzero reserved word, is refused.

| Record | Bytes | Layout after the 16-byte head | Signed by |
|---|---|---|---|
| Root record `RZPKROOT` (`/etc/keys/root/`, the media) | 120 | created `u64`, root key [32] | itself |
| Release cert `RZPKRCRT` | 168 | sequence `u64`, not_before `u64`, not_after `u64` (unix seconds), root key [32], release key [32] | the root |
| Signed index `RZPKSIDX` | 184 + n + 64 | the release cert [168], the index [n], where the head's `u32` is n (at most 1 MiB) | the release key |

`updated` checks a signed index in this order and refuses on the first
failure, all before it parses a byte of the index: the envelope's length
is exactly 184 + n + 64; the cert's shape; the cert's root key is a
trusted root record (whose self-signature holds); the root's signature on
the cert; the cert's DEV flag equals its root's; a DEV chain only where
DEV is allowed; `not_before <= now < not_after`; the cert's sequence is at
least the highest the machine has installed; the release key's signature
over the envelope. Ed25519 follows cryptosec's verifier: A and R canonical
and not of small order, s < L.

**Decided with this format** (#6034):

- **Rotation** issues the next release key with sequence + 1. The old cert
  stops working where a newer one has been installed (the sequence
  ratchet), or at its `not_after` everywhere else. That ratchet is the
  only revocation until a list exists.
- **A DEV root issues only DEV certs**, and a production root none. A
  verifier refuses a DEV chain unless told to allow it, so a dev-signed
  package cannot install on a production machine by mistake.
- **Signers are named by URI.** `file:<path>` is a local key file (dev and
  test keys only; the tool's Ed25519 is not constant time). Root custody
  (#6035) adds a scheme, not a format.
- `tools/pkgkeys.py dev-root` writes the local development chain into
  `projects/harland/keys/dev/` (gitignored). No key from it is committed,
  released or shared, and making a new one only means rebuilding and
  reinstalling.

```bash
T=projects/harland/tools/pkgkeys.py
python3 $T dev-root                    # keys/dev: root.key root.pub release.key release.cert
python3 $T sign-index --cert projects/harland/keys/dev/release.cert \
    --signer file:projects/harland/keys/dev/release.key --index authd.toml --out authd.signed
python3 $T verify --allow-dev --root projects/harland/keys/dev/root.pub --signed authd.signed
python3 $T rotate-release --root .../root.pub --root-signer file:.../root.key \
    --from .../release.cert --key new.key --out new.cert
```

A package installs into a clone, so it needs Goliath's snapshots and
clones (G3, #5622). Until G3, S2 can be built and tested against a
directory standing in for the clone; the live swap (S3) waits for G3.

## 11. Who may update

### 11.1 The updater service

`updated` is an ordinary service with a manifest (§4.2). It alone holds
DATASET CLONE and SNAPSHOT on the system dataset (a new capability kind
over Goliath's dataset operations, part of S2) and CONNECT to
`svcd.admin` with the swap right. It can:

- check for, download and verify packages, unattended;
- stage a verified package into a clone (§9.3 step 1).

It applies nothing on its own.

### 11.2 Applying goes through the trusted prompt

**Decided: applying, rolling back, and any update that adds a capability
to a manifest need a user's approval on the trusted prompt** (S-D7,
#6030).
There is no root, so no user is an updater by default:

1. A user runs `sudo update apply`. Through ELEVATION.md's flow, the
   request is the `Service` kind, scope `updated`, EXECUTE.
2. The prompt shows the packages, their versions and signers, and each
   capability a manifest adds ("authd will also hold: CONNECT to net").
3. On approval the grant is seeded into `update`, which connects to
   `updated`. `updated` sees EXECUTE in the attach's grant word (§6.2),
   never in the message.
4. `updated` asks svcd to swap; svcd accepts the request only on a
   connection whose grant word carries the swap right.

Who may ask is ELEVATION.md's policy (the registry's `elevate` field,
D-E8); the prompt asks the user's own login password (D-E12). The same
path serves `svc restart <name>` and `svc rollback <name>`, with the
scope set to that service.

An opt-in policy for unattended security updates that add no capability
was considered and not adopted.

## 12. Threat model

| Threat | Defence | Residual |
|---|---|---|
| A malicious package | Ed25519 over the index, checked first; per-file hashes; writes only into a clone and only to `replaces` paths | A stolen release key, until the root replaces it (no revocation list yet); a stolen root key |
| A downgrade to a build with a known hole | Rising `sequence`; a downgrade needs its own prompt | A user who approves it |
| An update that quietly gains authority | A manifest's added capabilities are shown on the prompt; a never-grantable kind is a parse error | A user who approves without reading |
| A service that takes another's name | SERVE per name, from its manifest; HANDOVER only svcd's | — |
| A service that keeps authority after its job ends | Ending a job frees every process's table in it | Grants it made to other jobs, until cascading revoke (ELEVATION.md P1) |
| A crashed svcd | Services keep running and are adopted; init restarts svcd | A bug in init, which is why init is small |
| A bad build that passes its health check | The watch window rolls back; a package is all or nothing; S0 stays bootable | A bug that shows after 30 s: manual rollback |
| prismd restarted to bypass a lock | A restarted prismd locks every session | — |
| Two builds writing one state | A standby doesn't write; the old one stops at `Drain` | A service that breaks the contract, which its tests must cover |

Out of scope: an attacker with the kernel, init or svcd; physical access.

## 13. Decisions

Each was a needs-decision card under #6009; Aaron has decided all of
them, and the card's `results` record the decision.

| # | Question | Decided | Card |
|---|---|---|---|
| S-D1 | Is init the supervisor? | No: init starts `svcd` and restarts it; services survive svcd and are adopted | #6024 |
| S-D2 | How services find each other | One kernel registry, with a standby and an atomic handover, gated by SERVICE per name | #6025 |
| S-D3 | Where mutable state lives | Per-service state datasets, never the system dataset | #6026 |
| S-D4 | Manifest format | TOML at `/etc/services/<name>.toml`, in the signed package | #6027 |
| S-D5 | netd | Kernel-managed until a device-assign capability exists. **Superseded:** DEVICE with ASSIGN exists; netd runs under svcd (§4.3) | #6028 |
| S-D6 | Signing keys | Two tiers: an offline root key signs online release keys, which sign the index; root public key on the media and in `/etc/keys/root/`; local keys through the prompt; revocation deferred. Tooling #6034, root custody #6035 | #6029 |
| S-D7 | Unattended updates | None by default: apply, rollback and capability growth need the prompt | #6030 |
| S-D8 | A restarted prismd | Starts with every session locked | #6031 |
| S-D9 | authd's job-to-account map | Persisted in `/run/authd`, checked against `users` at start | #6032 |

Recorded without a card, as they follow from the rules above: a swap
overlaps unless the service holds something exclusive; the watch window
is 30 s; the restart budget is five in ten minutes, backing off from
250 ms to 8 s; a package is all or nothing.

## 14. Stages and prerequisites

Prerequisites from other epics:

| Needs | From | For |
|---|---|---|
| Jobs, JOB rights, spawn into a job, job kill | U1 (#5950) | S1 |
| `JobOpen(parent, child)`, to adopt jobs after an svcd restart | U1, added there | S1 |
| Exact-caps spawn, gated spawn | U4 (#5953) | S1 |
| Narrowed NAMESPACE | U5 (#5954) | S1 manifests' `namespace` kind |
| Snapshots and clones | Goliath G3 (#5622) | S2's clone, S3 |
| The trusted prompt and `sudo` | ELEVATION.md (#5896), B1-B5 | S4 |
| Key and signing tooling (root, release, index) | #6034 | S2 |
| Device assign | DEVICE ASSIGN and `DeviceFreeze` (§4.3) | netd under svcd |

The stages:

| Stage | What | Card |
|---|---|---|
| S1 | svcd: manifests, start order, the control channel, health, restart on crash, adoption; init starts and restarts it; resolvd's own loop removed; the kernel service registry (§6) with `ServiceServe` and `ServiceConnect`; resolvd onto it | #6011 |
| S2 | The package index, Ed25519 verification of the root-to-release chain, writing into a clone (a directory until G3), the DATASET capability | #6012 |
| S3 | The swap: standby, `ServiceHandover`, `Activate`/`Drain`, the watch window and rollback; `ServiceConn` in ritzlib; authd's persisted map and request ids. Gate: authd swapped while a session stays logged in, then rolled back | #6013 |
| S4 | `updated`, the `update` CLI, `svcd.admin`, the prompt's package and capability view; boot-dataset confirmation (§9.3) | #6014 |

What runs today (`mode=services`, `tools/test_svcd_boot.sh`): init starts
`svcd` (`harland/svc/src/svcd.ritz`) in a `system` job, seeded with that job,
CHANNEL, NAMESPACE, RESOLVER, DEVICE, QUEUE, VF and SERVICE, and restarts it on the §5.3
backoff and budget. svcd parses each manifest
(`harland/svc/src/svc_manifest.ritz`: the `name`, `exec`, `args`, `restart`,
`serves` and `managed` keys and the `namespace`, `channel`, `resolver`,
`device`, `queue`, `vf`, `job` and `connect` kinds; a `job` cap is the `system` job, narrowed), starts each service with exact
capabilities in a job of its own, each narrowed to the manifest's rights,
and on an exit ends the job and restarts it (`harland/svc/src/svc_restart.ritz`).
Three things differ from the design until their prerequisites land: a seed
carries GRANT, because the kernel copies only a handle that has it; a
`namespace` cap must be `/`, until U5 narrows one; and without `JobOpen`
svcd can't adopt, so init ends `system` when svcd exits and the next svcd
starts every service afresh.

`svc restart <name> [--binary <path>]` (`harland/svc/src/svc.ritz`), like
`svc rehearse`, `svc swap` and `svc handover`, connects to `svcd.admin`
(§6.2), sends the request (`svc_rehearse.ritz`, NETD_LIVE_SWAP.md section 4)
and prints svcd's verdict: `passed`, `failed` or `refused`. `svc handover
<name>` makes a service name's standby its server
(`tools/test_service_names_boot.sh`). A restart ends the service's job
and starts it again at once, outside the crash budget. With `--binary`,
svcd starts the service only if `<path>.sig` is a signed index (§10)
whose chain holds and whose index (`binary_sig.ritz`) names the service
and the binary's SHA-256; it starts its own copy, `/run/svcd/bin/<n>/<name>`,
of the bytes it checked, and keeps starting the service from it after a
crash. `svc swap` checks its binary the same way and starts the same kind
of copy, once that copy's bytes pass the rehearsal gate; a rehearsal runs a
copy of the bytes it is recorded against. Roots are the records in
`/etc/keys/root/` (a DEV chain refused)
and `/etc/keys/dev/`, which only a development image carries and through
which a DEV chain is trusted (`svc_trust.ritz`). `pkgsign --cert C --key K
--service NAME <binary>` writes `<binary>.sig`. The swap right
says who may ask, and the signature what may run; the cert sequence ratchet
waits for S2's installed state.
