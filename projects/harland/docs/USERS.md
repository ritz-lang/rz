# Users, sessions and capabilities on Harland

Harland needs users, and it isn't clear what the capability, session and
process model is today. Part 1 records what exists on main (215d22a).
Part 2 proposes the model. Part 3 lists the decisions. Build cards wait on
part 3.

Related: `KERNEL_CONTRACT.md` (capability gating), `prism/docs/ARCHITECTURE_V2.md`
(login hand-off), `larb/CAPABILITY_SPEC.md` (LARB-0012 draft),
`design/NAMESPACE_AND_STORAGE.md`, `goliath/docs/GOLIATH2_PROPOSAL.md` §7.4,
`FULL_DISK_ENCRYPTION.md`, and #5896 (trusted prompt and escalation).

## Part 1: what exists today

### Capabilities

- Each process has one table of 64 entries `{type, rights, object, generation}`
  (`kernel/src/cap/types.ritz`, `cap/table.ritz`). A handle is an index plus a
  generation, so a stale handle fails.
- Types: CHANNEL, NAMESPACE, RESOLVER, SHM, DISPLAY, INPUT, POWER, CLOCK,
  BLOCK, SERVICE and device types (IRQ, MMIO). PROCESS, FILE, MEMORY and
  IOPORT are defined and never used. Rights SPAWN and KILL are never checked.
- Init starts with POWER, DISPLAY, CHANNEL, NAMESPACE, RESOLVER (all rights),
  NETWORK and INPUT.
- Every spawned child inherits CHANNEL (the ambient entry), NAMESPACE,
  RESOLVER and NETWORK with the parent's rights. Since #5550 a parent can seed up to 8
  more handles at spawn; it can't spawn a child with fewer than the ambient
  ones.
- `CapGrant` copies an entry, with narrowed rights, into **any** live pid's
  table. The caller needs no authority over the target.
- `CapRevoke` drops only the caller's own copy. It does not cascade, so a
  grantor can't take back what it gave, despite `KERNEL_CONTRACT.md` saying
  revoke cascades.
- Capabilities can't travel in an IPC message (`MSG_FLAG_CAPS_FOLLOW` is
  defined, not implemented). The kernel stamps the sender pid on every
  message, and Prism uses that pid as identity.

What a capability gates: the file syscalls (any NAMESPACE entry, one global
tree), `fb_map` (DISPLAY), input (INPUT), poweroff (POWER), clock set
(CLOCK), attaching to the network (NETWORK), block keys (BLOCK), channel send/receive (per endpoint).

What is still ambient: **spawn** (any binary, by anyone), the whole
filesystem (NAMESPACE is inherited from init with all rights), `tty_setfg`
on any pid, `sysfs_register` of any `/sys` prefix, and `CapGrant` into any
process. Kill is limited to one's own children.

### Process identity

`Proc` (`kernel/src/proc/table.ritz`) has pid, parent, state, name, cwd and
CPU fields. There is no uid, gid, session id or credential. `stat` reports
uid and gid 0 for every file. Modes are stored (kfs, Goliath 2) and never
enforced; Goliath 2's decision 7 is "capabilities only".

### Sessions and login

- The kernel's only "session" is the tty: `tty_attach` claims console input
  and `tty_setfg` names a foreground pid.
- Prism's session is prism-session's list of children. The kernel doesn't
  know it exists.
- Login: the greeter sends a password with no username. `prism/src/auth/account.ritz`
  compares it, in constant time, to the built-in `harland`. There is no
  account store and no hashing (Argon2id exists in cryptosec, used only by
  FDE).
- v2 (`mode=prism-v2`): init starts prismd (granted DISPLAY and INPUT) and
  prism-session (no extra caps). prism-session spawns the greeter, checks
  the password, waits for the greeter to exit, then spawns the session's
  apps. The greeter and the session get **the same kernel authority**: the
  ambient three plus a display connection. The difference is only which
  channels they are handed.
- v1 (`mode=prism`, what `make prism` boots): one process checks the
  password and runs the terminals itself.
- Logout is "the last session child exited". There is no logout command,
  no lock screen and no session-control channel.
- Console modes start rzsh with no login.

## Part 2: the proposed model

Four rules:

1. **Capabilities are the only authority.** No check anywhere asks "which
   user is this?". There is no root, no setuid and no enforced mode bit.
2. **The kernel knows containment, not people.** It gains one generic
   object, the *job*: a nested group of processes that a capability can
   spawn into and end as a whole. It never learns what a user is.
3. **Identity lives in userspace.** `authd` owns the accounts and records
   which job belongs to which user. To ask "whose is pid 42?", you ask the
   kernel for pid 42's job, then ask authd whose job that is.
4. **A session is a userspace process.** Each login gets one session
   process, which holds the login's job and its capabilities. Prism draws
   windows; it doesn't own sessions.

There is one authority system (capabilities) and one containment primitive
(jobs). Nothing has to be kept in step with anything else.

### Jobs (kernel)

- Every process belongs to exactly one job. A child is born into its
  parent's job unless the spawner names another job it holds a capability
  for. A process can never leave its job.
- Jobs nest. The root job belongs to init.
- A JOB capability carries these rights:

  | Right | What it allows |
  |---|---|
  | CREATE | make a child job |
  | SPAWN | start a process inside the job |
  | KILL | end every process in the job and its child jobs, and wait for them |
  | GRANT | `CapGrant` into a process of the job |
  | INSPECT | list the job's processes |
  | TRACE | read the syscall events of a process in the job or its child jobs ([TRACING.md](TRACING.md)) |

  JOB replaces the unused PROCESS type.
- When a job ends, every capability its processes held is gone, so a
  session's grants die with the session.
- `/sys/proc/<pid>/job` exposes a process's job id, which nobody can forge.

Jobs aren't only for logins. Each system service can run in its own job,
which gives restart-with-helpers for free; a browser tab or a test harness
can be a job; and Prism can tell which job a window's client belongs to.

### Users (authd)

- `authd` owns the account store: name, account id (u32, stable, never
  reused), display name, Argon2id password hash, home path, the login
  bundle (which capabilities a session of this user gets), whether anybody
  knows the password, and how the home is kept.
- An account made for an ssh key alone (`setup=ec2`) has a random password
  nobody knows. Its home is a plain directory, never a dataset under a key,
  and stays one after its user gives it a first password over ssh: new keys
  are made then, as nobody can open the old ones, but sshd has to read
  `~/.ssh/authorized_keys` while nobody is logged in.
- The store lives at `/var/lib/authd/`; until the first save, the image's
  accounts in `/etc/authd/` stand in for it (PERSISTENT_TREE.md section 9).
  No session reaches either. authd, sshd, init and svcd hold the whole tree,
  and so can.
- authd holds JOB CREATE on a `users` job under root. It is the only way a
  password becomes a session.
- authd answers "which user owns these jobs?" for `ps`, dash and Prism.
- There is no root account. Processes started before any login (init,
  drivers, netd, prismd) belong to system jobs and have no user. An admin
  is a user whose bundle includes POWER and CLOCK. Packet capture comes
  with `--admin`. HYPERVISOR (making virtual machines, which `linux` needs)
  is a grant of its own, which an administrator has only when given it.
  First-boot setup gives it to one account, the first, when that account has
  a password. Accounts added later need `adduser --hypervisor` or `grant
  --hypervisor`, and so does the EC2 key account.
  Anything more goes through #5896's trusted prompt, as a capability that is
  limited in scope and expires.

### What an account's sessions may do

Beyond what every session holds, a session holds what its account's bundle
grants, and that is the same however its user logged in:

| Grant | adduser and grant | The session holds | What it is for |
|---|---|---|---|
| `power` | `--power`, `--admin` | POWER, EXECUTE | power off, reboot |
| `clock` | `--admin` | CLOCK, WRITE | set the wall clock |
| `hypervisor` | `--hypervisor` | HYPERVISOR, CREATE | virtual machines: `linux`, `lx` |
| `capture` | `--capture`, `--admin` | SERVICE on netd, INSPECT | capture the network's packets ([`TRACING.md`](TRACING.md) §6) |

Each is held with GRANT and INHERIT too. One function maps the bundle to
these, `session_caps` in [`lib/session_grants.ritz`](../../authd/lib/session_grants.ritz),
and what starts a login's session gives them with `seed_session_caps` from
the same module: authd for the console and Prism, sshd for ssh. Neither
decides for itself what an account may do. So once the first account's user
adds an ssh key, whoever holds that key can make virtual machines too. The
console no login starts (`mode=shell`) is given what an administrator's login
would be.

The kind of session decides only how a program reaches a grant:

- **Console and ssh:** everything the shell starts inherits it.
- **Prism:** the session holds it and starts each app with exact
  capabilities, among them the grants the app's registry entry lists in
  `caps` (prism `broker/app_caps.ritz`). The terminal lists them all, and what
  is typed in it inherits them as on the console. An app that lists none
  has none, and a command line it asks the session to run in a terminal
  (`run LINE`) has none either: such a line holds only the grants the app
  lists itself. A line typed into the desktop's launcher holds the
  terminal's.

A session's copies are narrowed from ones init lends authd and sshd through
the svcd each runs under, and are revoked when it ends. A changed bundle counts from the account's next login.

### The session process

One per login, spawned by authd into a fresh job under `users`. It holds:

- its job (SPAWN, KILL, GRANT, INSPECT, TRACE, and DERIVE to narrow a copy
  for each Prism app). A login over ssh has a job of its own too, under
  `remote`, made by sshd, and holds SPAWN and GRANT alone on it. What either
  leaves running ends with its job,
- the user's bundle, including a NAMESPACE narrowed to that user's view
  (read-only `/bin`, `/share`, `/etc`; read-write `/home/<user>` and `/tmp`),
- a control channel to authd (for unlock and escalation) and one to prismd
  (for lock).

It starts the login's first programs (the window manager and the desktop
in Prism; rzsh on a text console), launches programs that its apps ask for,
and handles logout and lock. All of them start in the user's home, which the
session enters first; when it can't, it says why and they start in `/`
(`authd/lib/start_dir.ritz`, the rule sshd's logins follow too).


- **Logout:** kill the job, then exit. prismd survives and the greeter
  returns.
- **Lock:** ask prismd to lock. prismd already holds the only INPUT
  capability, so it simply stops routing input to the session's windows and
  shows the trusted prompt. Unlock sends the password to authd. The kernel
  is not involved. In Prism the session sends `Lock` on its grant line;
  prism-session tells prismd (`Lock` on the broker channel), starts
  prism-prompt on the secure layer, and passes each password to authd as
  `Unlock` on the seat line. authd checks it against the account whose login
  made the job, as a login's is, and opens no keys: the session's stay
  loaded. Only its `Accepted` unlocks (`prism/src/broker/lock.ritz`).

The same session program serves Prism and the text console. Today's
prism-session splits into the greeter (an ordinary Prism client) and this
session process.

### Login

1. The greeter holds only a display connection and CONNECT on `authd`,
   authd's login name. It sends a username and password.
2. authd checks the Argon2id hash. It answers `Rejected` after a fixed
   delay, and rate-limits failures per user.
3. On success, authd creates the job, spawns the session process into it
   with **exactly** the bundle (exact-caps spawn), and tells the greeter
   `Accepted`. The greeter exits.

On the text console, init runs a `login` program in place of rzsh, and it
uses the same flow. There authd serves `authd.elevate` too, where `sudo` asks
for a system service, and authd asks for the password on the console
(prism `docs/ELEVATION.md` §4.4). It serves `authd.password` to sshd on every
machine, for an account's first password (§6.1 there).

On a display, the seat is prism-session (`authd/lib/seat.ritz`). authd
serves the seat's name, `authd.seat`, beside `authd` (and `authd.account`,
where a session's programs may change their account's personal phrase); init gives
prism-session CONNECT on each (it grants the greeter the first), and authd,
through the svcd it runs under, GRANT on prism-session's job. prism-session's connection to `authd.seat` is
the seat line, made again when authd restarts. With each session it starts, authd grants
prism-session GRANT on the session's job and one end of a grant line whose
other end the session holds; the session asks there for each of its
processes' display connections, and prism-session makes one only for a pid
the kernel says is in that job. The processes below those ask on the
session's line, a channel they inherit (prism `broker/line`), under the same
check. prism-session passes prismd GRANT on the
job too, for the surface buffers prismd hands those processes. Every capability a session or the seat
holds for it is a copy of one authd keeps, and revoke cascades, so authd
revokes them all once the job has ended and tells the seat, which shows the
greeter again.

### Kernel prerequisites

These close today's ambient holes, and the model doesn't hold without them:

- **Spawn is gated:** it needs SPAWN on a job, plus a NAMESPACE entry whose
  subtree holds the binary.
- **Exact-caps spawn:** a flag that skips ambient inheritance, so the child
  gets only its seeds.
- **CapGrant needs authority over the target:** JOB GRANT on the target's
  job. One exception: the network service may give a process that holds
  INSPECT on it a READ-only handle to shared memory, the ring of a packet
  capture (`TRACING.md` §6). The process's INSPECT is its consent. Its
  holders are init, authd, svcd and sshd, which pass it on, the sessions of
  accounts granted `capture`, and a service whose manifest asks for it.

A process that is not spawned exact-caps inherits SPAWN and GRANT on its
own job, as far as its parent holds them there, so ordinary programs keep
starting helpers and granting to them. It inherits TRACE there too when the
parent's is a session's copy, INHERIT without SEED. KILL, CREATE and INSPECT
are only ever passed explicitly.
- **Narrowed NAMESPACE:** a NAMESPACE entry names a subtree root plus
  rights, and lookups can't leave it. This is the kernel side of Goliath 2's
  per-directory capabilities (#5624) and should share its shape.

The narrowed NAMESPACE (U5) is `NsNarrow`: a subdirectory of the source's
subtree, a subset of its rights. Every path syscall checks the resolved
path (`..` folded, links followed) against the caller's NAMESPACE entries,
and needs one entry that reaches it with every right the call needs. A root
narrowed from the whole tree is a mount, and a narrower capability above it
does not reach into it: a read-only `/etc` does not reach `/etc/authd` or
`/etc/skel` once authd's `session_view` has narrowed the tree to each, as it
does first.
authd's `session_view` (`authd/lib/view.ritz`) makes the seventeen mounts a
session is spawned with, exact-caps: `/bin`, `/etc` and `/share` read-only,
with `/run/etc` and `/var/etc`, the overrides of `/etc`; `/dev` (a
terminal's pty) and the home read-write; `/sys/boot` read-only, for
`uname`; `/sys/proc` read-only, so `ps` and `dash` list every process,
whoever's it is; `/sys/cpu`, `/sys/mem`, `/sys/net/links`, `/sys/net/procs`
and `/sys/pool` read-only, the counters `dash` draws; `/sys/vm` read-only,
which says whether `lx` can run here; and `/lib` and `/src` read-only,
which `rz build` reads with `/sys/cpu/count`. Of `/sys/net` a session gets
those two files alone, not the machine's addresses, neighbours
or sockets. The machine's `/tmp` is not among them: a login's `TMPDIR` is
`~/.cache/tmp/<job>`, under its user's key. sshd loads no key, so the home
may be locked, and its sessions get `/tmp` read-write as well. The seventeen
mounts, the owner record's and the fourteen other capabilities a display
session can hold are all 32 of a spawn's seeds.

The owner record is an eighteenth mount, `/run/authd/owners/<id>`,
read-only: one line with the account's id, name, display name and home
(`authd/lib/session_owner.ritz`). authd or sshd writes it at the login. It
is how a program such as `linux` learns whose session it is in, with no
channel to authd and no view of the store.

The directories above the mounts (`/`, `/home`, `/sys`, `/sys/net`, `/run`,
`/run/authd/owners`, `/var`) are *passages*
(`cap_ns_view`): a session can stat, list and enter one, and sees in it only
the names that lead to its mounts and exist. The names come from its own
capabilities, never from the real directory, and a passage carries no right
to write, create or delete.
- **Revoke:** ending a job covers the session case. A general cascading
  revoke, for grants to processes outside the job, can come later.

IPC capability transfer is not needed for this model; the stdin-pipe
hand-off (#5663) keeps working.

### Files

Files have no owner field and no enforced modes (Goliath 2's decision 7).
An owner field protects nothing: whoever takes the disk out reads it in
another machine. Two things protect a file instead:

- **On a running machine, capabilities:** only Aaron's sessions hold a
  NAMESPACE that reaches `/home/aaron`.
- **On a disk taken out of the machine, keys:** `/home/aaron` is a dataset
  encrypted under Aaron's key (see Keys below).

A file belongs to the dataset it lives in. `stat` keeps reporting uid and
gid 0 for POSIX tools.

## Part 2b: keys

### One layer, one key per owner

Goliath 2 already encrypts per dataset (GOLIATH2_PROPOSAL.md §6.16), and
every Ref already carries the key index that encrypted its block. On a
Goliath 2 pool that is the only encryption layer: there is no
block-device layer below it, so every block is encrypted exactly once,
under the key of whoever owns it.

| What | Encrypted with | Unlocked when |
|---|---|---|
| Pool metadata: the dataset directory, allocation maps, root pointers | machine key | at boot |
| The system dataset: `/bin`, `/share`, `/etc`, services | machine key | at boot |
| `/home/<user>` | that user's key | the user logs in |
| A shared dataset | its own key, one wrapped copy per member | any member logs in |

Someone holding the disk sees ciphertext everywhere, as with whole-disk
encryption. Three things come on top:

1. **A logged-out user stays encrypted on a running machine.** Logout
   unloads and wipes the user's key, so not even a compromised kernel
   can read that user's files afterwards. A user who has a service of their
   own running gives that up while it runs: the key goes when their last
   service ends (SUPERVISOR.md §22.4).
2. **Unattended boot.** With the machine key sealed in a TPM, the machine
   reboots with nobody at the keyboard, and every home stays locked until
   its user logs in. The first boot of a changed system asks for the
   passphrase once.
3. **A password change is cheap.** A user's keys are stored wrapped by a
   key derived from the password (Argon2id), so a new password re-wraps
   them and re-encrypts no data. The recovery code (#5783) wraps them too.

The cryptography is all in `cryptosec`: ChaCha20-Poly1305, Argon2id,
HKDF-SHA256, X25519 and Ed25519.

### The machine key

Chosen at install: a **boot passphrase** or a **TPM** seal. Either can be
added later, and the passphrase slot stays as the TPM's fallback. The TPM is
turned on with `goliath2 tpm on`
([`FULL_DISK_ENCRYPTION.md`](FULL_DISK_ENCRYPTION.md), "Unlock by TPM"). The
unlock client and keyslot code are FDE's (E2, E3): they wrap the machine
key instead of a block-device key.

The keyslots are in the pool's own labels, in the clear
([`GOLIATH2_FORMAT.md`](../../goliath/docs/GOLIATH2_FORMAT.md) section 12.1):
slot 0 for the passphrase and slot 1 for a recovery code, made with the pool
and shown once. At boot the kernel finds a sealed pool by its labels and
waits; the unlock client asks for the passphrase or the recovery code before
prismd starts and installs the machine key with `BlockKeyInstall`; the
kernel mounts the pool with it (`kernel/src/fs/sealed_pool.ritz`). Three
wrong passphrases halt the boot. The kernel keeps the key while the pool is
mounted, to open it again after a failed commit, and wipes it with every key
derived from it as the machine ends. The root pool (`root=`) is not sealed.

Pool metadata is encrypted, so scrub, check and repair now need the
machine key. They never need a user key: a user dataset's Refs hash its
ciphertext, so its blocks can be checked and repaired while it is locked.

### Per-user keys

`authd` holds, per account:

- an **X25519 key pair**: the public half is published, and the private
  half is stored wrapped;
- the **home dataset's master key**, wrapped.

Both are wrapped by a key derived from the password, and again by the
recovery code. At login, the session process gets the unwrapped home key
from `authd` and hands it to Goliath, which loads it into the dataset. At
logout the session ends its job, then the key is unloaded and wiped, and
cached plaintext for the dataset is dropped. Lock keeps the key loaded,
because the session's processes are still running.

The kernel's part: `HomeKeyLoad` opens `/home/<user>` as a dataset of the
storage pool, making it and moving the plain directory in the first time,
and the end of the key's last job locks it (PERSISTENT_TREE.md section 8).

### Sharing

A shared dataset has its own random master key, stored once per member,
sealed to that member's public key.

- **Adding a member** needs only their public key, so Aaron can share
  with Jimmy while Jimmy is logged out.
- **At login**, the session opens the member's copy with the user's
  private key and mounts the dataset into the session's namespace.
- **Removing a member** deletes their copy and rotates the dataset's key:
  new writes use the new key, and old blocks are re-encrypted in the
  background. A removed member may already hold the old key or copies of
  the files; no system can take back what was already read.
- **A drop box** is a dataset whose writers hold only the public key: mail
  or a background job can add to Jimmy's inbox while he is logged out, and
  only Jimmy can read it.

### Namespaces are plain mounts

A process sees a set of mounts, each dataset at its own path: the system
dataset at `/`, `/home/aaron`, `/home/shared/<name>`. There are no union
overlays, so there are no deletion markers and no copy-up on rename.
Capabilities decide which mounts a process can *see* (U5); keys decide
whether the blocks can be *read* at all. Both are needed: Aaron's key
can't keep an app in Aaron's session away from `~/.ssh`, and a narrowed
NAMESPACE can.

### What keys don't cover

- **The kernel holds every loaded key.** The filesystem runs in the
  kernel, so a compromised kernel reads every logged-in user's files.
- **Copies outside the home dataset** leak data: `/tmp`, caches,
  thumbnails, search indexes and swap. A login's `TMPDIR` and `~/.cache` are
  in its home's dataset, under the user's key. Swap, when it exists, uses a key
  thrown away at shutdown.

### FDE

The FDE epic (#5592) keeps its block layer for Goliath 1 and for volumes
that aren't Goliath. A Goliath 2 pool never sits on it. Its unlock client
and keyslots serve the machine key.

### Updating services while running

1. **A signed update** (Ed25519) is written into a clone of the system
   dataset, never over the running one. It is under the machine key, so
   no user key is involved.
2. **A supervisor** runs each service in its own job, from a capability
   manifest that lists what the service may hold: authd gets the tree it
   narrows into each session's view and the right to create user jobs; netd gets the network
   card.
3. **A swap** starts the new binary from the new snapshot in a fresh job
   with the same manifest. It registers under the same name, callers
   reconnect, and the old job is ended. Rollback is the same swap with
   the old snapshot.
   - authd swaps cleanly: its state is on disk, and open sessions depend
     on their jobs and keys, not on the authd process.
   - netd drops open connections until it can hand its state over.
   - The kernel still needs a reboot, which TPM unlock makes unattended.
4. **Who may update:** an updater service holding write access to the
   system dataset and the right to swap services. A user starts it
   through the trusted prompt (#5896). There is no root.

## Part 3: decisions

| # | Question | Status |
|---|---|---|
| U-D1 | Where does user identity live? | **Decided:** in userspace (authd). The kernel knows jobs, not users |
| U-D2 | Is there a root user? | **Decided:** no. With no kernel uid, there's nothing for root to be. Admin is a bundle plus #5896 |
| U-D3 | Where do accounts live? | Default: authd, Argon2id hashes and wrapped keys in `/var/lib/authd/`, reachable only by authd |
| U-D4 | What is a session? | **Decided:** a userspace session process per login, holding a kernel job. Prism only draws |
| U-D5 | Per-user filesystem view at login? | **Decided:** yes, a narrowed NAMESPACE over plain mounts |
| U-D6 | File modes and owners? | **Decided:** neither. An owner protects nothing against a removed disk; keys do |
| U-D7 | Order of work | Default: U1 jobs, then U2 authd, then U3 session and login, then U4 and U5 to close the holes, then U6 lock |
| U-D8 | Does authd spawn sessions itself, or hand off to a separate launcher? | Default: authd, for now. It is already in the trusted base, and splitting it later is cheap |
| U-D9 | Names | Default: "job" for the kernel object, `session` for the per-login process |
| U-D10 | Encryption on Goliath 2 | **Decided:** one layer, a key per dataset: machine key for pool metadata and system, a user key per home. FDE's block layer only for Goliath 1 and non-Goliath volumes |
| U-D11 | Machine key | **Decided:** chosen at install, boot passphrase or TPM |
| U-D12 | Sharing | **Decided:** a dataset key sealed to each member's X25519 public key; removing a member rotates the key |
| U-D13 | Composing namespaces | **Decided:** plain mounts, no union overlays |

The defaults stand unless Aaron overrules them; each is cheap to change.

## Stages

| Stage | What | Label |
|---|---|---|
| U1 | Kernel: jobs, the JOB capability, spawn-into-job, job kill, `/sys/proc/<pid>/job` | heavy |
| U2 | `authd`: account store, Argon2id, `adduser`/`passwd`, the job-to-user query; tested on the host | code |
| U3 | The session process and login: greeter to authd to job and session; logout; text-mode `login` | heavy |
| U4 | Kernel: gated spawn, exact-caps spawn, CapGrant needs JOB GRANT | heavy |
| U5 | Kernel: narrowed NAMESPACE, and the per-user view at login | heavy |
| U6 | Lock: prismd routes input only to the trusted prompt (#5896); unlock through authd | heavy |

The dash user column needs U1 and U2.

### Keys (K)

| Stage | What | Label |
|---|---|---|
| K0 | Amend GOLIATH2_PROPOSAL §6.16 and the format doc for one layer: machine-key pool metadata, wrapped member keys, key rotation | code |
| K1 | `authd` key material: X25519 pair and home key, wrapped by password and recovery code; re-wrap on password change | code |
| K2 | Goliath: pool metadata and the system dataset under the machine key; check and scrub need it, never a user key | code |
| K3 | Goliath: load and unload a dataset key; a locked dataset stays mounted but unreadable; unload drops cached plaintext | code |
| K4 | Login unlocks and mounts the home dataset; logout wipes it; per-user `/tmp` and caches | heavy |
| K5 | Shared datasets: create, add by public key, remove with rotation, drop box | code |
| K6 | Machine-key unlock at boot: passphrase through FDE's unlock client | heavy |
| K7 | TPM: a driver under QEMU's swtpm, and the machine key sealed to it | heavy |
| K8 | Tamper test: a flipped ciphertext byte in any dataset fails as corruption | code |

### Service updates (S)

| Stage | What | Label |
|---|---|---|
| S0 | Design: the supervisor, capability manifests, the swap and rollback protocol | code |
| S1 | Supervisor: each service in its own job from its manifest; restart on crash | heavy |
| S2 | Signed updates written into a clone of the system dataset | code |
| S3 | Live swap: new binary in a fresh job, name handed over, old job ended; authd swaps with sessions open | heavy |
| S4 | The updater service, started through the trusted prompt | heavy |
