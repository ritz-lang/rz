# Elevation: the trusted prompt and capability requests

Harland has no root. `st_uid` is always 0 and no syscall checks a user id:
authority is the capabilities in a process's table
(`harland/kernel/src/cap/`). So Harland's `sudo` cannot switch to a
privileged user. A process **asks for one capability** (a type, a scope,
some rights and a lifetime). An authority daemon asks the user through a
**trusted prompt**. If the user agrees, the daemon grants exactly that
capability to the requester and takes it back when the lease ends. No
blanket grant exists to ask for.

This document is the design for AGAST #5896. Section 9 holds the decisions,
all accepted by Aaron as recommended. The build cards (section 10) follow
from them.

## 1. What exists today

Capabilities (`kernel/src/cap/table.ritz`, `types.ritz`):

- A table of 64 entries per process. An entry is a type, a rights mask and
  an object id; a handle is an index plus a generation.
- `cap_grant` copies an entry into another process's table with the rights
  intersected with the requested ones. It needs `CAP_RIGHT_GRANT`.
  `cap_seed` copies one into a child at spawn, with the same check. Device
  capabilities (IRQ, MMIO, BLOCK) are only the kernel's to grant.
- `cap_revoke` removes **the caller's own copy** only. A grantor cannot
  take back what it granted, and a grant copied onward is not followed.
  Entries have **no expiry**.
- A child inherits CHANNEL (the ambient object 0, and an endpoint granted
  with INHERIT, which only the session line is), NAMESPACE and RESOLVER (`cap_inherit_ambient`). **NAMESPACE is object 0 with every
  right: every process can reach the whole filesystem.** DISPLAY and INPUT
  are never inherited; POWER and CLOCK are only as an account's grants, by
  what an app that lists them starts (`broker/app_caps.ritz`).
- INPUT goes from init to prismd and nowhere else: prismd is the only
  reader of the keyboard.
- `sys_abi` has no debugger or memory-peek call, no parent-pid query and
  no named-service registration.

Prism:

- **prism-session** (`src/broker/`) is the only process that starts a
  session program. It holds CAP_SPAWN, mints each child's capability bundle
  from the app registry, asks prismd for the child's display connection,
  and revokes and reaps on exit. It never holds DISPLAY or reads input.
- `broker/auth.ritz` is the greeter's auth gate: one password check, then
  `begin-session` exactly once. `auth/account.ritz` is one built-in account
  compared in constant time; stored, hashed credentials are meant to
  replace it without changing its callers.
- `greeter/` draws a masked password field and logs in through authd's
  login channel (`greeter/auth_port.ritz`).
- `input/chords.ritz`: prismd sees every key first and consumes the WM's
  chords before the focused surface does.
- Modal windows dim their parent with a scrim (#5895, on the `flags` field
  `WM_COMPONENTS.md` D2 reserves).
- The secure layer of §4.2 is in prismd (`prismd/secure.ritz`,
  `prismd/scene.ritz`).
- prism-prompt (§4.1, `prism_prompt.ritz`, `prompt/`) draws a request's
  header and takes the password over its prompt channel
  (`protocol/prompt.ritz`, `MSG_AUTH`, passwords of at most 255 bytes).
  prism-session starts it to unlock a locked session (`broker/lock.ritz`)
  and for each elevation request (`broker/elevation.ritz`). No
  screen-capture path exists yet; the scene's `capture` is the one any path
  must use.
- The Secure Attention chord of §5 is in prismd too: `SecureLayer.route_key`
  matches Ctrl+Alt+Del before any key reaches a surface, and so before the
  WM's grab table. `prismd/notice.ritz` draws the "No request is waiting"
  notice, and a cancel is the `SecureClosed` the broker hears.
- The personal phrase of §5 is authd's (`authd/lib/account.ritz`): the
  greeter asks for it at an account's first login (authd's `SeatLogin`
  answers `NeedPhrase` until one is chosen), authd keeps it in its store
  and hands it to prism-session alone, in the seat line's
  `SessionStarted`. Both prompts show it. No reply to any other client
  carries it, and a session never holds the seat line.
- `fde_unlock.ritz` is the pre-Prism precedent: a process that owns the
  frame and keyboard outright, prompts, wipes the secret and exits.
- `ritzlib` has `secure_zero` (`memory.ritz`, `Span.secure_zero`).
- The authority of §3 and §7 is `broker/elevate.ritz`: the policy, the
  prompt queue and its rates, the leases and their revocation, over an
  `ElevateIo` trait that host tests mock (`test_broker_elevate`). The
  request and answer frames are `protocol/elevate.ritz`, the audit lines
  `broker/audit.ritz`. Each registry entry has its `elevate` field, and a
  bundle says whether its app holds an elevation endpoint
  (`DisplayAccess.elevate`).
- The seat runs one authority per session (`broker/elevation.ritz`). The
  session asks for each such app's endpoint on its grant line
  (`protocol/grant.ritz`, `Elevate`) and passes it to the app last in its
  bundle; only that app's process and its descendants may ask on it. The
  password goes to authd on the seat line, as an unlock's does, and while
  the session is locked no elevation prompt is shown.
- **Power is the only kind the seat grants.** init gives prism-session a
  source of it. The others are refused `scope-unsupported` before any
  prompt: a child inherits NAMESPACE and RESOLVER from its parent, so a
  grant of either would not stop at the command it was made for;
  prism-session holds no CLOCK; and services and other apps' jobs have
  nothing to grant yet.
- `sudo` (§6) is `prism_sudo.ritz` over `sudo/`: the flags, the request,
  the wait, the seeded command and its exit status, over a `SudoIo` trait
  that host tests drive against the real authority (`test_sudo`). It
  finds its endpoint as the spawn seed `PRISM_ELEVATE_SEED` names
  (`ritzlib.elevation`): prismterm seeds it into its shell, rzsh into each
  command, and `rz install` into the `sudo` it starts. Commands of one
  terminal share the endpoint, so of two `sudo`s waiting at once either may
  read the other's answer; a grant lands in its requester's own table, so
  the wrong reader gains nothing.

The users epic (#5948, `harland/docs/USERS.md`) designs what this one
stands on: a uid for attribution and never for authority (U1 #5950), a
session as a kernel object (U1), `authd` holding Argon2id accounts (U2
#5951, U3 #5952), spawn and `CapGrant` gated on authority over the target
(U4 #5953), narrowed NAMESPACE (U5 #5954) and a session lock unlocked
through this document's trusted prompt (U6 #5955). Where this document
needs one of those, it says so and does not redesign it.

## 2. The model

```
 requester ──ElevateRequest──▶ prism-session (authority)
                                   │ policy check (§6)
                                   │ asks prismd for the secure layer
                                   ▼
                              prism-prompt  ◀── keyboard, exclusive (prismd)
                                   │ password over its auth channel
                                   ▼
                              prism-session: account check
                                   │ grant (scoped, leased), audit line
                                   ▼
 requester ◀──Granted(handle, expires)──┘
              ... lease ends or requester exits: revoke the grant, audit line
```

Four parts, each in its own process, none trusting the requester:

1. **The requester** asks and receives. It never sees the prompt's input.
2. **The authority** (prism-session) checks policy, verifies the password,
   grants, keeps the lease and the audit log.
3. **The prompt** (prism-prompt) draws the request and takes the password.
4. **prismd** gives the prompt the secure layer: topmost, a full-screen
   scrim, the keyboard for itself alone, and no screen capture.

## 3. The authority daemon

**prism-session is the authority** (D-E1). It already starts every session
process, holds the bundles it granted and revokes on exit. It knows which
registry app each of its children is, and it already answers the greeter's
password. A second daemon would duplicate that bookkeeping and be a second
process holding CAP_SPAWN-grade authority.

### 3.1 The request

A request is one message on the elevation channel (§3.3). Like the
session-control requests (`broker/request.ritz`), it is parsed structurally
and then checked by the session, which owns the policy:

```
ElevateRequest
    kind: ElevateKind      # Namespace, Power, Clock, ResolverWrite, Service, Process, Password
    scope: Scope           # a path subtree, a service name, a pid; Whole is never accepted for Namespace
    rights: u32            # the rights asked for: a subset of the policy row's
    lifetime: Lifetime     # Once (until the holder exits) or For(seconds), capped by policy
    reason: String         # shown in the prompt, marked as the requester's own words
    task: String           # for a Service, the line it will be asked (§3.4); empty otherwise
```

The answer is `Granted { handle, expires }`, `Refused(ElevateRefusal)`, or
`Declined(text)` when the service says it can't do the task.
`ElevateRefusal` is a named enum: `NotAllowed`, `Cancelled`,
`WrongPassword`, `Busy`, `TooSoon`, `ScopeUnsupported`, `NoPassword` (§4.4),
`NoAgent`, `KeyNotAllowed` or `PasswordKnown` (over ssh), or `Unavailable` (the prompt could
not start, the password could not be checked, or the kernel refused the
grant: the authority fails closed). A request that does not parse is refused
`NotAllowed`, and the log says what was wrong with it. A wrong password
refuses the request: the requester asks again if it wants to. The prompt
allows three tries before it answers.

### 3.2 Who is asking

The authority must know who is asking from the kernel, never from the
message. A channel message carries the sender pid (`broker/main.ritz`
`answer_auth` gets `sender`). The authority maps a pid to the registry app
it belongs to:

- a pid prism-session started maps directly;
- a descendant (a shell in a terminal, `sudo` in that shell) needs its
  ancestry. **The kernel has no parent-pid query.** Add one: a
  `ProcessAncestry(pid)` that the authority calls (prerequisite P4).
  The session kernel object (U1) says the pid is in this user's session;
  ancestry says which app in it.

The prompt shows the app ("Terminal") and the command line `sudo` reports.
The command line is the requester's claim, and the prompt says so. The
scope and rights are what will actually be granted, so the prompt states
them as fact.

### 3.3 Reaching the authority

Every session process needs to reach the authority, without the authority
granting a channel to each process up front. Two options:

- a named service: prism-session registers `elevate`, and any process with
  the ambient CHANNEL authority connects. Harland has no service
  registration in `sys_abi` today (P5);
- a channel in every bundle: prism-session seeds an elevation endpoint into
  each app it starts, and each child inherits it.

**Decided: the bundle endpoint** (D-E2). It needs no new kernel
facility. The channel names its holder's app by construction, so ancestry
(P4) is needed only to tell processes within one app apart. An app whose
registry entry says it may not elevate simply has no endpoint. Switch to a
named service when one exists for other reasons.

### 3.4 A service's task

A `Service` is granted for one task, never as a whole. The one service that
takes tasks is `updated` (SUPERVISOR.md §11); any other, or no task, is
`ScopeUnsupported`. `sudo` fills the task from `update`'s arguments, spelled
as `update` will ask it (`svc.update_ask`), so what is approved and what is
asked are the same line. The task, the scope and the reason are plain text
(`ritzlib.plain_text`): a request with a control character in one, the C1
controls included, does not parse, so none reaches the console or the log.

1. Before the prompt goes up, prism-session sends the task to
   `updated.approve`, a name only it may connect to. `updated` answers with
   the facts, up to 12 lines of 60 bytes, or a verdict saying why it can't be
   done. prism-session waits without blocking the seat, for 10 s without a word
   at most (`Unavailable`). While a download runs `updated` says so every 2 s,
   for up to half an hour.
2. The prompt states the facts as fact: they are `updated`'s own reading of
   the packages, not the requester's. Facts the prompt could not show whole
   refuse the request; none is ever cut.
3. Once the password is right, prism-session tells `updated` on the same
   channel that the task is approved, and only then grants the command CONNECT
   on `updated`, with the grant word that lets it ask.
4. `updated` keeps the approval while that channel is open. prism-session
   closes it when the lease ends, however it ends, and at once when the
   request is refused.

A task that never gets a prompt is charged to its app like a refused prompt:
one that is declined, not described in time, described in facts that can't be
shown, or whose prompt can't start. The app's other waiting requests are
refused `TooSoon`, and so is any it makes in the next 5 s. So an app can keep
the head of the queue for one description at a time, and the requests of
others go before its next.

init hands prism-session both capabilities. The command gets its copy by
seed, without INHERIT, so nothing it starts can reach `updated`.

## 4. The trusted prompt

### 4.1 Who draws it

**A dedicated process, prism-prompt, that prism-session starts for each
request** (D-E3). It is the greeter's password path (`greeter/core.ritz`,
`auth_port.ritz`) with a different header: the request's app, scope,
rights, lifetime and reason. prismd stays a compositor that does not lay
out text fields. The requester never gets a surface on the secure layer,
because only prism-session can ask prismd for one.

### 4.2 The secure layer (prismd)

prism-session asks prismd over the broker channel, which no app holds, to
open the secure layer for one surface: `SecureOpen(connection)` names the
display connection it handed prism-prompt, whose first surface (held, or
the next it creates) goes on the layer. `SecureClose(connection)` takes it
off, and prismd answers `SecureClosed(connection)` whenever the layer
closes, whatever closed it (`protocol/broker.ritz`). While it is open:

- **Topmost.** The surface is above every window, float and modal. No
  client flag reaches that layer: `CreateSurface` `flags` (D2 of
  `WM_COMPONENTS.md`) never names it. The broker channel is the only way
  to get it.
- **System-modal scrim.** prismd dims everything below with a theme-opacity
  scrim and draws a frame around the prompt that no client can draw: it
  lies outside every client surface.
- **Keyboard grabbed by prismd.** Every key goes to the prompt surface or
  to prismd's own Secure Attention chord (§5). That includes the WM's
  chords: Alt+Tab cannot leave a prompt. The terminal that asked sees
  nothing.
- **No capture.** Any future screen-capture, screenshot or remote-display
  path composites without the secure layer, and shows the scrim in its
  place. This is a rule for whoever adds capture (D-E7): such a path reads
  the screen only through the scene's `capture`, which
  `test_prismd_secure_scene` holds to it, and never reads the scanout.
- **Armed after a pause.** Keys already held, and presses in the first
  ~300 ms after the prompt appears, are dropped. Typing that was meant for
  the terminal does not become the password, and a click meant for the app
  below does not confirm.

The layer closes when prism-prompt exits or prism-session asks for it to
close, whichever comes first. If prism-prompt hangs, the Secure Attention
chord cancels the request (§5).

### 4.3 The password path

prism-prompt sends the password to prism-session over its own prompt
channel (`MSG_AUTH`, `protocol/prompt.ritz`), and gets back a verdict:
accepted, wrong (another try, up to three) or locked. It checks it the way login
does: `password_accepted` today, and `authd` once U3 (#5952) moves login
there. Elevation never keeps its own credential store. Both ends wipe the buffer with `secure_zero` as soon as it has been
compared. The password never crosses the requester's channel, the pty or
prismd's client protocol.

### 4.4 On the text console

`mode=login` has no display, so no secure layer and no prism-prompt. There
**authd is the authority** (`authd/lib/console_elevation.ritz`), and it reads
the password from the console itself:

1. `sudo` finds no `PRISM_ELEVATE_SEED`, so it connects to `authd.elevate`,
   a name only the sessions authd starts on the console hold CONNECT for. A
   session that was given an endpoint uses that one and no other: its refusal
   is final.
2. authd takes the account from the job the kernel says `sudo` runs in. It
   refuses at once what it cannot grant (any kind but Service, or a
   task, which only prism-session can have described (§3.4): `ScopeUnsupported`),
   and an account whose password was drawn at random and forgotten
   (`NoPassword`, as `setup=ec2` makes one, until it is given a password over
   ssh: §6.1).
3. authd holds the console (`SYS_TTY_HOLD`). Until it lets go, its reads alone
   return what is typed, raw and unechoed; every other reader waits, `sudo`,
   the shell and anything left in the background among them. What was typed
   before is dropped.
4. It shows who asks, for which service, with what rights and for how long,
   the capabilities an install that waits for approval wants, and the
   requester's own words, then asks for the password. Three wrong
   ones refuse the request and lock elevation for 60 s. Ctrl-C, or 60 s with
   no answer, refuses it too.
5. On the right password it has svcd mint the capability for that one service,
   grants it to `sudo` and gives the console back.

The policy of §7.2 holds: every request prompts, a lease is `Once` or at most
15 minutes, and a refused prompt rests for 5 s. A second request while a
prompt is up is `Busy`; none waits, as there is one keyboard. The audit lines
of §7.3 go to authd's log, with `app=console`, and not to the user's home.

**What it does not have** is a way to tell the prompt from a program that
prints the same words and reads the line itself: no chord, no phrase, no frame
only the system can draw. So a program of the session can still ask for the
password by lying. It cannot read it from authd's prompt.

## 5. Knowing the prompt is genuine

Any client can draw something that looks like a password box. Two defences:

1. **A Secure Attention chord** (D-E4): **Ctrl+Alt+Del**, matched by
   prismd before the WM grab table and absent from it, so no theme, mega-key
   setting or WM can remap or swallow it. Pressing it:
   - with a prompt open, raises it and focuses it (and cancels it, on a
     second press);
   - with no prompt open, shows prismd's own "No request is waiting" notice
     on the secure layer.

   The habit to teach is "press Ctrl+Alt+Del before typing a password". A
   fake prompt is replaced by the real one, or by the notice that no
   request is waiting.
2. **A personal phrase** (D-E5): a short phrase the user chooses at first
   login, stored by `authd` with the account (U2). The prompt shows it; no client can read
   it. It catches the user who does not press the chord. It is an addition
   to the chord, not a replacement for it. `phrase`, in the terminal,
   changes it with the login's password; prompts show the new one from the
   next login (`projects/authd/README.md`, "The personal phrase").

The scrim and frame from §4.2 make the real prompt look different, but a
client can imitate how a scrim looks. Only the chord proves the prompt is
real.

## 6. `sudo` in a terminal

`sudo` is a small CLI (D-E6 is the name):

```
$ sudo --ns /var/etc --rw -- edit /var/etc/hosts
waiting for approval…
```

1. `sudo` sends an `ElevateRequest` on the elevation endpoint its app
   inherited: the scope and rights from its flags, `Once` by default, and
   the command line as the reason. One flag names the kind and its scope:
   `--ns PATH` (read and list; `--rw` adds write, create and delete),
   `--power`, `--clock`, `--resolver`, `--service NAME`
   (`sudo --service updated -- update install netd.rzpkg`), `--kill PID` or
   `--password`;
   `--for SECONDS` asks for a lease. It looks the command up first, so a
   typo prompts nobody.
2. The terminal's pty sees only that status line. The keyboard is prismd's
   until the prompt closes, so nothing typed reaches the pty, and a
   compromised terminal has nothing to read.
3. On `Granted`, `sudo` spawns the command and seeds the new capability
   into it (`cap_seed`), then waits for it. When the command exits, `sudo`
   drops its own copy and exits; the authority revokes the grant (§7.2).
4. On `Refused` or `Declined`, `sudo` prints why and exits non-zero (1). A
   command that is not found exits 127, one that will not start 126, as a
   shell numbers them.

The granted capability must reach the command and go no further. Today
`cap_seed` and `cap_grant` share one right, GRANT, so a grant `sudo` can
seed is also one it could grant to any process. **Add a seed-only right**
(P2): `CAP_RIGHT_SEED` allows `cap_seed` into a child at spawn and nothing
else. The authority grants SEED but never GRANT, and the seeded copy loses
SEED. Delegation then stops at the command `sudo` started.

The terminal prints the command's output as usual: only the capability is
elevated, not the process. This is the cap-scoped equivalent of
`sudo -u root cmd`.

### 6.1 Over ssh

A login over ssh has no display, so no trusted prompt, and may have brought
no password. There **sshd is the authority**, and a signature stands in for
the password: from a key allowed to elevate, held by the agent on the user's
own machine. On a Prism session the trusted prompt stays the only way.

```
$ ssh -A box
$ sudo --service httpd -- svc stop httpd
waiting for approval…
```

- **Reaching sshd.** sshd seeds the login's shell an elevation endpoint and
  names its seed in `PRISM_ELEVATE_SEED`; rzsh passes it on to each command.
  `sudo` finds it as it finds an app's endpoint, and asks nobody else.
- **The agent.** The client forwards it (`ssh -A`). sshd keeps the channel:
  there is no `SSH_AUTH_SOCK` in the session, and nothing in it can have the
  agent sign. sshd opens the channel for one request and then closes it.
- **What is signed.** `HARLAND-ELEVATE-V1`, then the connection's session
  identifier, a fresh 32-byte nonce, the user, the service, what is granted
  and for how long, and the command `sudo` reports. sshd writes it, so a
  program of the session can't choose the bytes, a signature approves one
  request once, and it is never good for a login, nor a login's for it.
- **Who may approve.** `/var/lib/sshd/elevate_keys` lists fingerprints as
  `ssh-keygen -l` prints them, one a line. It is the system's, not the
  user's: no session can read or write it, and being in
  `~/.ssh/authorized_keys` doesn't put a key on it, since any program of the
  user's can write that file. Setup starts the list (`setup=ec2`: the launch
  key, and each `elevate-key` of the instance's user data). sshd reads it
  afresh for each request, and checks the signature with the whole key, which
  must hash to a listed fingerprint. Only `ssh-ed25519` keys count.
- **What may be asked for.** The `Service` kind, and `Password`, below. A request
  with a task (§3.4) is refused `scope-unsupported`: only prism-session can
  have `updated` describe it, so an update is approved on a display.
  A service's pending install is asked for as on a display:
  `svc install web.toml --binary web` proposes it, with no signature, and
  `sudo --service web -- svc install --approve web` has one sign for it. The
  login holds only the right to ask for its own account's services and
  installs; svcd knows whose it is because sshd, which authenticated the user,
  says so (SUPERVISOR.md §22.2).
- **For how long.** As in §7.2: until `sudo` exits, or `--for` up to 15
  minutes. A request the agent was asked about and that failed holds the
  session's next one off for 5 s (`TooSoon`). Approving takes at most a
  minute.
- **Refusals.** `no-agent`: the client forwards none (`ssh -A`).
  `key-not-allowed`: the agent has no key of the list. `password-known`: the
  account has a password already, and nobody was asked.
- **The log.** sshd writes each grant, end and refusal to the console with
  the user, the pid, the service (or `first-password`), and the key's
  fingerprint or the reason.

**An account's first password.** An account only an ssh key opens, as
`setup=ec2` makes one, has a password nobody knows, and so no way in at the
console. Its user gives it one over ssh:

```
$ ssh -A -t box
$ sudo --password -- first-password
```

- **It sets a first password, and nothing more.** authd refuses it for an
  account whose user has a password: changing that takes the old one, or the
  recovery code. sshd refuses too, before it asks for a signature.
- **For the login's own account alone.** authd takes a first password on
  `authd.password`, a name only sshd may connect to. What `sudo` is granted is
  a channel to sshd, and sshd passes one request on from it: a first password
  for the account the login is of. authd is never sent any other.
- **What is signed** names no service, and says "set this account's first
  password", so a signature for a service is none for this.
- **What is typed** goes from `first-password` through sshd to authd. It is
  in no argument and no log, and each of them wipes it. The account gets new
  keys and a recovery code, shown once. Its home stays a plain directory,
  where sshd reads `authorized_keys` with nobody logged in.

**What a signature is worth depends on the agent.** One holding a plain key
signs without asking anybody, so with it any program in the login can elevate
whenever it likes, and `sudo` is a record rather than a check: such a program can
also be first to give the account a password. It is an
approval only if the agent asks: add the key with `ssh-add -c`, which prompts
on your own screen at each use. That prompt names the key and not the
request, so say yes only to a `sudo` you just typed. A security key that
wants a touch (`sk-ssh-ed25519`) would do as well, but sshd does not take
those yet.

## 7. Policy

### 7.1 What can be asked for

| Kind | Scope | Grantable rights | Notes |
|---|---|---|---|
| Namespace | a path subtree | READ, WRITE, CREATE, DELETE, LIST | needs scoped NAMESPACE (P3); `/` is refused |
| Power | — | EXECUTE | power off or reboot |
| Clock | — | WRITE | set the wall clock |
| ResolverWrite | — | WRITE | change resolvd's configuration |
| Service | a service name, and the task it is asked | EXECUTE | `updated` only (§3.4); granted as CONNECT on its name |
| Process | a pid outside the asker's app | KILL (`JOB_RIGHT_KILL`) | end another app's process |
| Password | — | WRITE | the asker's own account's first password; over ssh alone (§6.1), and never an app's to ask for |

Never grantable, whatever the policy says: DISPLAY, INPUT, BLOCK, IRQ,
MMIO, SHM and SPAWN. Those are the compositor's, the kernel's or the
authority's own. A policy row naming one is a parse error, not a refusal.

### 7.2 Who, and for how long

- **Who:** each registry entry gets an `elevate` field listing the kinds
  its app may ask for (D-E8). The default is none; the terminal gets every
  kind; an app wanting one kind (a settings app: Clock) lists it. An app
  without the field gets no elevation endpoint (§3.3).
- **Lifetime:** `Once` (until the requester and what it seeded have
  exited) by default. `For(n)` is capped at 15 minutes. **No sudo
  ticket:** every request prompts (D-E9). The lease is the grace period: a
  `For(600)` request covers ten minutes of commands that need it.
- **Revocation:** the authority revokes each grant when the lease ends,
  when the holder exits, or at logout. Two kernel facilities are missing:
  - **Grantor revocation** (P1): an entry records the entry it was copied
    from, and revoking an entry removes its copies, transitively. The
    authority revokes its source entry and every copy disappears, the
    seeded one included. If prism-session itself dies, its table is freed
    and every grant it made dies with it. A lease therefore cannot outlive
    the authority.
  - Kernel-side expiry is then optional: the authority's timer is enough,
    and P1 covers the case where the authority crashes.
- **Rate:** one prompt at a time; later requests queue (`Busy` after 4).
  After a prompt ends without a grant (a cancel, the password), the same
  app's next request waits 5 s (`TooSoon`), and what it has queued is
  refused `TooSoon` too. Three wrong passwords in a row lock elevation for
  60 s, and every queued request is refused `TooSoon`. A request refused
  by policy starts no backoff: it never reached the user. A service's task
  that never gets a prompt does (§3.4), since it held the queue.

### 7.3 Audit log

prism-session appends one line per event: request, grant, refusal, cancel,
expiry and revocation. A line records the time, the requester's app and
pid, the kind, scope, rights, lifetime and task, and the outcome. It never
records the password, the reason text verbatim (truncated, and marked as
the requester's), or anything typed. Each line carries the requester's
uid and session from U1, the attribution a uid exists for. The log is
`~/.local/state/prism/elevation.log` until a system log service exists
(D-E10), and the console has every line too. Only prism-session is meant to
write it, but a session's programs hold the whole home, so the file is the
user's record and not evidence against a program of theirs. prism-session
follows no link on the way to it, since it can write where they cannot.

## 8. Threat model

| Threat | Defence | Residual |
|---|---|---|
| **Fake prompt**: an app draws a lookalike password box | The Secure Attention chord (§5) replaces it with the real prompt or the "no request" notice; the personal phrase; the frame only prismd can draw | A user who neither presses the chord nor checks the phrase |
| **Phrase changed or guessed at**: an app asks authd for a new phrase | authd wants the login's password, throttled as a login's, and only an app with `account` in its `caps` reaches it: the terminal. No reply says what the phrase is | `phrase` reads the password in the terminal, so a compromised terminal sees it there. A program run in the terminal can use up the throttle, which shuts its own user out for a minute at a time |
| **Keylogging client**: an app reads keys meant for the prompt | INPUT is held by prismd alone and never inherited; with the secure layer open, prismd hands keys only to the prompt surface | A compromised prismd, which is the trusted base anyway |
| **Input injection**: an app types or clicks into the prompt | Harland has no synthetic-input call. Rule for any future one (virtual keyboard, remote desktop, test harness): refused while the secure layer is open. The arm delay drops input in the first ~300 ms | — |
| **Compromised terminal** | It never sees the password: the keys go to prismd and the prompt, and the pty gets nothing. It can lie in the reason text, which the prompt marks as the requester's own. The scope, rights and app shown come from the request and the kernel. It cannot take the grant: the grant goes to `sudo`'s pid and is seed-only (P2). Harland has no debugger or memory-peek call into `sudo` | A terminal that runs its own `sudo` with a misleading reason gets what the user approves, no more |
| **Grant escapes its holder** | Seed-only right (P2); grantor revocation (P1) follows every copy | Until P1 and P2 land, a holder with GRANT can pass it on. Elevation ships only after both |
| **Lease outlives its purpose** | Revoke on lease end, on holder exit or at logout; with P1, a dead authority revokes everything it granted | — |
| **Pid reuse**: a grant meant for a pid reaches its successor | The grant is bound to the requester's channel. The authority revokes on the holder's exit before reaping, as the session does today | — |
| **Screen capture of the prompt** | Capture composites without the secure layer, through the scene's `capture` (§4.2) | A capture path that reads the scanout instead breaks the rule |
| **Typed-ahead password**: terminal typing lands in the prompt | Held keys are dropped and the prompt is armed only after the pause (§4.2) | — |
| **Prompt spam**: an app asks repeatedly to train the user to accept | Queue, per-app backoff, lockout after wrong passwords (§7.2); every request in the audit log | — |
| **Password in memory** | `secure_zero` in prism-prompt and prism-session right after the compare | Swap: Harland does not page to disk today |
| **A program of a text console session reads the password** | authd reads it holding the console: no other reader gets a byte (§4.4) | A program that prints a lookalike prompt before authd's is up |
| **Shoulder surfing** | Masked field, as in the greeter | — |

Out of scope: an attacker with the kernel, prismd or prism-session, which
are the trusted base; physical access to the console.

## 9. Decisions

Aaron accepted each recommendation below as written.

| # | Question | Decision |
|---|---|---|
| D-E1 | Which process is the authority | **prism-session.** It already spawns, bundles, revokes and checks passwords; a second daemon would hold the same authority twice. |
| D-E2 | How a requester reaches it | **An elevation endpoint in the app's bundle**, seeded only to apps whose registry entry allows elevation. A named service later, if `sys_abi` gains one. |
| D-E3 | Who draws the prompt | **prism-prompt**, a small process started per request, built from the greeter's password path. prismd provides the secure layer (topmost, scrim, exclusive keyboard, no capture) and draws no text field itself. |
| D-E4 | The Secure Attention chord | **Ctrl+Alt+Del**, matched by prismd before the WM grab table and not remappable. With no prompt open it shows "No request is waiting". |
| D-E5 | A per-user secret phrase or image | **A phrase, as well as the chord**, set at first login and stored with the account. Images later, once there is an asset store. |
| D-E6 | The CLI's name | **`sudo`**: everyone reaches for it, and the man page says it elevates capabilities, not users. |
| D-E7 | Screen capture | **A rule now:** any capture path excludes the secure layer, enforced by a test when capture lands. |
| D-E8 | Who may ask for what | **An `elevate` field in each registry entry**, default none. The terminal gets every kind. DISPLAY, INPUT, BLOCK, device, SHM and SPAWN are never grantable. |
| D-E9 | Re-prompt or remember | **Prompt for every request; no ticket.** `For(n)` up to 15 minutes is the grace period, and it covers only what was asked for. |
| D-E10 | Where the audit log lives | **`~/.local/state/prism/elevation.log`**, written only by prism-session, until a system log service exists. |
| D-E11 | Kernel prerequisites | **Grantor revocation (P1) and a seed-only right (P2) before elevation ships.** Without them a grant can be copied beyond `sudo` and cannot be taken back. Scoped NAMESPACE (P3, U5 #5954) before the Namespace kind; until then, elevation offers Power, Clock, ResolverWrite and Process only. |
| D-E12 | The password elevation asks for | **The login password, checked where login checks it** (`authd` after U3). No separate admin password, since Harland has no admin user: what a user may elevate is the registry policy (D-E8), not who they are. |

## 10. Prerequisites and build cards

Kernel (Harland):

- **P1 grantor revocation** (#5986). An entry records its source entry; revoking an
  entry revokes its copies transitively; a freed table revokes what was
  copied from it.
- **P2 `CAP_RIGHT_SEED`** (#5987). `cap_seed` needs SEED (or GRANT); `cap_grant`
  needs GRANT; a seeded copy never carries SEED. It sits next to U4
  (#5953), which gates `CapGrant` on authority over the target.
- **P3 scoped NAMESPACE.** This is U5 (#5954): narrowed NAMESPACE
  capabilities. The Namespace kind waits for it.
- **P4 `ProcessAncestry`** (#5988). The parent pid of a process, for the authority
  to attribute a descendant to its app.

Prism:

- **B1 the secure layer in prismd** (#5989): a broker-channel request, topmost,
  scrim and frame, exclusive keyboard, the arm delay, and capture exclusion
  as a compositor rule with a test.
- **B2 the Secure Attention chord** (#5990): Ctrl+Alt+Del in prismd ahead of the
  grab table; raise, cancel or "No request is waiting".
- **B3 prism-prompt** (#5991): the greeter password path with the request header,
  the personal phrase and `secure_zero`.
- **B4 the authority in prism-session** (#5992): the `ElevateRequest` parser, the
  registry `elevate` field, policy, the queue, backoff, the lease timer,
  revocation and the audit log.
- **B5 `sudo`** (#5993): request, wait, seed into the command, exit status.
- **B6 the personal phrase** (#5994): set at first login, stored by `authd`,
  shown by prism-prompt (§1). Elevation's header carries it the same way
  once B4 builds it.

U6, the session lock, unlocks through B1 and B3 (`broker/lock.ritz`).
It is not a card here.
- **B7 a QEMU gate** (#5995): `sudo` from a terminal, prompt via the chord, grant,
  the command runs, lease revoked. Negative cases: a client trying to draw
  above the scrim, keys that never reach the pty, a refused DISPLAY request.
  It is the `elevate` stage of `indium/tools/test_prism_boot.sh`, whose
  guest side is `/bin/elevate-probe` (`src/elevate_probe.ritz`).
