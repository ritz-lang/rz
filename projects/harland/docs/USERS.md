# Users, sessions and capabilities on Harland

Aaron, 2026-12-06: Harland needs users, and it isn't clear what the
capability, session and process model is today. Part 1 records what exists
on main (215d22a). Part 2 proposes the model. Part 3 lists the decisions,
each with a recommendation. Build cards wait on part 3.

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
- Init starts with POWER, DISPLAY, CHANNEL, NAMESPACE, RESOLVER (all rights)
  and INPUT.
- Every spawned child inherits CHANNEL (the ambient entry), NAMESPACE and
  RESOLVER with the parent's rights. Since #5550 a parent can seed up to 8
  more handles at spawn; it can't spawn a child with fewer than the ambient
  three.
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
(CLOCK), block keys (BLOCK), channel send/receive (per endpoint).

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

Three ideas, kept apart:

1. **Capabilities are the only authority.** No check anywhere asks "which
   user is this?". No root, no setuid, no mode bits enforced.
2. **A user is an identity for attribution**: who started this process, whose
   files these are, whose session to end. It never grants anything by itself.
3. **A session is a kernel object** that groups a user's processes, so that
   logout, lock and "kill everything of this login" are one operation the
   kernel enforces.

### Users

- `authd`, a userspace service, owns the account store: name, uid (u32, stable,
  never reused), display name, Argon2id password hash, home path, and the
  login bundle (which capabilities a session of this user gets).
- The store lives at `/etc/authd/` and is readable only by authd: it holds
  a NAMESPACE capability narrowed to that directory, which nothing else
  gets.
- uid 0 is not root. It is the system principal for processes started
  before any login (init, drivers, netd, prismd). Being uid 0 grants
  nothing.
- An "admin" is a user whose login bundle includes POWER, CLOCK and the
  right to ask authd for more. Privilege beyond the bundle goes through
  #5896's trusted prompt, as a scoped, time-limited capability.

### Process identity in the kernel

- `Proc` gains `uid: u32` and `session: u32`, both inherited at spawn and
  immutable after it.
- A spawn may set a different uid and session only if the caller holds a
  SESSION capability for that session (new type, CREATE right to make one).
  Only prism-session (and the text-mode `login`) holds one, which authd's
  verdict causes it to create.
- `/sys/proc/<pid>/uid` and `/sys/proc/<pid>/session` expose them, which
  gives `ps` and dash their user column.

### Sessions

- `SessionCreate(uid) -> handle` (needs SESSION CREATE). `SessionEnd(handle)`
  kills every process in the session and waits for them. `SessionLock`
  revokes INPUT from the session's processes until unlocked through the
  trusted prompt.
- Logout is `SessionEnd`. prismd survives; the greeter returns.

### Login

1. The greeter sends username and password to prism-session, which forwards
   them to authd over a channel only it holds.
2. authd verifies the Argon2id hash and answers `Accepted {uid, bundle}`, or
   `Rejected` after a fixed delay. Failures are rate-limited per user.
3. prism-session creates a session for the uid and spawns the session's
   apps into it, with **exactly** the bundle's capabilities (needs
   exact-caps spawn, below) plus a NAMESPACE narrowed to the user's view:
   read-only `/bin` `/usr` `/etc`, read-write `/home/<user>` and `/tmp`.
4. The greeter itself holds only its display connection and the auth
   channel: no NAMESPACE beyond its assets.

The text console gets the same flow through a `login` program that init
runs in place of rzsh.

### Kernel prerequisites

These close today's ambient holes, and the model doesn't hold without them:

- **Spawn is gated**: SPAWN on a NAMESPACE entry whose subtree holds the
  binary.
- **Exact-caps spawn**: a flag that skips ambient inheritance, so the child
  gets only its seeds.
- **CapGrant needs authority over the target**: a PROCESS capability with
  GRANT, which a parent gets for each child it spawns.
- **Narrowed NAMESPACE**: a NAMESPACE entry names a subtree root plus
  rights; lookups can't leave it. This is the kernel side of Goliath 2's
  per-directory capabilities (#5624) and should share its shape.
- **Granter-side revoke** (cascading), so a session's grants die with it.
  `SessionEnd` covers the common case first; general cascading revoke can
  follow.

IPC capability transfer is not needed for this model; the stdin-pipe
hand-off (#5663) keeps working.

## Part 3: decisions for Aaron

| # | Question | Recommendation |
|---|---|---|
| U-D1 | Does the kernel carry a uid at all, or is a user only a capability bundle in userspace? | Carry it, for attribution only (process listing, ownership, audit, session kill), never for access checks |
| U-D2 | Is there a root user? | No. uid 0 is the system principal and grants nothing; admin is a bundle plus #5896's escalation |
| U-D3 | Where do accounts live? | `authd` with Argon2id hashes in `/etc/authd/`, readable only by authd |
| U-D4 | Is a session a kernel object? | Yes, so logout and lock are enforced by the kernel and cover every process of the login |
| U-D5 | Per-user filesystem view at login? | Yes: read-only system dirs, read-write home and /tmp, via narrowed NAMESPACE |
| U-D6 | Do file modes and owners get enforced? | No (Goliath 2 decision 7 stands). Owners are recorded from the creating process's uid |
| U-D7 | Order of work | Kernel identity and sessions first (dash's user column needs only that), then authd and login, then the prerequisites, then namespace narrowing |

## Stages

| Stage | What | Label |
|---|---|---|
| U1 | Kernel: uid and session on `Proc`, SESSION capability, `SessionCreate`/`SessionEnd`, `/sys/proc/<pid>/uid` and `session` | heavy |
| U2 | `authd`: account store, Argon2id, `adduser`/`passwd` CLIs, host-tested | code |
| U3 | Login: greeter sends user and password; prism-session asks authd, creates the session, spawns into it; logout ends it; text-mode `login` | heavy |
| U4 | Kernel: gated spawn, exact-caps spawn, CapGrant target authority | heavy |
| U5 | Kernel: narrowed NAMESPACE, per-user view at login | heavy |
| U6 | Lock: `SessionLock` and unlock through the trusted prompt (#5896) | heavy |
