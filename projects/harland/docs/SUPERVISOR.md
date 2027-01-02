# The supervisor: services, manifests, live swap and rollback

Harland's system services (authd, netd, resolvd, prismd) should run each
in its own job, holding only what a manifest says, and be replaced with a
new build while the machine runs. Rollback should be the same operation in
reverse, and nobody should need root to start it, because there is no root.

This is the design for stage S0 of the service-update epic (AGAST #6009),
from `USERS.md` part 2b, "Updating services while running". Section 1
records what main does today. Sections 2-12 give the design. Section 13
lists the decisions, each decided on its card. Section 14 maps the work
onto the S1-S4 cards. Sections 15-25 are the orchestration model (milestone
O, #7105): service states, dependencies, start on demand, schedules, logs,
the admin protocol, user services and root-critical ones. Section 26 adds
services made at runtime from a template, and limits on a service's job
(milestone H, #7175, for the room host, `indium/docs/ROOM_HOST.md`). Section 27
is events (#7318): how one service tells others that something happened.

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
| init | the kernel, as pid 1 | POWER, DISPLAY, CHANNEL, NAMESPACE, RESOLVER (all rights), NETWORK, INPUT | the machine powers off |
| netd | the kernel, at the seat handoff after the boot self-tests (`kernel/src/main.ritz`, `net_seat_handoff`) | IRQ, MMIO and the link and address pages, granted by the kernel (`net/ring1.ritz`) | the kernel resets the NIC and answers NoDev to NetAddr; svcd, where it runs, restarts netd (§4.3), and a boot with no svcd has no network until reboot |
| resolvd | svcd, once netd is ready (`indium/services/resolvd.toml`) | NAMESPACE `/` (read), `net` and RESOLVER with GRANT, from its manifest; it becomes the resolver with `ResolverServe` | svcd restarts it (§5.3). A netd that goes does not take it along: it attaches to the next one |
| sshd | svcd, once storage has settled, on a boot with `sshd=on` or after `svc enable sshd` (`indium/services/sshd.toml`) | §4.2's, from its manifest, and the sources of what it gives logins | svcd restarts it, and the next one ends the logins the last left (§3.3) |
| prismd | init (`run_split_session`) | DISPLAY and INPUT by `CapGrant` to its pid, the broker channel's end by packed handle down a stdin pipe | init stops prism-session and falls back to the v1 session; no restart |
| prism-session | init, after a 700 ms window in which prismd must not exit | the broker channel's other end, down its stdin pipe | init stops prismd and falls back to the v1 session |
| prism_session (v1) | init (`run_session`) | DISPLAY and INPUT, seeded at spawn | init stays alive and shows the last frame |
| rzsh | init, in `mode=shell` | the ambient ones | init returns its status, which powers off |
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
- **wifid** does the same with `WifiServe` and `WifiAttach`.
- **netd** is "the registered service" in a kernel slot; tools reach it
  with `NetAttach`, which takes the NETWORK capability (§26.5), and a
  restarted netd takes the same slot.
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
                   ├── job system/authd    ← /etc/services/authd.toml (§3.3)
                   ├── job system/resolvd  ← /etc/services/resolvd.toml
                   ├── job system/prismd   ← /etc/services/prismd.toml
                   ├── job system/updated  ← /etc/services/updated.toml
                   └── job system/netd     ← /etc/services/netd.toml (DEVICE, §4.3)
   users job (created by init; authd holds CREATE on it)
       ├── job users/1  (a session)
       └── job users/2
   services job (created by init; svcd holds CREATE on it)
       └── job services/1  (one account's own services, §22)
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

svcd starts the services, and there is one svcd (§17.4). The mode-specific
programs stay init's: rzsh in `mode=shell`, the test suite, `run=`. In the
Prism modes, init starts svcd and svcd starts prismd and the greeter path;
the v1 fallback stays in init until the split session replaces it.

### 3.2 svcd crashing does not stop services

A job must live until it is killed or its last process exits, not end
when the process holding a handle to it does; U1 has to keep that
property (§14). When svcd
dies, its handles go, the services keep running, and init starts a new
svcd. The new svcd **adopts** them:

1. It lists `system`'s child jobs (JOB INSPECT on `system`), and takes a
   handle to each (a kernel call, `JobOpen(parent, child id)`, needing
   INSPECT and handing back the rights the parent handle has when that
   has CREATE, as svcd's on `system` does; a holder without CREATE, or a
   caller inside a group, gets INSPECT only).
2. It reads its own record of which job runs which service from
   `/run/svcd/state` (memory only, written before each change).
3. A job in the record and alive is adopted; a job not in the record is
   killed; a record whose job is gone is a crash, and restarts that
   service.
4. It reconnects the control channels by asking each service, by name,
   for a new one (§5.1).

authd adopts the sessions under `users` the same way, with one difference
in step 3: **a job not in its record is watched, never killed.** Killing it
would log a user out over an authd bug: a lost or unreadable
`/run/authd`, or a crash between starting a session and saving it.

Logout is the session process's exit, whether or not authd was swapped
since the login, and it ends the session's job so the home key is wiped.
That includes any background process the session left running. The record
names each session's job, its account and its session process's pid
(pids are never reused). An adopted, recorded session is over when a full
read of its job's processes no longer lists that pid, just as one authd
started itself is over when its child exits. authd then ends the job.

At activation, before it serves a request, authd lists every job id in
`/sys/job` and tries `JobOpen(users, id)` on each. JobOpen is the authority
check: it refuses a job that is not a child of `users`, a group and an
ended job. Each job it opens that has no session in its record is
answered for by no one, so `CheckSession` refuses it. Having no pid to go
by, authd ends such a job only once it holds no process, so its home key
is wiped at logout. A job it can't read, or whose process list it can't
read in full, is kept: a doubt kills nothing (`authd/lib/session_host.ritz`,
`session_over`).

**What runs today:** svcd runs authd in `mode=login` and `mode=prism-v2`
(§17.4). Two boots swap it with a session logged
in, have a build that never becomes ready refused, and roll back:
`tools/test_login_boot.sh` (boot 2, on the console: the session's shell runs
on, and its logout under the authd rolled back to wipes the home key) and
indium's `tools/test_prism_boot.sh` (its split and elevate stages, on a
display: the session is locked and unlocked, and its `sudo` answered, by the
authd swapped in). Nothing but authd
creates jobs under `users`, and no other authd is alive at activation (§7.1
step 6), so an empty job there is never one that is about to be spawned
into. That is why an account's services have their jobs under `services`
instead: theirs may well be empty, and ending one wipes the home key held
for it.

authd serves five names (`authd/lib/callers.ritz`): `authd`, for logins
(`login` on the console, the greeter on a display), `authd.seat`, for
the display's seat, prism-session, `authd.account`, for the programs of
a session, `authd.elevate`, for `sudo` in a session on the text console
(§21.4), and `authd.password`, for sshd to give an account only a key opens
its first password (ELEVATION.md §6.1). A client's name decides what it may
ask: a request of another kind is refused, so a login client can't
unlock, end or list a session, and the greeter holds CONNECT on `authd`
alone. A session's program may ask only to change its own account's
personal phrase, with the account's password; authd holds CONNECT on that
name to lend each session a copy. Each reply goes on the connection the request came on, numbered as
its request was, and a client drops a reply whose number is not its
request's: one that came too late is never taken for the next. authd takes
every name before it says it is ready, and a failure to take one fails
the start. When authd goes, prism-session connects to whichever authd
serves `authd.seat` next and says Hello; authd answers with the jobs of the
sessions it runs (`Running`), and the seat ends any session it holds that
the list leaves out. A password authd was checking when it went is lost,
never taken as accepted: the prompt asks again. authd records the seat's pid
with its sessions, so a new authd knows the seat it had before that seat has
connected again. A session prismd refuses to show is ended: the seat asks
authd for that by the session's job (`EndSession`).

### 3.3 The jobs

- **`system`**, under root: owned by init, delegated to svcd. One child job
  per service, named after the service.
- **`users`**, under root: created by init at boot, where people log in, and
  held by init. init lends svcd a copy with CREATE, INSPECT, KILL, GRANT (to
  seed it on) and DERIVE, and lends it again to any svcd it restarts. svcd
  tells by it whether a caller is in a session (§22.2), and narrows authd's
  copy (`logins = true`, §4.1) to CREATE, INSPECT and
  KILL (authd `lib/session_grants.ritz` `USERS_RIGHTS`):
  - CREATE makes each session's job;
  - INSPECT is what JobOpen needs to reopen one after a swap (§3.2);
  - KILL ends a session, because a reopened job carries this handle's
    rights and no more.

  svcd doesn't create `users` itself: a restarted svcd could neither make
  it again nor reopen it without a handle on root, and no service holds
  one. What each exit does:
  - **svcd dies:** svcd closes its narrowed copy once the service holds its
    own (`start_service`), so authd's copy is copied from nothing svcd
    holds. It stays, and every session stays.
  - **authd dies:** the sessions stay, since each holds its own job, and
    the next authd gets a fresh copy from svcd.
  - **init dies:** only that takes `users`, and every session with it.
- **`services`**, under root, where people log in (`mode=login`,
  `mode=prism-v2`): the jobs of accounts' own services (§22.1). init makes one
  for each svcd it starts and ends it with that svcd, which can't adopt what
  the last one ran (§3.2). It lends svcd CREATE, INSPECT and SPAWN on it, to
  make each account's job and start services there, and svcd lends authd the
  same, with DERIVE and GRANT, which has the kernel hold an account's home key
  for its job through `/bin/home_opener` (`SERVICES_JOB_RIGHTS`).
- **`remote`**, under root: the jobs of logins over ssh, one each, made by
  sshd once the user has authenticated. init makes and holds it in every mode
  someone logs in to, whether or not sshd runs yet, also those no authd does.
  It is not `users`, because authd takes up every job there as a session of
  its own. It lends svcd CREATE, INSPECT, KILL and TRACE on it,
  which lends them on to sshd (`REMOTE_RIGHTS`) and itself tells a login's job
  by it (§22.2). TRACE is what marks a
  handle as `remote`'s: sshd has it on each job it makes anyway. A login's job
  ends with its connection, and with it all it left running. If sshd dies its
  logins' jobs stay, with nobody at the other end, and the next sshd ends
  them before it listens.
- **The seat's job**, on a display: prism-session runs in init's own job, and
  authd grants it each session's job there. init lends svcd a copy of that
  job, and svcd lends authd one narrowed to
  `SEAT_JOB_RIGHTS` (authd `lib/session_grants.ritz`). On the console there is no seat and
  no copy, which is how authd knows which of the two it serves.

authd is lent up to three jobs, and which it has depends on the machine, so it
tells them apart by their rights, not their order (`LoginJob.of_rights`), as
svcd and sshd do: TRACE is held on `remote` alone, SPAWN on `services` alone,
INSPECT on `users` but not the seat's.

**When svcd exits.** init keeps svcd running in every mode
(`indium/src/init_svcd.ritz`). When svcd exits, init ends its `system` and
`services` jobs, and every service with them, authd and sshd too, and starts
it again on the §5.3 backoff and budget. The login sessions run on, each in
its job under `users`: the next authd takes them up and wipes their home keys
at logout, as the one before would have (`tools/test_login_boot.sh` boot 2).
Nobody logs in or unlocks in between, and past the budget nobody does until a
reboot. A login over ssh ends with the sshd that held its connection, and a
session that was open has none of its own services until its user logs in
again (§22.2). Adoption (§3.2) will end none of them.

- A service's helpers (a resolvd worker, a future netd TCP worker) are
  spawned into its own job, so a restart takes them with it.

## 4. Capability manifests

### 4.1 The format

**Decided: one TOML file per service at `/etc/services/<name>.toml`, in
the system dataset** (S-D4, #6027). A manifest arrives in the same signed package as
its binary, so a swap changes both together and an attacker who can't
sign can't change either. TOML because the tree already parses it
(`/etc/resolve.toml`, `dns` loader). Section 24 lists the keys the
orchestration model adds.

```toml
name = "authd"
exec = "/bin/authd"
args = []
after = []                   # names that must be ready first (§16)
restart = "always"           # on-failure | always | never
logins = true                # it starts login sessions (below)
control = true               # it answers on the control channel (§5.1)
swap = "overlap"             # live | overlap | stop-start (§8)
health_ms = 5000             # how long it has to become ready
drain_ms = 2000              # how long the old one has to finish (1..600000)
serves = ["authd", "authd.seat", "authd.account"]  # the names it may take (§6)

[[cap]]
kind = "namespace"
path = "/"
rights = ["read", "write", "create", "delete", "list", "execute", "derive"]

[[cap]]
kind = "channel"
rights = ["send", "recv", "derive"]

[[cap]]
kind = "resolver"
rights = ["read", "derive"]

[[cap]]
kind = "net"
rights = ["attach", "derive"]

[[cap]]
kind = "connect"             # a name it may connect to, here to lend it (§6.1)
service = "authd.account"

[[cap]]
kind = "connect"
service = "svcd.admin"
rights = ["sessions", "mint"]
```

This is `projects/indium/services/authd.toml` without its comments, `modes` and
`console`. `derive` on a namespace, a channel, a resolver or `net` lets the
service narrow a copy for what it starts.

A namespace's `path` may be one directory, or one file (§26.2): the service then
has that subtree and nothing beside it. It can list the directories on the way
down, and sees in each only the next one. svcd cuts it from the mount it is in,
so that a session that has the directory keeps it.

A `connect` cap may name rights too: words the service it names defines,
which its server reads in the grant word (§6.2). §21.3 lists
`svcd.admin`'s. svcd's own names can't be in `serves`.

The rules:

- **The list is exact.** svcd spawns the service with the exact-caps flag
  (U4): no ambient CHANNEL, NAMESPACE, RESOLVER or NETWORK. A service that
  needs `/bin`, a resolver or the network says so.
- **Its own binary** is the one capability not listed: svcd spawns from
  the snapshot the service runs from (§7), and that NAMESPACE stays svcd's.
- **A parse error is a refusal to start**, not a guess: an unknown key, an
  unknown `kind`, a right the kind doesn't have, a path that isn't
  absolute or contains `..`, or a never-grantable kind. Never grantable,
  in any manifest: SPAWN on `system` or root, BLOCK, IRQ, MMIO, SHM and
  POWER. These are the kernel's or svcd's own.
- **`logins = true`** is for a service that starts login sessions. It is
  seeded the source of every account grant (POWER, CLOCK, HYPERVISOR and
  INSPECT on netd) and the right its sessions ask for their users' own
  services with; authd the session devices, `users`, `services` and the seat's
  job too, and sshd `remote` (§3.3). It gives each session what its account's
  bundle says
  ([`USERS.md`](USERS.md), "What an account's sessions may do"). Only the
  services svcd names in its own code may set it, authd and sshd: a
  manifest of any other name that sets it is refused, whether svcd loads
  it or a swap or an installed package brings it, so no package can ask
  for what a login hands out. Only an svcd that holds the sources can
  start such a service; any other refuses the start.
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
| authd | NAMESPACE `/` (read, write, create, delete, list, execute, derive); CHANNEL (send, recv, derive); RESOLVER (read, derive); `net` (attach, derive); `logins = true`; serves `authd` (logins), `authd.seat` (the display's seat, §3.2), `authd.password` (sshd's, ELEVATION.md §6.1), `authd.account` (a session's programs) and `authd.elevate` (its console sessions' `sudo`, §21.4), and connects to the last two to lend them to sessions; connects to `svcd.admin` (`sessions`, `mint`, §21.4) | `modes = ["login", "prism"]`, `console = true`. It starts once storage has settled (§23.2), as the accounts are on the pool. It narrows the whole tree into each session's view, so it holds the whole tree. The only process that can make a session under `users`; `/var/lib/authd` is a state dataset (§9.1) |
| netd | DEVICE ASSIGN on the NIC, which gives it the IRQ, MMIO, DMA window and link page (§4.3) | `health_ms = 10000`: it is ready once it drives the NIC, which the kernel's netd may have to give up first. `NetAttach` reaches it, which takes the `net` capability (§26.5), not a name: the name `net` is still to come (§18.1) |
| resolvd | NAMESPACE `/` (read), for `/etc/resolve.toml` and the hosts file it names; `net`; RESOLVER (`serve`); serves `resolver` | `after = ["netd"]`, `health_ms = 5000`. Ready once it holds its name, netd or not: a machine with no NIC still has its hosts file |
| wifid | WIFI (read, write, assign); `net` | `after = ["netd"]`; it holds no device, no filesystem and no channel, and stops where the NIC has no radio (`WIFI.md`) |
| prismd | DISPLAY (write); INPUT (read); serves `prismd` and `prismd.broker` | `swap = "stop-start"`: DISPLAY and INPUT can't be held twice |
| updated | NAMESPACE `/` (read, write, create, delete, list); DATASET (write, boot): it stages a clone of the system and confirms it; connects to `svcd.admin` (`swap`, `view`) and `updated.fetch`; serves `updated`, `updated.approve` and `updated.check` | §11. `start = "demand"`: the first request starts it, and it then stays. It has no `idle_ms`, as it answers nothing while an install runs |
| updatefetch | NAMESPACE `/var/lib/updated/cache` (read, write, create, delete, list), and `/etc/ssl` and its two overrides (read); RESOLVER (read); `net`; serves `updated.fetch` | §11.4. `start = "demand"` |
| update-check | NAMESPACE `/etc/packages` (read); connects to `updated.check` | a one-shot: a minute after the boot and every six hours (§19.2) |
| sshd | NAMESPACE `/` (read, write, create, delete, list, execute, derive); RESOLVER (read, derive); `net` (attach, derive); CHANNEL (send, recv); connects to `svcd.admin` (`mint`, `sessions`, §21.4), `authd.password` (ELEVATION.md §6.1) and `prism.a11y`; `logins = true` | `after = ["netd"]`, `enabled = false`: the boot word `sshd=on` enables it for one boot, `svc enable sshd` for every one (§17.4). `console = true`, for the host key it prints. It starts once storage has settled (§23.2), as its host key and the accounts are on the pool. It narrows (`derive`) a login's view from its namespace and starts the user's shell in a job of the login's own under `remote` (§3.3), with what the login's account is granted (`logins`: a source of each grant an account's bundle may name, a seed each; one for `remote`; one for the `user` right each login is given, §21.4). Of the names it connects to it passes on `prism.a11y` alone, to each session: which names a session gets is svcd's own list, never the manifest's, and `svcd.admin` and `authd.password` stay sshd's. prismd serves `prism.a11y` only on a developer's boot with `a11y=on` (prism ARCHITECTURE_V2.md, "Accessibility") |
| svcd | started by init, not from a manifest | holds the union of what manifests may grant; reads `/etc/services`, or the directory its command line names, and starts the services of the boot mode `--mode` names (§17.3) |

The manifests of authd, netd, resolvd, wifid, updated, updatefetch, update-check and sshd are
`projects/indium/services/`. They are the image's `/etc/services`, which svcd
runs beside every mode people work in.

The `sysfs` kind is not built, so `/sys/net` and `/sys/net/dns` are registered
without a capability. It replaces ambient `sysfs_register`: a service may
register only the prefixes its manifest lists (`kind = "sysfs"`,
`prefix = "/sys/net/dns"`).

### 4.3 Capabilities only the kernel can grant

Device capabilities (IRQ, MMIO, BLOCK, a DMA window) are the kernel's to
give: no manifest grants one. What a manifest can grant is the device as
a whole: **a DEVICE capability with an ASSIGN right** (S-D5, superseded).
init holds it (the tenth capability of its bootstrap table), on every
device, and seeds it into svcd, which seeds it, narrowed to ASSIGN and to
the devices named, into the service whose manifest lists `kind = "device"`,
`rights = ["assign"]`:

| Key | Values | Default | The capability covers |
|---|---|---|---|
| `class` | `"net"`, `"block"` | `"net"` | every device of the class |
| `address` | a PCI address, `"00:09.0"` or `"0000:00:09.0"` | none | that one device; not with `class` |

That service calls `DeviceAssign` (ritzlib.driver `device_assign`) with the
class or address it wants before it maps anything, and the kernel gives it
the device's IRQ, its MMIO windows and a boot page that describes them; a
NIC's owner also gets the link page and address page the kernel gave the
netd it spawned. A device outside the capability is `Perm`. A disk can be
had only when the boot line's `service-disk=` leaves it
([STORAGE_SERVICE.md](STORAGE_SERVICE.md) section 9.1). The
kernel keeps its safety checks; only the choice of process moved:

- **A new owner.** A live owner is told to exit (`DeviceAssign` answers
  `Again` until it has), and the device goes over only if every quiesce
  confirmed its reset and quarantined no DMA. The new owner's bring-up
  resets it.
- **A frozen owner.** An owner that called `DeviceFreeze` hands the device
  over whole: its DMA runs are mapped in the caller at the same addresses,
  the domain and IOVAs untouched, and the device is not reset
  ([NETD_LIVE_SWAP.md](NETD_LIVE_SWAP.md) section 3). The old owner's
  mappings of its registers go. If any run can't move,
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
processes and checks its RX ring indices survive;
`tools/test_blk_assign_boot.sh` does the same with a disk, and kills an
owner in the middle of its reads.

## 5. Start, health and restart

### 5.1 The control channel

svcd and each service share one channel. The messages:

| From | Message | Meaning |
|---|---|---|
| service | `Ready` | started, and holding its names (as standby during a swap) |
| svcd | `Ping(n)` / service `Pong(n, clients)` | alive and its loop turning, with the most clients at once since its last `Pong` (§18.4) |
| svcd | `Activate` | the name is yours: you may write state now |
| svcd | `Drain` | stop taking new work, finish what is in flight, then `Drained` |
| service | `Drained` | nothing in flight, nothing more will be written; kill me |

A service that serves a name says `Ready` after `ServiceServe` succeeds;
one that serves none says it when its loop starts.

The channel is the control page (`ritzlib.svc_control`, `control = true`),
which carries a live swap's `Freeze`, `Adopt` and `Thaw` too. `Ready` is the
page's `ready` word, which the service sets once and posts DATA after; a
swap's successor, which maps nothing before it holds the device, says it
with a bare DATA instead, and svcd counts it ready once it has adopted.
`Ping`, `Activate` and `Drain` are three more ops on it; the answer to `Ping`
is `Pong`, and to `Drain`, `Drained`. The page holds one request at a time,
so svcd sends no `Ping` while another op is unanswered, asks no op over an
unanswered `Ping` (the service may be reading it; svcd waits for its answer
within the op's own limit), and an answer to a later op counts as the Pong.
A refused `Ping` is no Pong: a frozen netd refuses it `WrongState`, and
serves nothing. Every service is pinged on one beat, each whole second of
svcd's clock, so svcd wakes once a second however many there are; a `Ping`
is never more than a second after the last. svcd collects exits only when
its wait says a child may have exited (`Arrivals.exits`), so a service with
no control page costs a resting svcd nothing. A service without a control
page is not pinged or drained; §15.3 says when it is ready. A service answers through
`Supervised` (`say_ready`, then `answer(clients)` each turn of its loop);
netd, authd and resolvd do. Built (O3): `Ready`, `Ping` and `health_ms`
(`svc/src/svc_health.ritz`). Built (S3): `Activate` and `Drain`, for
`swap = "overlap"`. Such a service serves the page with
`Supervised.serve(clients)`, which answers a Ping and hands back an
`Activate` or `Drain` until the service has carried it out and called
`obey`. A standby is started with `--standby` (`standing_by`). netd, swapped
live, refuses both `UnknownOp`. Built (O2): a stop's and a restart's `Drain`;
a service that refuses it is ended at once.

### 5.2 Start-up

svcd reads every manifest and starts the boot set (§17), each service once
its dependencies are settled (§16). A cycle or a missing name is reported and
those services are not started; the others are. A service not `Ready` within
`health_ms` is killed and counts as a crash.

### 5.3 Restart on crash

A crash is: the job's first process exits non-zero or faults; three
`Ping`s in a row unanswered or refused (each after 1 s); or `Ready` not sent within
`health_ms`. On a crash svcd:

1. kills the whole job, so no helper outlives it;
2. waits a backoff: 250 ms, doubling, at most 8 s;
3. starts a fresh job from the same manifest and snapshot.

The budget is five restarts in ten minutes. Past it the service is
`failed`: its name stays unregistered, so clients get `NoDev` instead of
hanging; svcd logs it and leaves it until `svc start` or `svc restart
<name>`, or a reboot. (A root-critical service is never given up on, §23.1.)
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
| `ServiceConnect(name, patience)` | SERVICE for `name` with CONNECT | a channel to the active server, waiting for it while the name is held (§18.1), with the grant word of the caller's capability stamped on the attach, as `ResolverAttach` does |
| `ServiceNarrow(any, name, rights, grant)` | SERVICE for any name with DERIVE | a capability for `name` alone, with `rights` at most the caller's and that grant word |

A server's exit frees its name. A standby takes over only by a handover,
never by itself: whoever holds HANDOVER decides.

SERVE comes from the manifest's `serves`, CONNECT from `kind = "connect"`,
and HANDOVER only svcd holds: init starts with SERVICE for any name and
seeds svcd alone with it, and svcd narrows one capability a name into each
service. A process can't serve a name it wasn't given. A service with
`logins = true` may narrow its CONNECT for each session it starts, and the
session's programs inherit the copy; any other service's CONNECT reaches
only what it seeds.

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
`svcd.admin` the swap right, and `updated` the apply right (§11).

svcd serves `svcd.admin`; a svcd given another directory serves
`svcd.admin<dir>`, which a test may start beside the system's. `svc` connects, sends one
request and gets one verdict (`harland/svc_abi/src/svc_admin.ritz`). svcd
refuses a client whose grant word has no right at all before it reads what
the client sent, and one without its request's right (§21.2) once it has. A
right reaches:

- a service whose manifest says `kind = "connect"`,
  `service = "svcd.admin"` and names it in `rights` (§21.3);
- the console session of a machine without accounts, which init seeds with
  §21.4's. A session authd makes has none.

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
5. **Hand over.** svcd calls `ServiceHandover` for each name B serves.
   From then on, new connections reach B: a client gets its channel at
   once, and its first request waits on B's inbox until B is activated in
   step 6. If the first name won't move, nothing has moved: svcd
   **aborts** as in step 4. If a later one won't, svcd ends B and starts
   the service afresh from A.
6. **Drain, end the old job, activate.** svcd sends the old process
   `Drain`. It finishes in-flight requests, stops writing, and answers
   `Drained`. svcd waits at most `drain_ms` for that, then ends the old
   job, drained or not, and waits for its last process to exit. Its
   clients' channels get `EVENT_PEER_CLOSE` and they reconnect (§7.2).
   Only then does svcd send B `Activate`. If B does not answer `Activate`
   within 5 s, svcd ends B and starts the service afresh from A. If the old
   job won't end, B is never activated: svcd ends B and tries the old
   job's end once more. When that fails too the service goes to `failed`
   (`unended`), logged, with svcd still holding the old job (§15.1): a
   fresh A beside the old one would be two writers.
   Clients see B's end as `EVENT_PEER_CLOSE`, and with nothing serving
   the name their reconnect reports `Unavailable` after 10 s (§7.2).
7. **Watch.** For 30 s after B's `Activate`, a crash or a missed `Ping` of
   the new service is not restarted: it rolls back (§9.2). The window
   starts at the `Activate`, not the handover, so the drain takes none of
   it.
8. **Record.** svcd writes the result to `/run/svcd/state` before each
   step and appends one line to its log: service, snapshot A, snapshot B,
   who asked, and the outcome (aborted, swapped, rolled back, or failed when
   neither build is left running).

From `Drained` until `Activate` (step 6) neither process writes: the old
one has stopped and is then ended, and B, which has had the names since
step 5, waits on standby. svcd enforces this rather than trusting the
old process to drain, because B is activated only after the old job's end
has returned. Before the handover only the old one writes, because a
standby must not. That is the only way two builds of a service share
their state, and it is what lets a service like authd treat its state as
having a single writer.

A client that connects in between is connected at once and gets no error:
its first request waits on B for `drain_ms`, the old job's end and up to
the 5 s `Activate` limit. §7.2's 10 s bounds the reconnect, not that wait,
and `ServiceConn` puts no deadline on a reply. An `overlap` manifest's
`drain_ms` is at most 5000, so the drain and the `Activate` limit together
take the 10 s; the old job's end, a kill of a process that has stopped
writing, comes on top. A client that sets a reply deadline of its own
allows for it.

Built (S3, `harland/svc/src/svcd.ritz`, `svc_swap.ritz`): `svc swap <name>
--binary <path> [--manifest <path>]` swaps by the manifest's `swap` key.
`live` (the default) is netd's Freeze and Adopt. `overlap` (which needs
`control = true`) runs steps 2-7. `stop-start` restarts with the new build.
The new build is a signed binary copy (§14) rather than a snapshot, until
G3. Its manifest is the path given, or the current one, and it must name
the same service. Any capability or name it adds over the current one is
refused, until the trusted prompt can approve it (§11.2). The record is the
log line `[svcd] swap of S from A to B, asked by pid P: OUTCOME`, where a
rollback in the watch window is "asked by its watch window".
`/run/svcd/state` is not written yet: it waits for adoption (§3.2).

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
| authd | clean, `overlap` | accounts and wrapped keys (on disk); sessions (they hold their own jobs and keys); the `users` job (init holds it) | the job-to-account map: persisted in `/run/authd` (decided, S-D9, #6032), checked against INSPECT on `users` at start. Rate-limit counters: persisted beside it, or a swap resets a guesser's delay. Sessions' control channels: reconnect. An unlock typed during the gap waits for the reconnect |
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
the system dataset** (S-D3, #6026). `/var/lib/authd` is a mount of dataset
`state/authd`, under the machine key; likewise `/var/lib/<svc>` for any
other service with state. The system dataset holds what packages put there and nothing
else, and services see it read-only. This amends USERS.md part 2b's
table: "/etc" there means the read-only configuration packages ship, which
`/var/etc` and `/run/etc` override (PERSISTENT_TREE.md §9).

A state format is versioned in the data. A new build reads the old format
and keeps writing it until the update is **confirmed** (§9.3); then it may
upgrade. A rollback before confirmation therefore finds state its old
build reads.

### 9.2 Rollback

A rollback is a swap (§7.1) from B back to A. A is still there: svcd keeps
the previous snapshot of every service until the update is confirmed.
Built (S3): svcd keeps each service's previous build, binary and manifest,
until the next swap replaces it. `svc rollback <name>` swaps back to it, by
the same `swap` mode, with the swap right and no prompt yet. During the
watch window a crash is not restarted: svcd starts the previous build
instead.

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
   dataset, and `/bin` and the other system directories are S1's for every
   program started from then on. The update is now **confirmed**, and S0 is
   kept as the fallback boot entry (GOLIATH2_PROPOSAL §8.5).
4. If any swap fails, svcd rolls back the ones already swapped to S0, in
   reverse order, and S1 is discarded.
5. A package that changes init or the kernel swaps nothing live: step 3
   marks S1 and the machine reboots into it. A pool opened by TPM asks for
   its passphrase once, since the boot has changed (FULL_DISK_ENCRYPTION.md,
   "Unlock by TPM").
   A boot that does not reach `svcd` ready falls back to S0.

All of it is built for services: `updated` runs these steps
(`harland/svc/src/update_apply.ritz`). It swaps each service in turn, then sees
them all through their watch windows. Steps 3 and 5 are built ([ROOT_POOL.md](ROOT_POOL.md) section 3): the
DATASET capability stages, confirms, rolls back and discards a clone of the
system's dataset, and a confirmed one is on trial for one boot. "`svcd`
ready" is every service svcd starts up at once for three seconds, or ended
and to stay so (`harland/svc/src/svc_ready.ritz`); a service that keeps
failing, or whose crash budget is spent, makes the next boot fall back. A
manifest svcd refuses is no service and does not count, and nor does a service of
`svc install` that svcd will not start, because its key is no longer trusted for
one: it is not in the dataset on trial.

So a package is the unit of update: all of its services move, or none. Some
services are not swapped and start from their new build with the next boot.
Until then svcd starts them, after a crash too, from the system the machine
booted (`/booted`, [ROOT_POOL.md](ROOT_POOL.md) section 3, "The live switch"),
though `/bin` is S1's from step 3 on:

- one whose new manifest grants it more than it holds, as svcd swaps no running
  service to that
- one that is new, or not up
- one whose program and manifest come in two packages, as a swap takes one
- one whose manifest `/run/etc` or `/var/etc` replaces, as the swap would run it
  under the package's
- a root-critical one (§23.1), which svcd swaps only to a rehearsed build and
  never rolls back on request
- `updated` itself

`updated` notes each service's program in `/run/updated/swaps` before it asks for
the swap. If it ends during an install, the next `updated` puts those services
back and discards the clone (`harland/svc/src/update_swap.ritz`).

## 10. Signed packages

A package is an **index** and the files it names:

```toml
name = "authd"
version = "0.4.0"
sequence = 1742           # rises with every release, never reused
replaces = ["/bin/authd", "/etc/services/authd.toml"]

[[file]]
path = "/bin/authd"
sha256 = "…"              # 64 lowercase hex digits
mode = "exec"             # 0755; "data" is 0644

[[file]]
path = "/etc/services/authd.toml"
sha256 = "…"
mode = "data"
```

It travels as one `.rzpkg` archive
([`PACKAGES.md`](../../indium/docs/PACKAGES.md) section 2.1). Unpacked, it is
a directory: the signed index at `index.signed`, and each file under `files/`
at its path in the system (`files/bin/authd`).

`replaces` and the files name the same paths: a file it leaves out and a
path with no file are both refused, so an install never removes a file; an
uninstall does, and puts back the image's own that the package replaced
([`PACKAGES.md`](../../indium/docs/PACKAGES.md) section 5.4). A
path is absolute and plain, and under `/bin`, `/lib`, `/share`, `/src`,
`/test` or `/etc`, the directories the system dataset serves. Two places
under them are no package's to write: `/etc/keys`, or a stolen release key
could install a root of its own and outlive its replacement, and
`/etc/packages`, the installed record.

The index is signed with Ed25519 (`cryptosec`) by a release key. `updated`:

1. checks the release key's chain to the root key (below) and the index's
   signature against that release key **before** it parses the
   index past its header;
2. refuses a path outside `replaces`, a path that leaves the clone, and a
   file in a state dataset;
3. refuses a `sequence` at or below the installed one, unless a downgrade
   was approved on the prompt (§9.2), and a file that is not the package's
   to replace (below); the installed release itself, every file still as
   signed, is not refused but changes nothing;
4. clones the system, moves each file of the image's that the package
   replaces to `/replaced` in the clone, writes each file into the clone once
   its hash holds, and refuses the package on the first mismatch (the clone
   is discarded, nothing half applied);
5. writes the new installed record into the clone.

One install takes one or more packages into one clone. Each is checked
against the record as the ones before it leave it, a package may be there
once, and a failure of any discards the clone. When none changes anything,
nothing is staged.

**The installed record** is `/etc/packages/installed.toml`: each package's
name, version, sequence, files, which of those replaced a file of the image's,
and the root key it was installed under, and for each root key the highest
cert sequence a package was installed under. The package's root key says who
signed it: a release is installed already only when that is the same too, and
an update from a channel leaves another signer's package alone
([`PACKAGES.md`](../../indium/docs/PACKAGES.md) section 5.2, "Held"). It is in
the system dataset, so it is always the record of what that dataset holds, and
a rollback takes it back with the files. A record that can't be read refuses
every package.

**Whose file it is.** Sequences only order the releases of one package, so an
old, genuinely signed package of another name could put back a file with a
known hole. Therefore:

- A file belongs to the first package that installed it, for good, a release
  that stops listing it included. No other package may install it, and
  approving a downgrade does not change that. There is no way to move a file
  between packages yet; one that is added must carry its own approval.
- A file that is there and in no package's record, as everything the image
  put there is, has an unknown age. Replacing it needs the same approval as
  a downgrade; from then on it is the package's, until the uninstall puts
  back the one that was there.

The image ships no record today, so the first update of each program it
ships needs that approval. An image that records its own packages, with their
sequences and files, removes the question (S4).

**What is built** (S2, `harland/svc/src`): the index (`pkg_index.ritz`), the
record (`pkg_installed.ritz`), the install (`pkg_install.ritz`), the unpacking
of `.rzpkg` archives and their install (`pkg_archive.ritz`, `pkg_update.ritz`),
and the running system's side of it (`harland_system.ritz`), which stages the
clone with `ritzlib.dataset`. The clone is left staged: confirming it is the
caller's. Its host tests run the kernel's own dataset code on a RAM disk.
`updated` calls it (§11).

An install starts from the running system. One staged after another was
confirmed and before the reboot into it would leave that one out, so
`updated` refuses a second until then. It keeps that in `/run/updated/settled`,
which its own restart does not lose and a reboot does.

**Decided: a two-tier key chain from the start** (S-D6, #6029), rather
than a single release key rotated by a package:

- An Ed25519 **root** key, kept in AWS KMS, signs the **release** keys and
  nothing else. A package index is signed by a release key and carries that key's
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
  changes. The signing tooling is `tools/pkgkeys.py`.
- **The production root is a key in AWS KMS** (#7652), and so is the
  repository root, which certifies only the `main` channel's key (#7649,
  PACKAGES.md section 3.1). Each is made there and its private half never
  leaves, so it is never a file. It signs only root records and release
  certs, about 100 bytes each; the release keys sign
  package indexes and `SHA256SUMS` locally, which may be larger than the
  4,096 bytes KMS signs.

### The chain's format

Four fixed-layout records, little endian. Each opens with its own magic,
a `u16` version (1), a `u16` flags word and a `u32`, and ends with an
Ed25519 signature over every byte before it, so no signature over one kind
can be replayed as another. Flag bit 0 is **DEV**: an insecure development
key. Any other flag bit, or a nonzero reserved word, is refused.

| Record | Bytes | Layout after the 16-byte head | Signed by |
|---|---|---|---|
| Root record `RZPKROOT` (`/etc/keys/root/`, the media) | 120 | created `u64`, root key [32] | itself |
| Release cert `RZPKRCRT` | 168 | sequence `u64`, not_before `u64`, not_after `u64` (unix seconds), root key [32], release key [32] | the root |
| Signed index `RZPKSIDX` | 184 + n + 64 | the release cert [168], the index [n], where the head's `u32` is n (at most 1 MiB) | the release key |
| Signed repository index `RZPKREPO` ([`PACKAGES.md`](../../indium/docs/PACKAGES.md) 4.2) | 184 + n + 64 | the same, around a repository index | the release key |

`updated` checks a signed index in this order and refuses on the first
failure, all before it parses a byte of the index: the envelope's length
is exactly 184 + n + 64; the cert's shape; the cert's root key is a
trusted root record (whose self-signature holds); the root's signature on
the cert; the cert's DEV flag equals its root's; a DEV chain only where
DEV is allowed; `not_before <= now < not_after`; the release key's signature
over the envelope; the cert's sequence is at least the highest installed
under the same root key. Ed25519 follows cryptosec's verifier: A and R
canonical and not of small order, s < L.

**Decided with this format** (#6034):

- **Rotation** issues the next release key with sequence + 1. The old cert
  stops working where a newer one has been installed (the sequence
  ratchet), or at its `not_after` everywhere else. That ratchet is the
  only revocation until a list exists.
- **A DEV root issues only DEV certs**, and a production root none. A
  verifier refuses a DEV chain unless told to allow it, so a dev-signed
  package cannot install on a production machine by mistake.
- **Signers are named by URI.** `file:<path>` is a local key file, for dev
  keys and release keys (the tool's Ed25519 is not constant time: use it
  where nobody else can time it). `kms:<key ARN>` is an Ed25519 key in AWS
  KMS (key spec `ECC_NIST_EDWARDS25519`), reached with the `aws` CLI and its
  own login. An alias is refused, since it can be pointed at another key.
  The scheme changes where a signature comes from, not the format.
- **Every signature is checked before it is written**, whichever signer made
  it. A KMS answer for another key, a public key that is not Ed25519 or a
  signature that doesn't verify writes nothing.
- **A release key can be certified from its public half.** `gen-key` makes
  the key where it will sign and prints the public key; `issue-release` and
  `rotate-release` take that as `--public-key` in place of `--key`, and
  write no key file.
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

The production root, with the normal `aws` login; the repository root is
made the same way from its own key. The record is made once;
`root.pub` is public and is what ships:

```bash
ROOT=kms:arn:aws:kms:us-west-2:<account>:key/<key id>
python3 $T gen-root --signer "$ROOT" --out root.pub
python3 $T show root.pub               # "production", and the key's fingerprint
```

Issuing under the production root is RELEASE.md step 5 (a release's one-off
key), and under the repository root PACKAGES.md section 3.1 (the `main`
channel's 30-day key). The ratchet is per root, so each has its own sequence:
`--from` is always the newest cert issued under the same root.

A package installs into a clone, by Goliath's snapshots and clones
(G3, #5622).

## 11. Who may update

### 11.1 The updater service

`updated` is an ordinary service with a manifest (§4.2). It alone holds
DATASET CLONE and SNAPSHOT on the system dataset (a new capability kind
over Goliath's dataset operations, part of S2) and CONNECT to
`svcd.admin` with the swap and view rights. It can:

- check for, download and verify packages, unattended;
- stage a verified package into a clone (§9.3 step 1).

It applies nothing on its own.

**Built** (S4): `updated` and its client `update` (`harland/svc/src/updated.ritz`,
`update.ritz`; the messages are `update_ask.ritz`'s). It installs `.rzpkg` files
the user names, uninstalls a package by name, rolls the system back, and trusts
or stops trusting a developer's root (`local_root.ritz`;
[PACKAGES.md](../../indium/docs/PACKAGES.md) section 3.2). It checks the channel of
the package repository this machine follows, downloads from it what a request
names, and can be had to follow another (PACKAGES.md section 4.3): the rules are
`update_channel.ritz` and `repo_state.ritz`, the downloads §11.4's. The check is a
one-shot with a timer, `update-check`, that connects to `updated.check`; whoever
may do that can have the index fetched and nothing more.

### 11.2 Applying goes through the trusted prompt

**Decided: applying, rolling back, and any update that adds a capability
to a manifest need a user's approval on the trusted prompt** (S-D7,
#6030).
There is no root, so no user is an updater by default:

1. A user runs `sudo --service updated -- update install netd.rzpkg`, or
   `update rollback`. Through ELEVATION.md's flow, the request is the
   `Service` kind, scope `updated`, EXECUTE, with the one line `update` will
   ask, its paths made absolute.
2. prism-session, before it prompts, sends that line to `updated` on
   `updated.approve`, a name only it can reach. `updated` checks each package's
   signature and answers with the facts for the prompt: the packages, their
   releases and signers ("Indium release", "main channel", "development key",
   or "local key" and the start of its root's fingerprint), whether older
   software would return, each capability
   a manifest adds ("authd will also hold: connecting to net"), and by path
   every file with no record that is replaced and every other file changed
   under `/etc`, such as a login key or the app registry. The manifests
   compared are those in `/etc/services`. `updated` remembers the
   SHA-256 of each signed index. A request names at most six packages. When a path holds no
   package, the answer is the same whether a file is there or not: `updated`
   reads files the asker may not. A request it can't do is refused here, with
   its reason, and nobody is prompted (a rollback with no earlier system is
   found out only after the prompt). A request whose facts do not fit the
   prompt is refused too; none is cut.
3. On approval prism-session tells `updated` so on that same channel, and then
   grants `sudo` CONNECT on `updated` with the apply right in the grant word
   (§6.2), which `sudo` seeds into `update`.
4. `update` sends its line. `updated` does it only if the connection's grant
   word carries the apply right and that very line is approved, and only with
   the packages whose index it described. An approval is good for one request,
   and ends when the grant does.
5. `updated` asks svcd to swap; svcd accepts the request only on a
   connection whose grant word carries the swap right. It names the unpacked
   package and its index's SHA-256, and svcd checks the signature and the
   files' hashes again before it runs its own copy (`svc_packaged.ritz`). A
   one-shot (§19) is not swapped: its new build is the next boot's.

Who may ask is ELEVATION.md's policy (the registry's `elevate` field,
D-E8); the prompt asks the user's own login password (D-E12). The same
path serves `svc restart <name>` and `svc rollback <name>`, with the
scope set to that service.

An opt-in policy for unattended security updates that add no capability
was considered and not adopted.

### 11.4 The fetcher

`updated` can write the next system, so it must not be what reads the network.
`updatefetch` (`harland/updatefetch`) is: it serves `updated.fetch`, one client
at a time, and its manifest gives it the download directory, the trusted
certificates and the resolver. It starts on demand.

The messages are `svc_abi/src/update_fetch.ritz`'s. `updated` sends the URL, the
most bytes to take and the name to keep them under, one plain word. The
fetcher answers that the file is there, or with one line saying why not, and
closes. It refuses a URL that is not HTTPS, any redirect, and a
body past the limit; it ends a download that takes over a minute and a second
for each 32 KiB, and one whose client has left.

Nothing it says or writes is believed. `updated` opens the file through no link,
and uses it only once its signature (an index) or its SHA-256 (a package) holds.
Its line of text is shown as plain text, cut to 300 bytes. What it is owed is a
limit of its own: `updated` gives it up a minute after the fetcher should have.

While it waits, `updated` tells prism-session every two seconds that it is at it
(`MSG_WORKING`), and stops the download when the one who asked has gone.

`fetch_confined_check`, which test_prism_boot.sh's `channel` stage starts with
the shipped manifest's capabilities, tries to write, read and connect to what it
should not reach.

## 12. Threat model

| Threat | Defence | Residual |
|---|---|---|
| A malicious package | Ed25519 over the index, checked first; per-file hashes; writes only into a clone and only to `replaces` paths | A stolen release key, until the root replaces it (no revocation list yet); a stolen root key |
| A server that takes over the fetcher | It holds one directory, the certificates and the resolver (§11.4); what it leaves there is checked by hash or signature | It can use the network, and say a download failed |
| A downgrade to a build with a known hole | Rising `sequence`; a file only its own package replaces (§10); a downgrade, or replacing a file with no record, needs its own prompt | A user who approves it |
| An update that quietly gains authority | A manifest's added capabilities are shown on the prompt; a never-grantable kind is a parse error | A user who approves without reading |
| A service that takes another's name | SERVE per name, from its manifest; HANDOVER only svcd's | — |
| A service that keeps authority after its job ends | Ending a job frees every process's table in it | Grants it made to other jobs, until cascading revoke (ELEVATION.md P1) |
| A crashed svcd | Services keep running and are adopted; init restarts svcd | A bug in init, which is why init is small |
| A bad build that passes its health check | The watch window rolls back; a package is all or nothing; S0 stays bootable | A bug that shows after 30 s: manual rollback |
| prismd restarted to bypass a lock | A restarted prismd locks every session | — |
| Two builds writing one state | A standby doesn't write; the old one stops at `Drain` | A service that breaks the contract, which its tests must cover |
| A user service that asks for more than its user holds | Checked against the account at `enable` and every start (§22.3) | A bug in that check: svcd holds the whole tree |
| A user's manifest or binary that links outside the home | svcd opens both through `ritzlib.confined` and starts its own copy (§22.3) | — |
| One user acting on another's services | The account comes from the sender's job, never from the request (§22.2) | A wrong announcement by authd or sshd, which hold `sessions` |
| A connect flood that starts services | CONNECT is checked before anything starts; the crash budget; one start per hold (§18) | A client with CONNECT can keep an on-demand service running |
| A service that floods its log | Bounds in RAM and on disk; lost lines are counted (§20) | — |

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
| S-D6 | Signing keys | Two tiers: a root key in AWS KMS signs release keys, which sign the index; root public key on the media and in `/etc/keys/root/`; local keys through the prompt; revocation deferred. Tooling #6034, root custody #7652 | #6029 |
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
| `JobOpen(parent, child)`, to adopt jobs after an svcd restart | built (`Job.open_child`; tier1 `job_test` steps 31-37) | S1, and authd's successor in S3 |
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
| S2 | The package index, Ed25519 verification of the root-to-release chain, writing into a clone, the DATASET capability | #6012 |
| S3 | The swap: standby, `ServiceHandover`, `Activate`/`Drain`, the watch window and rollback; `ServiceConn` in ritzlib; authd's persisted map and request ids. Gate: authd swapped while a session stays logged in, then rolled back | #6013 |
| S4 | `updated`, the `update` CLI, `svcd.admin`, the prompt's package and capability view; boot-dataset confirmation (§9.3) | #6014 |

What runs today (`mode=services`, `tools/test_netd_svcd_boot.sh`; beside the
shell under `mode=shell`, `tools/test_svcd_boot.sh`): init starts
`svcd` (`harland/svc/src/svcd.ritz`) in a `system` job, seeded with that job,
CHANNEL, NAMESPACE, RESOLVER, NETWORK, DEVICE, QUEUE, VF, INSPECT on the network
service, SERVICE for any name, DATASET and PAGER, and restarts it on the §5.3
backoff and budget. svcd parses each manifest
(`harland/svc/src/svc_manifest.ritz`: the `name`, `exec`, `args`, `after`,
`wants`, `requires`, `restart`, `serves`, `managed`, `swap`, `drain_ms`,
`start`, `idle_ms` and `root_critical` keys and the
`namespace`, `channel`, `resolver`, `device`, `queue`, `vf`, `network`, `net`,
`dataset`, `pager`, `job` and `connect` kinds; a `job` cap is the `system`
job, narrowed), starts each service with exact
capabilities in a job of its own, each narrowed to the manifest's rights,
once its dependencies are settled (§16, `harland/svc/src/svc_order.ritz`),
and on an exit ends the job and restarts it (`harland/svc/src/svc_restart.ritz`).
Three things differ from the design until their prerequisites land: a seed
carries GRANT, because the kernel copies only a handle that has it; a
`namespace` cap must be `/`, until U5 narrows one; and svcd does not adopt
yet, though `JobOpen` is built, so init ends `system` when svcd exits and
the next svcd starts every service afresh.

`svc restart <name> [--binary <path>]` (`harland/svc/src/svc.ritz`), like
`svc rehearse`, `svc swap`, `svc stop`, `svc status` and `svc handover`,
connects to `svcd.admin` (§6.2), sends the request (`svc_rehearse.ritz`,
NETD_LIVE_SWAP.md section 4) and prints svcd's verdict: `passed`, `failed`
or `refused`. `svc handover <name>` makes a service name's standby its
server (`tools/test_service_names_boot.sh`). A restart stops the service as
§16.3 says and starts it again, outside the crash budget, and is answered
once it is ready. `svc stop <name>` ends the service after every running
service that requires it (§16.3), and the answer lists them. With `--binary`,
svcd starts the service only if `<path>.sig` is a signed index (§10)
whose chain holds and whose index (`binary_sig.ritz`) names the service
and the binary's SHA-256; it starts its own copy, `/run/svcd/bin/<n>/<name>`,
of the bytes it checked, and keeps starting the service from it after a
crash. A cert below the installed record's sequence for its root (§10) is
refused. `svc swap` checks its binary the same way and starts the same kind
of copy, once that copy's bytes pass the rehearsal gate; a rehearsal runs a
copy of the bytes it is recorded against. Roots are the records in
`/etc/keys/root/`, those the user added at `/etc/keys/local/` (a DEV chain
refused through either), and `/etc/keys/dev/`, which only a development image
carries and through which a DEV chain is trusted (`svc_trust.ritz`). `pkgsign --cert C --key K
--service NAME <binary>` writes `<binary>.sig`. The swap right says who may
ask, and the signature what may run.

## 15. Orchestration: the service states

Sections 15-25 are the design for milestone O (#7105): what makes svcd a
complete service manager. They extend sections 3-6 and replace nothing in
the swap (§7-9). Section 25 lists the decisions and which card builds what.
None of it is built yet unless a section says so. Built (O6): section 20,
but for what §20.3 says is still direct. Built (O1): the state table
of §15.2 and the dependencies of §16.1, §16.2 and a requested stop (§16.3).
Built (O3): `ready` as §15.3's first and third rows say, and `health_ms`.
Built (O7): the shutdown of §16.3. Built (O2): the verbs of §21.2 but `install`,
`remove` and `instance`, for system services, with their rights (§21.3); a
stop's `Drain`; and the record of §17.2. Not built from §17.2: a manifest is
read once, when svcd starts, not at each start of its service. Built (O4):
all of §18, and with it §15.3's second row and the last column of §15.1
(`tools/test_service_demand_boot.sh`). Built (O5): the one-shots, timers and
missed runs of §19, and the `kind`, `health_ms` and `[timer]` keys of §24
that they need. The `services` test of the `net` session suite
(`tools/services_session.py`) plays all of it on the shipped set in one boot.

### 15.1 The states

A service is in one state. svcd holds it, writes it to `/run/svcd/state`
before acting on it (§3.2), and `svc status` prints it.

| State | Meaning | Job | Its names (§18.1) |
|---|---|---|---|
| `inactive` | not running, and nothing will start it but a request, a dependant or its timer | none | closed: `NoDev` |
| `listening` | on demand, not running; a connect starts it | none | held: a connect waits |
| `waiting` | wants to start; a dependency is not ready, or a backoff runs. Carries which, and until when | none | held |
| `starting` | its program runs and is not ready yet | live | held |
| `ready` | does its work (§15.3) | live | open: a connect reaches it |
| `stopping` | asked to drain, or being ended. Carries why: a request, a dependency's stop, idle, a swap, shutdown | live | held if it comes back by itself, else closed |
| `failed` | svcd gave up. Carries why | none; for `unended`, the job svcd could not end, held to end again | closed |

A swap is not a state: the service stays `ready` while its successor starts
beside it (§7.1). A `stop-start` swap goes through `stopping` and `starting`.

### 15.2 The transitions

Any pair not listed is a bug in svcd, not a case to handle.

| From | To | Caused by |
|---|---|---|
| `inactive` | `waiting` | it is in the boot set (§17), `svc start`, a dependant's start (§16.2), or its timer (§19) |
| `inactive` | `listening` | it is in the boot set and `start = "demand"` |
| `inactive` | `failed` | svcd: its manifest is in a cycle or names a missing service (§16.2) |
| `listening` | `waiting` | the first connect to one of its names (§18.2), or `svc start` |
| `listening` | `inactive` | `svc stop`, or `svc disable --now` |
| `waiting` | `starting` | svcd: every dependency is settled (§16.1) and the backoff is over |
| `waiting` | `failed` | svcd: a required service failed, or can't be started |
| `waiting` | `inactive` | `svc stop`, the stop of a service it requires, or shutdown |
| `starting` | `ready` | the service (§15.3) |
| `starting` | `inactive` | a one-shot (§19.1) exits 0; it never enters `ready` |
| `starting` | `waiting` | a crash (§5.3) inside the budget: an exit, a fault, or `health_ms` passed |
| `starting` | `failed` | a crash past the budget; a crash under `restart = "never"`; a refusal (svcd holds no such capability) |
| `starting`, `ready` | `stopping` | `svc stop` or `svc restart`; the stop of a service it requires; shutdown |
| `ready` | `stopping` | svcd: idle for `idle_ms` (§18.4) |
| `ready` | `waiting` | a crash inside the budget; a clean exit under `restart = "always"` |
| `ready` | `inactive` | a clean exit otherwise |
| `ready` | `failed` | a crash past the budget, or under `restart = "never"` |
| `stopping` | `inactive` | its job ended after a stop |
| `stopping` | `listening` | its job ended after an idle stop |
| `stopping` | `waiting` | its job ended after a restart, or a connect came during an idle stop |
| `failed` | `waiting` | `svc start` or `svc restart`, which also clears the crash count; a dependant's start does not. A failed one-shot also at its timer's next run (§19.1) |
| `failed` | `inactive` | `svc stop`, which clears it |
| any with a job | `failed` (`unended`) | svcd: ending the job failed. svcd keeps the job and its handle, spawns nothing beside it, and refuses a swap or rollback of it |
| `failed` (`unended`) | `waiting`, `inactive` | `svc start`, `svc restart` or `svc stop`, once the end it tries first succeeds; one try per request, else it stays |

The machine is a pure module, `svc_state.ritz`: a state and an event in, a
state and what svcd must do (spawn the program, end the job, or nothing) out,
on a clock the caller reads, as `svc_restart.ritz` is. Every row above has a
host test. A restart of a `waiting` service is a stop and a start: it cuts the
backoff short.

### 15.3 What `ready` means

| The service | Is ready when | Can be pinged, drained, stopped when idle |
|---|---|---|
| has `control = true` | it says `Ready` on its control page (§5.1) | yes |
| has `serves` and no control page | the kernel has seated it on every name in `serves`; svcd holds the names and is told of each seat (§18.1) | no |
| has neither | its program started | no |

So a program that knows nothing of svcd still runs as a service, and one
that serves a name can still be depended on. `health_ms` bounds the first
two rows. A service that can't be drained is ended at once on a stop.

### 15.4 Limits

What the kernel has room for bounds how many services run at once
(`MAX_JOBS` 256, `MAX_PROCS` 512, `PIPE_MAX` 256, 64 service names per boot).
Each running service costs a job, a pipe and two processes (its own and its
log collector, §20.2). A start the kernel refuses for room is a crash like
any other, and `svc status` names the resource. The shipped set is far below
all of them: with every service of §4.2 up at once it takes eight jobs and
pipes, sixteen processes and under twenty names. Two more bind user services (§22): 16
home-key leases at once (`HOME_LEASES_MAX`), of which each logged-in account
takes one more for its services job, and 256 distinct narrowed paths
(`NS_ROOTS_MAX`).

Instances (§26) are what fill these. At the tables' first sizes (128
processes, 64 jobs and pipes) a room host ran out at six to eight rooms of
about ten processes and six pipes each (ROOM_HOST.md §5.3); at these, memory
binds first, and a job has its own limits (§26.4), so one service can't take
the tables from the rest. The last 64 job slots are kept for jobs: a
spawn's groups may not take them. An instance
serves no name and costs none of the 64.

## 16. Dependencies

### 16.1 The three kinds

**Decided (D1).** Each is a list of service names in the manifest.

| Key | Starts the other too | Waits for it | If it can't start | When it is stopped by request |
|---|---|---|---|---|
| `after` | no | yes, if it is starting anyway | carry on | nothing |
| `wants` | yes | yes | carry on, logged | nothing |
| `requires` | yes | yes | this service is `failed`, naming it | this service stops first |

`requires` and `wants` imply the order: a service that starts another also
waits for it. A manifest never repeats a name in `after`.

A dependency is **settled**, and stops holding a start back, when it is:

- `ready` or `listening` (a connect will start it);
- a one-shot job that has exited 0 this boot;
- for `after` and `wants` only: `failed`, or `inactive` with nothing about
  to start it.

### 16.2 Starting

A start of S, whoever asks, takes everything S `requires` and `wants`,
and what those do, and moves each that is `inactive` to `waiting`. Each
then starts as its own dependencies settle, so independent services start
together. svcd starts nothing one at a time.

Checked when the manifests are read, and again at each start:

- **A cycle** through any of the three keys: the services in it are `failed`
  and the log names the cycle in order. The rest start.
- **A missing name** in `after` or `requires`: that service is `failed`,
  naming it. In `wants`: logged and ignored.
- **A service the kernel runs** (`managed = "kernel"`) holds nothing back.
- **A name that exists and is disabled** is not missing. `requires` and
  `wants` start it for this boot; `after` ignores it.

### 16.3 Stopping

Stop order is the reverse of start order. `svc stop S` first stops every
running service that requires S, and what requires those, dependants before
their dependencies; the reply lists them. Services that only want S, or come
after it, keep running. What S had started for itself keeps running too.

Stopping one service: names closed, `Drain`, then `Drained` or `drain_ms`,
then the job is ended. The restart policy never acts on a stop.

**Decided (D2): a crash does not cascade.** When a required service crashes
and restarts, its dependants keep running and reconnect by name (§7.2):
their connects wait, because the name is held through the backoff and the
start. `svc restart` and `svc swap` are the same to a dependant.

A required service that is `failed` for good leaves its dependants running
too. Their connects get `NoDev`, and their `svc status` says
`requires netd: failed`. Only a request to stop cascades. (O-D1, #7120, is
open; this is the recommendation.)

**Shutdown.** rzsh's `poweroff` and `reboot` ask the kernel for an orderly end
(`PowerAsk`, which needs POWER; `ritzlib.os.power` `ask_shutdown`). That wakes
init, which takes the ask (`PowerAsked`) wherever it waits beside svcd, and asks
svcd to stop everything, 10 s at most in all. It then syncs, and powers off or
restarts. From the ask on it starts no svcd again (§3.3). init does the same
when the shell of `mode=shell` exits. The first ask of a boot stands.

init asks with one `svcd.admin` request, `action = "shutdown"`, whose
`limit_ms` says how long svcd has, on a connection that carries the `shutdown`
right (§21.3, `indium/src/init_shutdown.ritz`). svcd takes it ahead of every
other request, and from then on starts nothing, runs no timer and answers
nobody else. In order, each part with a share of the time
(`harland/svc/src/svc_shutdown.ritz`) and what one leaves for the next:

1. the users' own services (§22);
2. the system's. A service is stopped once every service that depends on it,
   by any of the three keys, has ended. So a chain stops last started first,
   and what is independent stops together: a service that is slow to stop
   holds up only what it depends on. Each gets its `Drain` and `drain_ms`;
3. the logs: the last lines of those reach RAM, and svcstore stores them,
   syncs and ends (§20.3);
4. the root-critical services (§23.1), after a `sync`: one that serves files
   loses what it has not made durable when it ends. Their own last lines are
   not stored.

What has not ended when its part is over is ended then and there, so a
service that ignores its `Drain` delays the machine by no more than the limit.
svcd then answers. init goes on without an answer that does not come in time.
rzsh ends the machine itself when init takes no ask, as in a boot with
`run=`, or has not ended it in 20 s.

A process that holds POWER and calls `AcpiPoweroff` or `Reboot` directly skips
all this, as a power cut does. The `orderly-poweroff` and `orderly-reboot`
tests of the `shutdown` session suite (`tools/shutdown_session.py`) play it.

## 17. Enabled and started

### 17.1 Two different things

**Started** is now: a state (§15), lost at reboot. **Enabled** is at boot: a
record, which starts and stops nothing by itself. `svc enable --now` and
`svc disable --now` do both.

The **boot set** is every service that is enabled and whose `modes` include
the boot's mode. svcd starts it, and what it requires and wants.

### 17.2 Where it is recorded

The manifest's `enabled` key is the image's default (true when absent).
`/etc` is read-only and an override replaces a whole file
(PERSISTENT_TREE.md §9), so overriding the manifest just to turn a service
off would freeze an old copy of it across updates. The record is a file of
its own beside the manifest, read through the same layers:

```toml
# /var/etc/services/sshd.state
enabled = true
```

| Command | Writes |
|---|---|
| `svc enable NAME`, `svc disable NAME` | `/var/etc/services/<name>.state`, and removes the `/run/etc` one |
| the same with `--until-reboot` | `/run/etc/services/<name>.state` |

The first layer that has the file wins, then the manifest's key. The file
has the one key. One that does not parse is an error svcd logs and shows in
`svc status`, and the service counts as disabled.

With no writable pool, `/var` is RAM: the record is made, and the reply says
it lasts until reboot. For a service in `/etc/services` whose manifest is
replaced in `/var/etc/services`, the override is used whole, and
`svc status` says which layer the manifest came from.

svcd reads a manifest again at each start of its service, so a changed file
takes effect at the next start. `svc status` says when the running service
was started from an older one.

### 17.3 Boot modes

init passes svcd its mode as `--mode shell|login|prism|services`
(`prism-session`, `prism-v2` and `unlock` are `prism`). `modes` lists the
modes that start the service; absent, all four. An empty list is refused:
`enabled = false` is how a manifest says never. A service of another mode is
`inactive`, and `svc start` or a dependant still starts it. A svcd told of no
mode, as a test's is, starts the services of all of them. Boots that power off
after a program (`mode=test`, `mode=prismd`, `run=`, `client=`) start no svcd.

### 17.4 One svcd

**Decided (D7).** One svcd supervises every service.

**Built**, for authd and sshd:

- authd's manifest is `/etc/services/authd.toml`, for the modes `login` and
  `prism`. A boot whose people do not log in (`mode=prism`, the v1 desktop)
  has no `users` job, and svcd says so and leaves authd `inactive`;
- sshd's is `/etc/services/sshd.toml`, with `enabled = false`;
- `sshd=on` and `sshd=off` make init write `/run/etc/services/sshd.state`
  before it starts svcd. The boot word therefore wins for one boot, and
  `svc enable sshd` is the lasting form;
- svcd lists a service with `logins = true` at once and starts it only when
  storage has settled (§23.2). init says so after the unlock and after a
  first-boot setup, and puts the image's authorized keys in the homes first;
- svcd holds the source of everything a login may be given, so `logins = true`
  is read from the image's manifests and a signed package's alone. An override
  in `/run/etc` or `/var/etc` that says it is refused, and so is a
  `svc swap --manifest` of one.

While svcd runs an `overlap` swap it answers nobody else. A login or a logout in
that time goes on without it: authd waits one second for svcd to take a session's
account, and that session then has none of its own services.

**To come:** `prismd` becomes a manifest as §4.2 has it (#7807), so init no
longer starts any service but svcd. svcd keeps its directory argument for
tests, which replaces `/etc/services`, and serves `svcd.admin<dir>` then
(§6.2).

**Decided (D8).** The names stay `svcd` and `svc`.

## 18. Start on first connect

### 18.1 Held names

The registry (§6, #7021) answers `NoDev` for a name nobody serves. Two more
calls let svcd make a connect wait instead:

| Call | Needs | Does |
|---|---|---|
| `ServiceHold(name, limit_ms)` | HANDOVER | holds `name`: every connect to it parks, whether or not a server is seated, for at most `limit_ms` from that connect |
| `ServiceRelease(name, open)` | HANDOVER | ends the hold. `open`: the parked callers, in order, and every later one get the active server. Not `open`: they get `NoDev` |

The kernel posts two records on the holder's inbox, each carrying the
service's id: `EVENT_WANTED` at the first connect after a hold, once per
hold, and `EVENT_SERVED` when a server takes a seat on a held name. If the
inbox is full, that connect returns `Again` and the client tries again. Every
name is released when its holder exits: to its server if one is seated,
else `NoDev`. A dead svcd never leaves a client parked.

svcd holds every name in a manifest's `serves` while the service's state
says so (§15.1), not only for services on demand. So **decided (D3)**: a
connect to a service that is starting, restarting or being started on demand
waits for it, and there is one mechanism for all three.

`ServiceConnect` gains a patience in ms, and the caller parks for the lesser
of that and the hold's limit. 0 never parks and gives `Again` on a held name.
`service_connect_within` passes what is left of its own patience, so §7.2's
10 s bound still holds. `ResolverAttach` honours a hold on `resolver`; netd's
slot does not until it becomes the name `net`.

Two services may serve one name, as active and standby (§6.1). It is open
while either is `ready`, else held while either will be, else closed. The
policy is `svc/src/svc_names.ritz`.

### 18.2 The sequence

A service with `start = "demand"` must have `serves`. At boot svcd holds its
names and it is `listening`. Then:

1. A client calls `ServiceConnect`. The kernel checks its capability first,
   so a caller without CONNECT gets `Perm` and starts nothing.
2. The caller parks. `EVENT_WANTED` wakes svcd, which moves the service to
   `waiting` and starts it with its dependencies (§16.2).
3. The service serves its names and becomes `ready`. svcd releases them, and
   the parked callers get their channels.

### 18.3 The timeout

`health_ms` runs from the service's own start. A caller may also be waiting
for its dependencies, so `limit_ms` is the largest sum of `health_ms` along
any chain of dependencies not yet settled, the service included. A crash adds
the time that run took and its backoff, and svcd holds the name again with
the new limit, which counts for the callers already parked too. A restart's
drain adds its `drain_ms`. A hold is at most an hour, which is also what a
one-shot dependency with no limit (`health_ms = 0`, §19.1) adds. A caller
gets `NoDev`:

- at `limit_ms`, or its own patience;
- as soon as the service is `failed`. Past the crash budget every connect
  gets `NoDev` at once until `svc start`. A root-critical service has no
  such budget (§23.1): its clients wait through every try, to `limit_ms`.

svcd never connects to a service it supervises, and nothing it needs may
wait on one: it would park on itself. Clients of svcd ask; svcd answers. Two
services that connect to each other before they are ready time out at
`health_ms`; the manifest should say `after`, which reports it as a cycle.

### 18.4 Idle stop

`idle_ms` stops a service on demand once it has had no client for that long.
0, the default, never does. It needs `control = true`, since only the service
knows whether it is busy: its answer to `Ping` carries the most client
channels it had open at once, or requests in hand, since its last answer
(§5.1), so a client that comes and goes between two Pings counts. The time
runs from the first `Pong` without one; with a Ping a second, the stop comes
up to two seconds after `idle_ms`.

svcd holds the names **before** it sends `Drain`, then asks two more `Ping`s:
the second is answered by a turn of the service's loop that began after the
hold, so it counts every client that had connected. With one, the stop is off
and the names open again. A client that connects during the stop parks, and
svcd starts the service again when the old job has ended. No connect is lost
to the race. svcd waits for the drain, so `drain_ms` is at most 5000 with
`idle_ms`, as for an overlap swap (§7.1).

A service reached any other way than by name can't be on demand. sshd is the
case in point: its clients reach a TCP port, so it runs whenever it is
enabled.

## 19. Schedules

### 19.1 One-shot jobs

`kind = "oneshot"` is a program that runs and ends. The default, `"service"`,
is one that keeps running. For a one-shot:

- Exit 0 is success: the state is `inactive`, and `svc status` says when it
  ran and for how long. Anything else is a failure.
- `restart` defaults to `"never"`: a failure is `failed` until the next run
  or `svc start`. `"on-failure"` tries again on §5.3's backoff and budget.
  `"always"` is refused.
- `health_ms` is how long it may run; it is ended past that, a failure. 0,
  the default for a one-shot, is no limit.
- It may not have `serves`, `start = "demand"` or `idle_ms`.
- A dependant waits for its exit 0 (§16.1), so a set-up step is a one-shot
  that others require.

Without a `[timer]`, an enabled one-shot runs once each boot.

### 19.2 The timer

**Decided (D4): a `[timer]` table in the service's own manifest.** The
service must be a one-shot, and it runs when the timer is due, not at boot,
so a manifest with both a `[timer]` and a `start` is refused.
Its capabilities, dependencies and log are as any service's.

```toml
name = "scrub-report"
exec = "/bin/scrub-report"
kind = "oneshot"

[timer]
calendar = "mon-fri 03:00"
missed = "run"
```

| Key | Form | Due |
|---|---|---|
| `every` | a duration: `"90s"`, `"15m"`, `"6h"`, `"1d"` | that long after the last run started |
| `calendar` | `"[days] HH:MM"` | at that local time on those days |
| `after_boot` | a duration | that long after svcd started its boot set |
| `missed` | `"run"` or `"skip"` | what a run missed while the machine was off does (§19.3) |

One of `every` and `calendar`, or neither with `after_boot`. `after_boot`
beside `every` sets the first run; without it the first is one interval in.
`after_boot` beside `calendar` is refused. The shortest `every` is 1 s.

`days` is `daily` (the default), weekdays (`mon`, `mon,thu`, `mon-fri`) or
days of the month (`1`, `1,15`). `HH` may be `*`, every hour. A day the month
does not have is skipped. Anything else is a parse error.

- **The clock.** `every` and `after_boot` count on the monotonic clock.
  `calendar` is local time (`ritzlib.tz`, `/etc/localtime`). A time that a
  daylight-saving change skips runs at the first minute after the gap; one it
  repeats runs the first time only.
- **A clock step.** svcd works out the next run again whenever the wall clock
  moves against the monotonic one, which it checks at each wake, at least
  every 60 s. A step forward over one or more due times runs the job once. A
  step back never repeats a time already run.
- **No wall clock** (the RTC could not be read): calendar timers wait, and
  `svc status` says so.
- **Still running** when the next run is due: that run is skipped and
  logged. Runs never stack. A failed run does not stop the timer.
- `svc start NAME` runs the job now and does not move the schedule.
  `svc disable` stops the timer from the next boot, `--now` at once.
  `svc enable --now` sets it from then, and runs the job now.

### 19.3 Missed runs

**Decided (D5): a run missed while the machine was off runs once at the next
boot, however many were missed.** `missed = "skip"` opts out.

svcd records the due time and the start of each run in
`/var/lib/svcd/timers/<name>`, before the program starts. At boot, a timer
whose next due time after that record has passed is due now. Missed runs
start once the boot set has settled, one at a time.

- A run that a power cut ended has started, so it is not missed: a job that
  crashes the machine must not run at every boot. `svc status` says
  `interrupted`.
- An `every` shorter than an hour is not recorded and has no missed runs. It
  would write the pool all day to save nothing.
- A timer with no record, such as a new one, has missed nothing.
- With no writable pool, or before the wall clock is known, nothing is missed.

## 20. Logs

### 20.1 The decision

**Decided (D6): every service's output is kept on disk, rotated and
bounded.** Every line goes to RAM first and one process moves it to disk.
That one path covers a running system, early boot, a machine with no pool,
and the storage service itself, whose log must never wait for storage.

```
service ─ stdout+stderr ─ pipe ─ svclog (one per service)
                                    │ segments in /run/svcd/log/<name>/
                                    ▼
                                 svcstore (one) ── /var/log/svc/<name>/
```

### 20.2 The collector

Each service's stdout and stderr share one pipe, read by its own `svclog`
process. svcd can't read them itself: a pipe holds 4 KiB, svcd waits seconds
inside a live swap, and a service whose pipe is full stops at its next
`print`. The collectors run in one job of their own under `system`, so they outlive an
svcd crash as the services do. Each run of a service has its own, which ends
when the last writer has gone, so a dying service's last lines are kept.

A record is one line: the time (UTC, to the ms; `+12.345` since boot while
the wall clock is unknown), a space, and the text. A line past 4000 bytes is
split, so a record fits one message. svcd's own `[svcd]` lines are a log of
their own, `svcd`, whose collector init starts; a svcd of another services
directory has that in its log's name (`svcd-etc-logins`).

The collector adds each line to an open segment (`RUN.SEQ.open`) as it comes,
so `svc logs` has it at once, and closes the segment after 16 KiB or 1 s, for
svcstore to move. An open one is its collector's and the readers' only. It keeps at most 128 KiB a service in
RAM: past that it drops the oldest segment and writes `lost N lines` in its
place. Once more than 64 segments wait it joins the oldest, since a file takes a
page however short it is. It never waits for the disk.

A service's stdout is a pipe, so what it prints is held until it sleeps, exits
or fills its buffer, and is lost if it is killed first: a service calls
`stdout_line_buffered()` (`ritzlib.io`) as it starts. The order of lines holds
within one service only; between two, compare their times. A session authd
starts is no part of authd's log: it gets authd's stdin, the console, as all
three of its streams.

`services-log=console` makes every collector copy each line to the console
as well, which the boot tests read. `console = true` in a manifest of the
image does so for that service in every boot: sshd's host key is checked there
before a first login.

### 20.3 On disk

`svcstore` moves closed segments to `/var/log/svc/<name>/`, a state dataset
(§9.1) under the machine key; until datasets exist it is a directory of the
pool. It appends every second, syncs every 5 s and as soon as it moves a crash
record, and removes a segment only once it is synced. A power cut costs at
most the last 5 s.

`current` rotates to `1`, `2` and `3` at a quarter of the service's
`log_kib`, 4096 by default (1 MiB a file). The oldest is removed. A line
`-- boot <n> --` marks where each boot starts; `/var/log/svc-boots` counts
them.

- **Early boot.** Until the pool is mounted there is no svcstore, and the
  segments stay in RAM under the same bound. When init says the storage has
  settled (§23.2), svcd starts svcstore, which moves them in order. Until O7
  init says nothing: svcd looks at `/sys/storage/state` each second while it
  says a pool may still be mounted.
- **No writable pool** (the laptop stick; `/sys/storage/state` is `none`,
  `read-only` or `unusable`). No svcstore starts. The newest 128 KiB of each
  service stay in RAM, `svc logs` works on them, and `svc status` and the
  first line of `svc logs` say the log is lost at reboot.
- **A full pool.** svcstore keeps the segments in RAM and tries again each
  minute; the RAM bound drops the oldest.
- **A shutdown.** svcstore's standard input is a pipe from svcd. When svcd
  closes it (§16.3), svcstore moves what is left, syncs and ends.

svcstore is to do all of svcd's reads and writes of the pool: logs, `.state`
files, timer records and overriding manifests. svcd must be able to restart
the storage service, so it can't be stuck in a call to it (§23). Built (O6):
the logs and crash records. `.state` files and timer records are still
written by svcd itself, through `svc_store.ritz`.

### 20.4 Reading it

`svc logs NAME` prints the last 100 lines; `-n N` the last N; `-f` follows;
`--boot` starts at this boot. svcd checks the right (§21) and starts a
`svclog read`, which reads the files and the segments still in RAM; svcd passes
its lines on, for at most four clients at once, and never opens the files. `svc` prints
bytes that would control the terminal as `?`.

At each crash svcd keeps a record: the time, the exit status or fault, how
long the service had run, and the last 20 lines. `svc status` shows the
newest, and `log_on_disk`; the last five are kept in the log's directory.

## 21. The admin protocol

### 21.1 The exchange

`svcd.admin` (§6.2, #7021): a client connects, sends one request, a TOML
message with an `action`, and svcd closes the channel after one verdict line
that starts `passed`, `failed` or `refused`. New here: before the verdict
svcd may send any number of `MSG_BODY` messages, each whole records or lines.
`svc`'s exit status is unchanged: 0 passed, 1 failed or refused, 2 usage, 3
no answer.

A request that waits for a service (a start, a stop) is answered when the
service gets there. svcd serves other requests meanwhile; a second change to
the same service waits its turn. At most four clients follow logs at once.
A rehearsal is the exception: no other request is taken until it ends.

### 21.2 The verbs

| `svc` | Keys beside `service` | Right | Body | `passed` when |
|---|---|---|---|---|
| `list` | none (and no `service`) | `view` | one line a service: name, state, enabled, since when | sent |
| `status` | | `view` | TOML: state and why, enabled and by which layer, job, pid, uptime, restarts, last exit, next run, what it requires, the program it runs and whether a swap of it is watched, the crash record | sent |
| `logs` | `lines`, `follow`, `boot` | `view` | lines | sent, or the client left |
| `start` | | `control` | what started with it | `ready`; a one-shot, at exit 0 |
| `stop` | | `control` | what stopped with it | its job has ended |
| `restart` | | `control` or `swap` | | `ready` again |
| `restart` | `binary` | `swap` | | as today (§14) |
| `rehearse`, `swap`, `handover`, `rollback` | as today; §9.2 | `swap` | | as today |
| `enable`, `disable` | `now`, `until_reboot` | `enable` | | recorded, and done if `now` |
| `install` | `manifest` (its text), `binary` | none to propose, `install` to approve (§21.5) | the capabilities it asks for | installed |
| `remove` | | `install` | | stopped, disabled and deleted |
| `instance` | `template`, `op` (`create` or `remove`), `instance`, `params` | `instances` on the template (§26.3) | | created and recorded, or stopped, disabled and deleted |

Any of these except `rehearse`, `swap`, `handover`, `rollback`, `install`
and `remove` takes `user = true`, `svc --user` (§22.3).

Three more are for services, not for `svc`:

| Action | Right | From | Does |
|---|---|---|---|
| `session-started`, `session-held`, `session-ended` | `sessions` | authd, sshd | says which job is whose session (§22.2) |
| `account` | `sessions` | authd | an account's bundle, at authd's start and when it changes (§22.5) |
| `describe`, `mint` | `mint` | prism-session, sshd | what an elevation would allow, then the capability for it (§21.4) |

### 21.3 The grant word

The low 16 bits are rights. The high 16 say which service they are for: 0
for every one, else its number in `/run/svcd/<services dir>/numbers`, which a
restarted svcd keeps. A refusal names the right that is missing.

| Bit | Word in `rights` | Bit | Word |
|---|---|---|---|
| 0 | `swap` (#7021) | 4 | `install` |
| 1 | `view` | 5 | `sessions` |
| 2 | `control` | 6 | `user` |
| 3 | `enable` | 7 | `mint` |
| | | 8 | `instances` (§26.3) |

Bit 9 is `storage`: saying that storage has settled (§23.2). Bit 10 is
`shutdown`: stopping every service for good (§16.3). Both are init's alone, so
they have no word in a manifest and `svc` has no verb for them.

A manifest may name any of the others for `service = "svcd.admin"`. The kernel
takes the first capability a process holds for a name, so a service with two
lists the one it connects with first.

### 21.4 Who holds what

| Holder | Rights |
|---|---|
| the console session of a machine without accounts (init seeds it, #7021) | `swap`, `view`, `control`, `enable`, `install` |
| a session authd or sshd starts | `user` |
| authd | `sessions`, and `mint` for the text console's elevations, in its manifest; and `user`, lent beside it to seed into sessions |
| sshd | `mint` and `sessions` in its manifest; and `user`, lent beside it to seed into logins |
| prism-session | `mint` |
| `updated` (§11) | `swap`, `view` |
| `roomd` (ROOM_HOST.md §2.2) | `instances` on the template `room` |

A session's `user` right reaches its own services and nothing of the
system's, not even `view`. authd seeds it with INHERIT, so what the session
starts has it and an exact-caps app does not. With it a display
session takes all 32 of a spawn's seeds (USERS.md). authd finds it among its
own seeds by the grant word, `user` alone: the rights are the same as those
of its own `svcd.admin`, which no session may have.

**Elevation.** ELEVATION.md's `Service` kind is how a user acts on a system
service. `sudo --service sshd -- svc stop sshd`:

1. prism-session asks svcd to `describe` the service, and the prompt shows
   the answer.
2. On approval it asks svcd to `mint`: svcd makes a CONNECT capability for
   `svcd.admin` whose grant word is `view`, `control` and `enable` for that
   one service (`install` instead for a pending install) and grants it to
   prism-session. No one else can narrow the name, and `CapDerive` keeps the
   grant word (#7021).
3. prism-session grants it to `sudo` with SEED, as it does every elevation,
   and `sudo` seeds it into `svc`. A seed comes before what a child inherits,
   so `svc` connects with it and not with the session's `user` right.
4. The lease ends as any does: prism-session revokes its copy.

**Elevation over ssh.** There is no trusted prompt, so a key approves
instead of a password (O-D4). sshd does what prism-session does above, on an
endpoint it seeds into each login's shell:

1. sshd asks svcd to `describe` the service.
2. It opens a channel to the agent the client forwarded and has a key of
   `/var/lib/sshd/elevate_keys` sign a challenge that names the user, the
   service, what is granted and for how long, the command, the connection and
   a fresh nonce. sshd writes the challenge and checks the signature; no
   process of the session can reach the agent.
3. Only then does it ask svcd to `mint`, and grants the capability to the
   `sudo` that asked. It revokes it when that `sudo` exits, the lease ends or
   the session does.

It gives what the trusted prompt gives: one request, no standing authority.
ELEVATION.md, "Over ssh", has the list, the refusals and what a signature is
worth with each kind of agent.

prism-session, sshd and authd hold no GRANT source of their own for `svcd.admin`.
svcd may grant them one because of a rule for the server of a name: it may
grant a capability to connect to that name, and to no other, to a process
that holds the other end of a channel it holds.

**On the text console** there is no display to draw the trusted prompt on, so
authd is the authority (O-D4, #7123). It serves `authd.elevate`, which every
session it starts there can reach. `sudo` asks on it, and authd does what
prism-session does above: `describe` (the prompt lists what a pending install
asks for, §21.5), a password, `mint`, a grant to `sudo` with SEED, and a
revoke when the lease ends. authd reads the password from the console itself,
and the kernel cuts the session's programs off from what is typed until it
has it (ELEVATION.md §4.4). What lets it is INPUT with ASSIGN, which init
lends svcd on the text console alone; without it authd offers its
sessions no elevation. A build that is swapped out refuses the prompt it has up
and revokes its grants, and the next one serves the name. An account whose password nobody knows is refused
`no-password`: it elevates over ssh, and is given a password there.

### 21.5 Installing a system service

A user who built a program makes it a system service so:

1. Sign it: `pkgsign --manifest web.toml` writes an index that names the
   manifest's and the binary's SHA-256. The key is one this machine trusts:
   the image's in `/etc/keys`. (Not built: a developer adding their own
   once, through the prompt, S-D6.)
2. `svc install ./web.toml --binary ./web` sends the two paths. svcd reads
   the files, and `./web.sig`, only where the caller's session reaches
   them, parses the manifest, checks the signature, and answers with the
   capabilities it asks for. Nothing is written: it is pending, in memory,
   for ten minutes.
3. `sudo --service web -- svc install --approve web`. The prompt shows the
   manifest's capabilities, from svcd, not from the asker.
4. svcd writes `/var/etc/services/web.toml` and
   `/var/lib/svcd/installed/web/` (the binary, the index), disabled.
   `svc enable --now web` is the next command.

Any session may propose; an account has one install pending, and svcd at
most four. **What is approved is what was shown:** once svcd has described a
pending install to an authority, its proposer can't replace it until it
lapses, and svcd takes an approval only of one it has minted the `install`
right for. A caller that holds `install` itself needs no second step.

svcd checks the signature and the hashes again at every start, since the pool
can be written by others that hold the whole tree. An install can't take the
name of a service in the image, or one marked root-critical: that is an
update (§10, §11). Never-grantable kinds (§4.1) stay so. With no writable
pool an install is refused.

## 22. User services

### 22.1 What one is

**Decided (D9).** A user can have their own program run as a service, holding
no more than they do, that keeps running after they log out. It is a service
in every way sections 15-20 describe: states, dependencies, timers, budget,
logs. It differs in who owns it and what it may hold.

- **Its name** is per account: aaron's `web` and jimmy's are two services.
  A dependency names one of the same user's services.
- **Its manifest** is `~/.config/services/<name>.toml`, in the user's home
  dataset, beside its `.state` file. `enabled` defaults to false: a file
  that lands in the directory starts nothing. It is not signed; it holds
  nothing its author does not.
- **Its job** is under the `services` job (§3.3), never `system`, in one of
  two jobs of its account: one for the services that start at a login, one for those
  that start at boot.
- **Its environment** is a login's: `HOME`, `USER`, `PATH`.

`serves`, `start = "demand"`, `managed`, `modes`, `spawns`, `swap`,
`root_critical` and the kinds `device`, `queue`, `vf`, `pager`, `job`, `sysfs` and
`connect` are refused in a user manifest. The kernel has 64 service names a
boot and never frees one, so users get none until it does.

### 22.2 How svcd knows whose session asks

Not from the request. The kernel stamps the sender's pid on it, a pid is
never reused, and `/sys/proc/<pid>/job` gives its job. svcd knows whose job
that is because the process that made the session told it:

1. authd starts a session's job and sends `session-started`: the job's id,
   the account's id, name and home, and its bundle.
2. svcd makes the account's **services job**, a child of `services`, if there is
   none, and answers with its id.
3. authd loads the home key for that job too (`HomeKeyLoad`), while it has
   the key in hand, and sends `session-held`. svcd never sees a key. Then
   svcd starts the user's enabled services.
4. `session-ended` when the session is over. svcd ends the services job
   before it answers if nothing runs in it, so the home is locked by the time
   the next prompt is up.

sshd says the same of its logins, in less: `session-started` once the user has
authenticated and before the login's first program runs, and `session-ended`
once its job has ended, whichever way the connection went (a clean exit, a
client that is gone, netd's end, a program that did not start). Two logins of
one account are two sessions. sshd has no home key, so there is no step 2 or
3: svcd answers with no services job, and refuses a `session-held` for such a
session. Which of the two a session is svcd reads from the job's parent,
`users` or `remote`, and takes nobody's word for it.

What a login over ssh can do with its `user` right follows:

- **`svc install`** of a system service, which waits for an approval as
  anyone's does: `sudo --service NAME -- svc install --approve NAME`, signed
  by a key allowed to elevate (§21.4, §21.5). Another account neither sees
  the proposal nor can approve it. svcd reads the files as the account's
  session reaches them, so not from `/tmp`, and from the home only while that
  is open.
- **`svc --user`** only while the home is open: because the account is logged
  in at the machine too, or a service of its own still runs. A key opens no
  home, so a login over ssh alone is refused, and told so. Nor does it keep a
  home open: when the last login at the machine ends and no service of the
  account runs, its home is locked, whoever is on ssh.

authd waits a short while for svcd, and a login goes on without user services
if it does not answer; so does sshd's. When authd starts it also tells svcd of every account
(`authd/lib/roll_call.ritz`), and of one again when its bundle changes; svcd
starts the account's `boot` services then, and forgets each session of it
whose job has ended, since one that did while no authd ran is never
announced as over.

Not built: neither authd nor sshd announces its live sessions again after
svcd restarts. Such a session is refused, as in no account's session, until
its user logs in again.

A caller in no announced job is refused: a system service, or the console of
a machine without accounts, whose user already administers the system set.

### 22.3 What it may hold

**The capability list must be a subset of what the session holds.** svcd
checks each `[[cap]]` against the announced account, at `enable`, at every
start, and names the first one that is too wide:

| Kind | Allowed when |
|---|---|
| `namespace` | `path` is at or under a mount of the account's view (authd `session_mounts`), with no right that mount lacks, and is no path the view hides (the account store) |
| `channel`, `resolver` | the rights are ones a session has; never `serve` |
| `hypervisor` | the account's bundle has it |
| `gpu`, `audio` | the machine has one: every session is then given it |

The last three are kinds only a user manifest may name, and init seeds svcd
with them for this. POWER stays never-grantable.

svcd cuts each capability from **its own**, never from one the session hands
over. A copy dies with the process that granted it (`cap_revoke`, SYSTEM.md
"Delegation"), so a service holding its session's copies would lose them at
logout. The check is what keeps svcd's wider authority out of it, so it is a
pure function with a test for each kind, and `/ritz-sec` runs on it.

svcd holds the whole tree and the user writes the files, so it opens a
manifest or a binary under a home through `ritzlib.confined`, which follows
no link. It starts the service from its own copy of the binary in
`/run/svcd/bin`, removed once the program is loaded, so the file can't change
between the check and the start. The service prints into a pipe; `svclog`, in
the account's job and holding the log's directory alone, writes the log.

`svc --user` verbs reach the caller's own account only. There is no way to
name another's.

### 22.4 After logout

Services outlive the session because their job is not the session's. The home
key is held for the services job, so the home stays readable to them.

**This weakens a promise.** USERS.md part 2b says logout wipes a user's key.
With a user service running, it does not: the key goes when the services job
ends. svcd ends that job at logout if nothing runs in it, and when its last
service stops after a logout, so a user without services loses nothing.
`svc --user enable` prints what it means. (O-D2, #7121, is open; this is the
recommendation.)

The log of such a service is in the home, under the user's key:
`~/.local/state/services/<name>.log`. Its owner reads it as a file: `svc logs`
(§20.4) reads the system's services' alone. It starts over at a start of the
service that finds it too long.

### 22.5 After a reboot

The home is encrypted under a key that comes from the user's password. Until
they log in, nobody can read their manifests, their binaries or their files,
svcd included. So there are two kinds, and the manifest says which:

| | `start = "login"` (the default) | `start = "boot"` |
|---|---|---|
| Starts | when the user first logs in after a boot | with the boot set, nobody logged in |
| Runs from | the home | svcd's copy of the manifest and binary, made by `enable`, in `/var/lib/svcd/users/<account id>/<name>/`, under the machine key |
| May hold | §22.3 | §22.3, less every path under the home |
| Its job | the services job, which holds the home key | the account's other job, which does not |
| Its log | in the home | `/var/log/svc-users/<account id>/<name>.log` |
| Changing it | edit and restart | `enable` again, which copies again |

A `boot` service has no storage of its own but `/tmp`: svcd grants nothing
the session does not hold. A shared dataset (USERS.md, K5) will be the way to
give it some.

svcd checks a `boot` service against the account's bundle again at each boot,
so it starts them once authd has sent its `account` messages. A removed
account, or one whose bundle no longer covers the service, does not start it;
if it runs, it is stopped. Any account may have them (O-D3, #7122, is open;
this is the recommendation).

A login over ssh with a key brings no password and unlocks no home, so
`svc --user` is refused there (§22.2), and `enable` of a `boot` service is done
once from a login at the machine. On a machine reached only over ssh, a
service is a system one, installed and approved there. Such a login can still act on a system service, with `sudo` and a
signature from a key allowed to elevate (§21.4).

## 23. Root-critical services

### 23.1 The class

**Decided (D10).** Some services hold up the ones that would repair them. The
storage service is the first: #7116 designs it. svcd leaves room for the class
with `root_critical = true` in a manifest, which changes these rules:

| | Any service | Root-critical |
|---|---|---|
| Starts | once storage has settled | first, before any pool is mounted |
| Its manifest | the three layers of `/etc` | the image's `/etc/services` only |
| Its binary | read from `exec` at each start | copied to `/run/svcd/bin` at svcd's start; only ever started from there |
| May depend on | any | root-critical ones |
| `svc stop`, `svc disable`, an idle stop | yes | refused, whatever right the caller has |
| `restart` | its policy | always, any exit |
| The crash budget | five, then `failed` | never `failed`: it is tried every 8 s, and each crash is logged |
| At shutdown | reverse order | last, after svcstore has synced |

`kind = "oneshot"`, `[timer]`, `start`, `idle_ms`, `modes` and `enabled` are
refused beside it, and so is the key in an installed or user manifest. Every service
that is not root-critical depends on them all without saying so.

**Built** (`harland/svc/src/svc_critical.ritz`;
`tools/test_svcd_critical_boot.sh`). Four rules are more exact than the table:

- A try starts at least 8 s after the last one did, so a service that ran
  longer than that is started again at once.
- `svc enable`, `svc rollback` and `svc restart --binary` are refused too:
  the first says nothing, and the other two run a build without a rehearsal.
  Going back to an old build is a swap to it.
- An exit with `EXIT_DEVICE_UNFIT` (`ritzlib.svc_control`) is the one it is
  not tried again after: the kernel could not reset the service's disk and
  gives it to nobody, so svcd logs that and restarts the machine, with the
  source of POWER it holds for login sessions (§4.2). Only the login services
  can be lent that.
- A swap to a signed package is refused, since its signature stands for a
  rehearsal. An update's new build of the service starts with the next boot
  (§9.3).
- A manifest whose `exec` is not on a file system in RAM is refused, and so
  is any other manifest that takes a root-critical service's name. Only the
  svcd of `/etc/services` has the class.

### 23.2 Two phases of boot

1. init starts svcd, which starts the root-critical services and holds
   everything else.
2. init unlocks and mounts the storage (FULL_DISK_ENCRYPTION.md, "Unlock"),
   and tells svcd over its channel that the storage has **settled**: mounted,
   read-only, absent or unusable. svcd starts svcstore if the pool is
   writable, reads the manifests with their `/var/etc` layer, and starts the
   boot set.

While storage is in the kernel the image has no root-critical service and the
first phase is empty: svcd starts everything at once, as if it had been told.

**Built**, without svcstore. init says it with one `svcd.admin` request,
`action = "storage-settled"`, on a connection that carries the `storage`
right (§21.3, `indium/src/init_storage.ritz`). It asks as soon as svcd is up
when `/sys/storage/state` is final and the boot has no setup to do, and
otherwise after the unlock or the setup. In `mode=services`, where nothing unlocks a
volume, it says so to each svcd it starts. Until then svcd answers
a request about any other service with `storage has not settled`, and refuses
an install (§21.5), since it can't know yet which names are taken.

On a boot with a locked volume, init still waits for svcd's netd to take the
NIC before it unlocks. With a root-critical service in the image that netd
comes after the unlock, so the wait runs out (5 s, logged). The boot that
first ships one (STORAGE_SERVICE.md ST14) has to move that wait, and to start
netd before a setup that needs the network (`setup=ec2`).

A service with `logins = true` (§4.1) waits for the same word with or without
a root-critical service in the image, and its enable record is read again then.
It holds up neither the others nor the report that the boot came up.

### 23.3 Nothing may need the disk

From the moment a root-critical service stops until the next one is ready,
nothing on the path that restarts it may touch the pool:

- svcd and the collectors are started from RAM (the initramfs, or a copy in
  `/run/svcd/bin` that init makes), and svcd's own state is in `/run`.
- Only svcstore opens a pool path (§20.3). It may block; svcd does not.
- Verbs that need the pool (`enable`, `install`, `logs` past the RAM
  segments) are refused as `storage is restarting`.

`/run` is capped at an eighth of RAM, 16 MiB at least (PERSISTENT_TREE.md
§4), and shared. svcd refuses to start a swap whose binary would not fit
beside the copies it must keep.

**Built** for the binaries: a service's first start copies `exec` to
`/run/svcd/bin`, a swap adds the new build's copy, and the old one goes only
when the watch window ends. A rollback in it drops the new one. The room is what
`statfs` gives for `/run`, less 1 MiB svcd leaves for everyone else. The
kernel does not cap `/run` yet, so that is the RAM left. Its log is in RAM
too (§20.2), and a collector that will not start does not hold it up. svcd and
init wait at most 5 s for a service that serves files (`ServiceLimit`), so one
asked for a program on the pool goes on to start the service. svcd itself and
the verbs that need the pool are not treated apart yet.

### 23.4 The swap

The swap is netd's (NETD_LIVE_SWAP.md §3) with a stricter ladder. svcd keeps
three things in RAM until the watch window (§7.1 step 7) ends: the new
binary, the old one, and the frozen state. `skip_rehearsal` is refused.

| Fails | svcd |
|---|---|
| before the device moves | thaws the old service. Nothing happened |
| after the device moves, or in the watch window | starts the old binary from its RAM copy with the frozen state, if that state is still true of the device |
| that too, or the state is stale | starts the old binary afresh from its RAM copy, and again every 8 s |

No step reads a binary from the disk, because there may be no disk to read.
When the window ends the new copy becomes the one svcd keeps. What the frozen
state holds, when it goes stale, which device capabilities the manifest
names, and what callers see meanwhile are #7116's to decide.

**Built**: the last row, for a build that fails in its watch window. svcd
starts the old binary afresh from its RAM copy, and again every 8 s. The
rows that hand on a frozen state need the kernel's state of the name
(STORAGE_SERVICE.md 6.2 and 6.7), which svcd does not read: they are #7153's.

## 24. The manifest keys

Every key milestone O adds or gives a default to. The rest are §4.1's, and
`serves` and `kind = "connect"` are #7021's. An unknown key is still a
refusal. "Not user" means a user manifest may not have it (§22.1).

| Key | Type | Default | Section |
|---|---|---|---|
| `kind` | `"service"`, `"oneshot"` | `"service"` | 19.1 |
| `after` | list of names | `[]` | 16.1 |
| `wants` | list of names | `[]` | 16.1 |
| `requires` | list of names | `[]` | 16.1 |
| `start` | `"boot"`, `"demand"` (not user), `"login"` (user only) | `"boot"`; user: `"login"`. Refused beside `[timer]` | 17.1, 18.2, 22.5 |
| `enabled` | bool | `true`; user: `false` | 17.2 |
| `modes` | list of `"shell"`, `"login"`, `"prism"`, `"services"`; not user | all | 17.3 |
| `restart` | as §4.1 | `"on-failure"`; a one-shot: `"never"` | 5.3, 19.1 |
| `health_ms` | integer, 0 to 600000 | 5000; a one-shot: 0, no limit | 15.3, 19.1 |
| `drain_ms` | integer, 1 to 600000; to 5000 with `swap = "overlap"` or `idle_ms` | 2000 | 16.3 |
| `idle_ms` | integer, 0 to 86400000 | 0, never. Needs `start = "demand"` and `control = true`; refused beside `root_critical` | 18.4 |
| `log_kib` | integer, 64 to 65536 | 4096 | 20.3 |
| `console` | bool; `true` in the image's manifests only | `false` | 20.2 |
| `root_critical` | bool; the image's manifests only | `false` | 23.1 |
| `cpu` | `"any"`, `"service"`; `"service"` in the image's manifests only | `"any"` | STORAGE_SERVICE.md 4.1 |
| `[timer] every` | duration | none | 19.2 |
| `[timer] calendar` | `"[days] HH:MM"` | none | 19.2 |
| `[timer] after_boot` | duration | none | 19.2 |
| `[timer] missed` | `"run"`, `"skip"` | `"run"` | 19.3 |
| `[[cap]] kind = "hypervisor"`, `"gpu"`, `"audio"` | user only; `rights = ["use"]` | none | 22.3 |
| `memory_mib` | integer, 16 to the RAM | none, no limit | 26.4 |
| `cpu_weight` | integer, 1 to 1000 | 100 | 26.4 |
| `procs_max` | integer, 1 to `MAX_PROCS` | none, no limit | 26.4 |
| `[env]` | a table of strings; not `PATH` in a user manifest | `{}`; a user service gets a login's (§22.1) | 26.2 |
| `[instance] root` | absolute path; a template only | none | 26.2 |
| `[instance] params`, `path_params` | lists of names; a template only | `[]` | 26.2 |
| `[[cap]] kind = "connect"`, `template` | a template's name without its `@`; goes with `rights = ["instances"]` alone | none | 26.3 |
| `[[cap]] kind = "namespace"`, `path` | absolute path, to 128 bytes | required | 26.2 |
| `[[cap]] kind = "net"` | `rights = ["attach"]`; not user | none | 26.5 |

A `health_ms` of 0 on a service is refused: it would never be ready in time.
A duration is a whole number and one of `s`, `m`, `h`, `d`. A `.state` file
has one key, `enabled`.

## 25. Decisions, and who builds what

Aaron decided these on 2026-12-24 (#7106):

| # | Decided | Section |
|---|---|---|
| D1 | Three dependency kinds: `after`, `wants`, `requires` | 16.1 |
| D2 | A crash does not cascade; dependants reconnect by name | 16.3 |
| D3 | A connect to a service that is starting waits for it | 18.1 |
| D4 | A schedule is a `[timer]` table in the service's manifest | 19.2 |
| D5 | Missed runs run once at the next boot; a timer may opt out | 19.3 |
| D6 | Logs on disk for every service, rotated and bounded | 20 |
| D7 | One svcd | 17.4 |
| D8 | The names stay `svcd` and `svc` | 17.4 |
| D9 | User services, holding a subset of the session's capabilities | 22 |
| D10 | Room for root-critical services such as storage | 23 |

Still open, each written above as recommended:

| # | Question | Recommended | Card |
|---|---|---|---|
| O-D1 | A required service fails for good | Dependants keep running | #7120 |
| O-D2 | A user service outlives the session | The home key stays loaded while it runs | #7121 |
| O-D3 | Who may start a user service before login | Any account | #7122 |
| O-D4 | Elevating on the text console and over ssh | Decided: authd asks for the password on the console; over ssh a key of the elevate list signs through the forwarded agent (§21.4) | #7123 |

| Card | Builds | From sections |
|---|---|---|
| O1 #7107 | the state machine, the dependency kinds, start and stop order | 15, 16 |
| O2 #7108 | the verbs, their rights, the grant word, enabled and disabled | 17.1, 17.2, 21.1-21.3 |
| O3 #7109 | `Ready`, `Ping`, `Drain` on the control page; what `ready` means | 5.1, 5.3, 15.3 |
| O4 #7110 | held names in the kernel, start on connect, idle stop | 18 |
| O5 #7111 | one-shots, timers, missed runs | 19 |
| O6 #7112 | collectors, svcstore, `svc logs`, crash records | 20 |
| O7 #7113 | the shipped manifests: dependencies, `health_ms`, on demand; one boot that plays the milestone. Then one svcd with its boot modes (#7805, #7806), prismd (#7807) and shutdown (#7808) | 4.2, 15.4, 16.3, 17.3, 17.4 |
| O8 #7114 | user services, elevation and installing | 21.4, 21.5, 22 |
| #7116 | the storage service; it adds `root_critical` | 23 |
| H1 #7177 | templates and instances, the `instance` verb and its right, the `net` kind | 26.1-26.3, 26.5 |
| H2 #7178 | a job's memory, CPU and process limits, and the raised tables | 15.4, 26.4 |

Open for milestone H, each in §26 as recommended: H-D1 (#7227) instances of
a signed template, and H-D2 (#7228) the faulting process ends at a memory
limit, not its job. H-D4 (#7230) is the `net` kind's.

Two things several of these lean on are not built. Adoption (§3.2): `JobOpen`
is built, but until svcd adopts with it, init ends `system` and every service
starts afresh, and svcd must end the user services jobs it left too. State
datasets (§9.1): until they are, `/var/lib/svcd` and `/var/log/svc` are
directories of the pool, under the key the pool has.

## 26. Services made at runtime, and limits

Sections 15-25 run the services the image and the users' homes name. A room
host (`indium/docs/ROOM_HOST.md`) needs one service per agent room, made and
removed while the machine runs, by a daemon nobody is at the prompt for.
`tools/test_svcd_boot.sh` makes two instances of a template and takes them
through a reboot.

### 26.1 A template and its instances

**Recommended (H-D1, #7227).** A manifest whose `name` ends in `@` is a
**template**: `/etc/services/room@.toml`. It never runs. An **instance**,
`room@<name>`, is a service made from it at runtime by the `instance` verb
(§26.3), and is then a service in every way sections 15-20 describe: its
states, `svc status room@<name>`, its log, its crash budget, enabled or not.

- **Its manifest is the template's**, with the instance's parameters put
  in (§26.2). svcd reads the template again at each start of an instance,
  as for any manifest (§17.2).
- **It is recorded** in `/var/lib/svcd/instances/<template>@<name>.toml`:
  the parameters, and who made it. Its `.state` file is beside it. At boot
  an enabled instance starts with the boot set; a record whose template is
  gone is logged and not started. Nothing of the record gives a right: it is
  checked against the template at each start, as its request was.
- **Its job** is `system/<template>@<name>`.
- **Only the image's templates.** An installed manifest (§21.5) or a user
  manifest (§22) may not be a template in v1.
- **The name.** `<name>` is 1 to 64 bytes of `[a-z0-9._-]`, not starting
  with `.`. A second instance of a name is `Exist`.
- **What a template may not have**: `serves`, `root_critical` or
  `managed`. No manifest names a template or an instance in `after`, `wants`
  or `requires`.
- **How many.** No instance is made on a machine that has 256 services,
  other instances among them.
- **On a trial boot** (§9.3) an instance is not asked about: the image's
  services are what an image is judged by, and a room that fails is no reason
  to go back to the one before.

Why a template, against a whole manifest sent at runtime or a user service:
ROOM_HOST.md §3. In short, the capability list is the template's, approved
when the image was signed, so making an instance needs no trusted prompt
(O-D4, #7123, is not on this path), and it needs no login.

### 26.2 What an instance may vary

```toml
[instance]
root = "/var/lib/roomd/rooms"     # ${dir} = root/<name>
params = ["adele_url", "model"]   # in args and [env] only
path_params = ["project"]         # also in a [[cap]] path
```

| Placeholder | Is | May appear in |
|---|---|---|
| `${instance}` | the instance's name | `args`, `[env]`, a `[[cap]]` path |
| `${dir}` | `root/<name>`; it must exist, and the creator makes it | `args`, `[env]`, a `[[cap]]` path |
| a `params` name | any UTF-8 string up to 256 bytes, no NUL or newline | `args`, `[env]` |
| a `path_params` name | one path component, `[a-z0-9-]{1,32}` | `args`, `[env]`, a `[[cap]]` path |

A placeholder anywhere else, a parameter the template does not declare, or
one it declares and the request leaves out, is a refusal. A parameter
never changes a `kind`, a right, a key or a path outside the template's
literal text around it, so an instance holds what the template says, at a
path the template fixed. A value is put in once and never read for
placeholders itself. The check is a pure function
(`svc/src/svc_template.ritz`) with a test for each row.

**A namespace may be a part of the tree, in any manifest:** a `path` other
than `/`, of at most 128 bytes. svcd cuts it from its own capability one
directory at a time, so a link that someone who may write in one of those
directories put there leads nowhere outside that directory. Two things
follow from how the kernel keeps them (KERNEL_CONTRACT.md):

- the path is cut from its first directory, which becomes a mount, or from
  `/var/etc` or `/run/etc`, which are mounts of their own; one that lies in
  another mount below those (an account's home, `/etc/authd`) is refused
  `Perm`;
- each path a service was started with is one of the 256 roots the kernel
  keeps for the boot, in use or not.

The request may also set the instance's `memory_mib`, `cpu_weight` and
`procs_max`, each at most the template's.

`[env]` sets the service's environment, in any manifest. A key is
`[A-Za-z_][A-Za-z0-9_]*`. A key named twice, or a value with a NUL, is a
parse error.

### 26.3 The verb and its right

```toml
action = "instance"
template = "room"
op = "create"                    # or "remove"
instance = "ritz-task-7176"
memory_mib = 2048

[params]
adele_url = "wss://adele.lab.amazingland.live"
model = "opus"
project = "ritz"
```

`create` checks the parameters (§26.2), writes the record and answers with
the instance's name, `inactive` and disabled; `svc enable --now
room@<name>` is the next request. In `svc`'s words:

```
svc instance create room@ritz-task-7176 --param model=opus --param project=ritz \
    --memory-mib 2048
svc enable --now room@ritz-task-7176
svc instance remove room@ritz-task-7176
```

`remove` stops it, disables it, ends its
job and deletes the record. svcd never deletes `${dir}`: its creator does.

**The `instances` right** (bit 8, §21.3), with the grant word's high half
naming the template's service number, lets its holder `instance create`
and `remove` on that template, and `view`, `control` and `enable` its
instances, and nothing else. It is granted by a manifest's `connect`
capability on `svcd.admin` with `template = "<name>"`, which `instances`
needs and goes with no other right; the image's `roomd.toml` is the one that
does.

### 26.4 Limits on a job

Three manifest keys, on any service, which svcd puts on the service's job
(`JobSetLimits`, which needs KILL on it) before the program starts, kept
by the kernel and charged to every job above it:

| Key | Charged | At the limit |
|---|---|---|
| `memory_mib` | pages the job's processes hold, at allocation; freed at unmap and exit | the process whose page would pass it is ended, exit 137, `[oom] job <id> at its limit` |
| `cpu_weight` | none: a share | each CPU picks among the jobs with a runnable process in proportion to weight, round robin within a job; time the hypervisor took from the CPU counts against no job; a process that arrives behind a job just picked gets the CPU once that job has run its share, not at the next tick (SMP_USER.md §4) |
| `procs_max` | the job's live processes | `Spawn` returns `Again` |

**Decided (H-D2): the faulting process ends, not its job.** An
agent's build that runs out of memory recovers by building with fewer
jobs; ending the room would lose its session. When the process ended is the
service's first, svcd counts a crash with reason `memory` (§5.3). Either
way the job's limit keeps it from any other job's memory.

A page is charged when a demand fault gives it a frame, and that fault is
the one a limit refuses; the kernel's own maps for a process (its program at
spawn) are charged and never refused, so its next fault past the limit
ends it. A syscall's touch of a user buffer past the limit fails the
syscall `NoMem` and ends the process at its return to user.

`/sys/job/<id>/` gives `mem_bytes`, `mem_max`, `cpu_ns`, `procs` and
`oom_kills`. `svc status SERVICE` gives them as keys of its TOML body, with
how the last run ended (`last_exit = 137` and `last_exit_reason = "memory"`
for a run ended at the limit: exit 137 and a kill counted on its job) and the
last limit hit (`last_limit`)
(`tools/test_job_limits_boot.sh`).

### 26.5 The `net` kind

`NetAttach` requires the NETWORK capability with CONNECT, and refuses a
process without it `Perm` before it says anything of the network service. A
manifest grants it with `kind = "net"`, whose rights are `attach`, and
`derive` for a service that hands copies on. It is a kind apart from
`network`, which captures packets.

Init holds it. What init starts inherits it, the console included, as it does
the resolver; svcd starts with exact capabilities and is seeded it. authd and
sshd give each session a copy, and a Prism session each of its apps. So every
session reaches the network, and a system service only when its manifest says
so. A user manifest can't ask for it in v1.

A room holds it and reaches any host in v1 (H-D4, #7230); narrowing it to
names is a later card.

## 27. Events

Some news is for more than one service: this machine is about to be taken
away, a service has failed for good. An **event** is a named fact that one
service posts to svcd and others hear from it. The first user is the EC2
metadata watcher (`indium/docs/EC2_METADATA.md`), which learns that a Spot
instance is being reclaimed two minutes before it is.

None of this is built. E2 (#7323) and E3 (#7324) build it, in release 1.1.
Three points are Aaron's to decide and are written here as recommended:

| # | Question | Recommended | Card |
|---|---|---|---|
| E-D1 | Is an event kept, or only delivered to who is listening? | Kept: its newest value, until it is cleared | #7319 |
| E-D2 | May an event start a service? | Only a one-shot whose own manifest says so | #7320 |
| E-D3 | Milestone O and 1.0, or 1.1? | 1.1: nothing in 1.0 hears one | #7321 |

### 27.1 What an event is

| Part | What it is | Who sets it |
|---|---|---|
| name | `machine.reclaim`: `[a-z0-9-]` words joined by dots, at most 48 bytes | the manifests |
| set or clear | whether it is true now | the poster |
| payload | TOML `key = value` lines, at most 512 bytes; may be empty | the poster |
| deadline | optional: when the thing happens. The poster says how many ms from now, and svcd keeps it on the boot clock, so no two wall clocks have to agree | the poster |
| poster | the service's name | svcd, from the poster's capability (§27.2) |
| when | the wall-clock time and the time since boot | svcd |
| number | counts this event's changes since boot | svcd |

**Recommended (E-D1, #7319): events are kept.** svcd holds the newest value
of each until its poster clears it or the machine reboots. A service that
starts, restarts or is swapped after the post is told what is set before it
is told anything new, so "is a reclaim pending?" always has an answer.

Kept means the newest value, not a history. A hearer that was busy through
three changes is sent the third, and the number tells it that it missed two.
Something that happened and is over ("a scrub finished") is the same thing
with nobody to clear it: the last one stays readable.

The store is `/run/svcd/events`, written before a change is delivered. A
restarted svcd reads it back. A poster's exit clears nothing: a watcher that
crashed has not saved the machine. A poster therefore posts the present
state of each of its events when it starts, clears included.

### 27.2 Who may post, and who may hear

Two manifest keys, each a list of event names:

```toml
posts = ["machine.reclaim", "machine.at-risk"]    # in ec2d.toml
hears = ["machine.reclaim"]                       # in roomd.toml
```

- **One poster to a name.** When two manifests post one name, neither
  service starts and the log names both. An installed manifest (§21.5) that
  posts a name the image already has is refused at the install.
- **`machine.` names are posted by the image's manifests only.** svcd stops
  the machine's services on one of them (§27.6), so posting it is authority
  over the machine.
- **`svcd.` names are svcd's own.** No manifest may post one.
- **Hearing is granted too.** A payload is no place for a secret: every
  hearer can read it.
- **User manifests have neither key** in v1, and a template may have `hears`.
- A name in `hears` that nothing posts is logged and ignored, as in `wants`.

**Events ride the service registry (§6, #7021), not the control page.** svcd
serves a second name, `svcd.events`. `posts`, `hears` and `start_on` seed the
service one CONNECT capability on it, whose grant word is the service's
number (§21.3). svcd reads the number the kernel stamped, finds that
service's manifest, and answers only for the names in it. The request never
says who is asking, so a service can't post another's event or claim to be
another.

| Instead | Why not |
|---|---|
| the control page (§5.1) | it is one request at a time, asked by svcd and answered by the service. A post goes the other way, and could not go at all while a `Ping` or a swap is unanswered. Its users would all need `control = true` |
| `svcd.admin` (§21) | the kernel takes the first capability a process holds for a name, and `roomd` already holds one there for its rooms |
| a registry name for each event | the kernel has 64 names a boot, and a poster would have to serve every hearer itself |

### 27.3 The exchange

Each message is one IPC message, TOML as on `svcd.admin`.

| From | Message | Answer |
|---|---|---|
| poster | `post` with the name, the payload and `within_ms` | `passed`, or `refused` and why |
| poster | `clear` with the name | the same |
| hearer | `hear` | every event in its `hears` that is set, one at a time, then `current`, then each change as it comes |
| hearer | `got` | the next one it is owed |

svcd sends a hearer one event and nothing more until it says `got`. It keeps
one bit for each event a hearer is owed, not a queue, so a hearer that stops
reading costs svcd nothing and delays nobody else. `current` tells a hearer
that it has the whole picture and can act on what is absent.

A post equal to what is already kept changes nothing and is not delivered.
Of several changes to one event within a second, the first goes out at once
and the last at the end of that second.

`ritzlib.events` has `post`, `clear` and a `Hearing` that waits in the
caller's wait set beside its other channels. It reconnects as §7.2 says and
sends `hear` again, which brings the present state with it.

### 27.4 When the hearer isn't there

| The hearer | What happens |
|---|---|
| is slow | it gets the newest value when it next says `got` |
| is hung | the same. A missed `Ping` finds it (§5.3); an event never does |
| is restarting or being swapped | it hears what is set when it connects |
| is on demand and not running | nothing. It hears what is set if a connect starts it |
| is stopped, disabled or `failed` | nothing. An event does not undo `svc stop` |
| svcd itself restarted | each service reconnects, and svcd still has the store |

svcd does not wait for a hearer, and no post fails because of one.

**Recommended (E-D2, #7320): an event starts only a one-shot that asks for
it** (§27.5). A connect starts an on-demand service because a client is
waiting for an answer. Nobody waits on an event, and the events that matter
most come when the machine is trying to stop services.

### 27.5 What a manifest can have svcd do

| Key | On | svcd |
|---|---|---|
| `start_on = [names]` | a one-shot (§19.1) without a `[timer]` | runs it when one of these is set. It does not run at boot, nor on a change to an event already set. A run still going is not doubled, as for a timer |
| `stop_on = [names]` | a service that is not root-critical | stops it when one of these is set, after what requires it (§16.3), with its own `drain_ms`. It stays stopped while one is set, then starts again if it was running |

svcd records which number of an event it last ran a job for, so a restarted
svcd does not run it twice. The job may read the event that started it; that
needs no `hears`.

`stop_on` is for a service that needs longer to finish than a shutdown
gives. Shutdown has 10 s for everything; a database with `drain_ms = 45000`
and `stop_on = ["machine.reclaim"]` gets its 45.

`svc start` on a service that `stop_on` holds is refused, naming the event.

### 27.6 What svcd does by itself

**It acts on one event, `machine.reclaim`:** something outside will take the
machine at the deadline.

1. At once: svcstore syncs the pool (§20.3). The notice may be late or the
   deadline early, and this makes everything up to now safe.
2. Hearers, `start_on` jobs and `stop_on` stops use the time until 30 s
   before the deadline.
3. 30 s before it, or now if less is left: the shutdown of §16.3, at most
   10 s.
4. init syncs once more, says so on the console, and **parks. It does not
   power off.** To EC2 a power-off from inside is the user stopping the
   instance, which changes what is billed and whether EC2 starts it again
   (EC2_METADATA.md). Whoever announced the reclaim does the rest.
5. If the machine is still there five minutes after the deadline, init
   reboots, and it comes back in service.

With no deadline, step 3 begins at once. A clear before step 3 calls it off.
From step 3 on nothing does, because half the services are down.

`machine.reclaim` is the only event with a meaning built into svcd. A
service that wants the machine stopped for a reason of its own posts nothing:
it needs POWER, or an operator's `poweroff`.

**It posts two:**

| Event | Set while | Payload |
|---|---|---|
| `svcd.failed` | any service is `failed` (§15.1) | their names, as many as fit, and how many there are |
| `svcd.stopping` | shutdown has begun | why: `poweroff`, `reboot` or `reclaim` |

A finished swap is not one. Whoever asked for it has the verdict, the log has
the line, and nobody else has a use for it yet.

`svc events` (the `view` right) prints each event that is set: name, payload,
poster, age, time left, and the hearers that have not said `got`. A poster
that is `failed` is marked, since what it posted may be out of date.

### 27.7 What it is not

- **Not a message queue.** Values are replaced, not queued. Two services with
  something to say to each other use a channel, by name (§6).
- **Not a log.** There is no history; each change is one `[svcd]` line.
- **Not for apps.** Only services with a manifest in the system set have it.
- **Not a way to give orders.** An event says what is so. What to do about it
  is in the hearer's code or manifest.

| Bound | Value | Past it |
|---|---|---|
| events declared by all manifests | 64 | the service that declares the 65th does not start |
| names in each of `posts`, `hears`, `start_on`, `stop_on` | 8 | a parse error |
| payload | 512 bytes | the post is refused |
| kept in all | 64 × 512 bytes, 32 KiB | |
| deliveries of one event to one hearer | 2 a second | changes merge (§27.3) |
| hearers | one connection a service | the older one is closed |

### 27.8 Threats

| Threat | Defence | What is left |
|---|---|---|
| A service posts "the machine is being reclaimed" to stop everything | only the manifest that `posts` it can, and only an image manifest may | a bug in `ec2d`, which is why it holds nothing else |
| A poster floods | changes merge; an equal post is dropped | svcd still reads each message: one a connection at each wake |
| A hearer never reads | one unread message, then a bit for each event | it learns late |
| A payload carries terminal controls | `svc` prints them as `?` (§20.4) | |
| A secret in a payload | none is put there: EC2 credentials are never an event | review |

### 27.9 Other posters

Listed so the names have a home. None is designed here:

- `machine.power-button`, `machine.lid`: ACPI. The kernel handles no ACPI
  events today, only the power-off.
- `machine.battery-low`: ACPI too.
- `net.link`: up or down, from netd.
- `storage.degraded`: a pool that lost a disk or found damage, from Goliath.
