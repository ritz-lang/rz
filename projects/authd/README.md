# authd

Harland's account service (`projects/harland/docs/USERS.md`, stage U2). It
owns the accounts, turns a password into a login, and answers which user
owns a job. Capabilities stay the only authority: `session_view` keeps every
login's session, sshd's included, out of `/var/lib/authd/` and the image's
`/etc/authd/`.

| Module | What it is |
|---|---|
| `lib/account.ritz` | an account: name, stable id, display name, home, login bundle, password hash, keys, personal phrase |
| `lib/login_env.ritz` | the environment every session starts with, `/home/<name>`, and the image's default account |
| `lib/password.ritz` | Argon2id hashes (cryptosec) and their PHC string form |
| `lib/keys.ritz` | an account's X25519 key pair and home key, sealed under the password and the recovery code |
| `lib/store.ritz` | the store: `/var/lib/authd/accounts` (persistent; `/etc/authd/accounts`, the image's defaults, until the first save), saved whole by rename, mode 0600; a save whose last flush fails has still taken effect, and its user is warned that a power loss may undo it |
| `lib/authd.ritz` | the service: verify, login, `owner_of`, adduser, passwd, unlock, recover, public keys |
| `lib/home_opener.ritz` | a home opened in a process of its own, `/bin/home_opener`, while authd goes on answering svcd |
| `lib/throttle.ritz` | failures per name, and the lockout |
| `lib/wire.ritz` | requests and replies as bytes on authd's channel |
| `lib/serve.ritz`, `lib/client.ritz` | the two ends of the channel |
| `lib/callers.ritz` | the names authd serves, and what a client of each may ask |
| `lib/local.ritz` | a channel served in-process, for the tools and the tests |
| `lib/system_host.ritz` | the clock, entropy and jobs authd runs on |
| `src/` | the service's daemon, `login`, `phrase` and `first-password` on Harland, and `adduser`, `passwd` and `grant` on a store directory |

## Logins

An unknown name and a wrong password both answer `Rejected`, after the same
Argon2id work and a fixed one-second delay. Five failures in a row throttle
a name for a minute, during which no password is tried; a flood of other
names cannot evict a running lockout. A login creates a job through the
`Host` and records whose it is, which is what `owner_of` answers. Until the
kernel has jobs (stage U1), `SystemHost` refuses to create one, so a login is
`Unavailable` and verify, adduser and passwd work.

A login has one outcome. Its client waits for the answer for as long as
authd's end of the channel is open, with no deadline: Argon2id on a slow
machine can take a minute, and a client that gave up would leave a session
running with nobody waiting on it. When the client has gone before the answer
can be sent, authd ends the session it had started.

svcd Pings authd once a second and ends it after three Pings with no answer,
so a long request answers them as it goes: before each Argon2id hash, as a
refusal's delay starts, and all the while a home opens. That last is the
kernel's work on the disk, a first login's move of the whole home included,
and takes as long as the disk does: `/bin/home_opener` waits for it, in the
session's job, and authd waits for `/bin/home_opener`. Another has the key held
for the job of the account's services, as that can wait on the disk too. The
same program first
looks at every path the session's view is made of (`--look`), since a lookup
waits behind another program's write to a slow disk; the kernel keeps what it
found, and answers authd from that.

## The personal phrase

A login at a seat is `SeatLogin`: a login that also needs the account's
personal phrase, which the seat's trusted prompt shows so its user can
tell it from a lookalike (`projects/prism/docs/ELEVATION.md` §5). An
account with none answers `NeedPhrase`, after the password has checked
out, and starts nothing; the greeter asks for one and sends it with the
password again, and authd saves it before the session starts. A phrase is
1 to 64 bytes with no control byte, and once chosen it is not replaced by
a later `SeatLogin`. authd hands it only to the seat, in the seat line's
`SessionStarted`; no reply to any other client carries it. The text
console's `Login` needs none: it has no trusted prompt to show one.

`phrase`, run in a login, changes it. It asks for the account's password and
then the new phrase, both on standard input:

```
$ phrase
password:
Every trusted prompt shows your personal phrase, so you can tell it is real.
It is on the screen for anyone to read: do not use a password.
new phrase: green door by the sea
phrase: changed; trusted prompts show it from your next login
```

It sends `ChangePhrase`, the one request authd takes on `authd.account`, the
name it lends every session it starts. The password is checked and throttled
as a login's is. The request names no account: the one it changes is the one
whose session it came from, so nobody can lock another user out with it. A
save that fails keeps the old phrase. The prompts of a session that is
running keep the phrase it started with. On Prism only the terminal and what
it runs are given the name (`account` in an app's `caps`, `prism`
`broker/registry.ritz`); a login over ssh is not.

## Keys

Each account has an X25519 key pair and its home dataset's master key
(`projects/harland/docs/USERS.md`, part 2b), made by adduser. The public
key is anyone's to look up. The private key and the home key are stored
only sealed with ChaCha20-Poly1305, once under a key Argon2id derives from
the password and once under one it derives from the recovery code, which
adduser prints once. `unlock` gives them back only to the session a login
created, with its account's password. passwd, and passwd `--recover` with
the recovery code, seal the same keys under the new password: no data is
re-encrypted.

An account made for an ssh key alone has a random password and recovery code
nobody knows. `FirstPassword`, served on `authd.password` to sshd alone,
gives it new keys and its first password, once: an account whose user has a
password is refused. Its home stays a plain directory (`HomeKind.Plain`),
for which no session holds a key. `/bin/first-password` asks for it
(`projects/prism/docs/ELEVATION.md` §6.1).

## Tools

```
printf 'new\nadmin\n' | adduser --store DIR [--as ADMIN] [--admin|--power|--hypervisor|--capture]... [--display NAME] [--phrase PHRASE] USER
printf 'old\nnew\n' | passwd --store DIR USER
printf 'RECOVERY-CODE\nnew\n' | passwd --store DIR --recover USER
printf 'admin\n' | grant --store DIR [--as ADMIN] (--admin|--power|--hypervisor|--capture)... USER
```

Passwords come on standard input, never in arguments: adduser reads the new
account's, then ADMIN's, and prints the new account's recovery code. Only a
machine's first account is added without `--as`; every later one needs an
administrator's name and password, checked and throttled as a login is. The
tools serve their one request in-process, so an image's first account can be
made before it boots.

A session gets only what its account's bundle grants beyond the ordinary:
`--power` is POWER, `--admin` POWER, CLOCK and packet capture,
`--hypervisor` HYPERVISOR, the right to make the virtual machine `linux` runs
in, and `--capture` packet capture alone. They add up, and an administrator
has HYPERVISOR only when given it. An administrator whose stored bundle is
`power,clock` is given capture with `grant --capture`. The grants are the
same in every kind of session (`lib/session_grants.ritz`). `adduser` gives
them to a new account; `grant` adds them to one there is, from its next
login, and needs an administrator's password. In a store with no
administrator nobody could give one, so there `grant` asks for none: whoever
holds the file decides. authd takes no such request over its channel.

Each session, over ssh too, also gets a read-only `/run/authd/owners/<id>`,
whose `owner` file names its account: `ID<tab>NAME<tab>DISPLAY<tab>HOME`
(`lib/session_owner.ritz`). `linux` runs its guest as that account. The
record holds no secret, and a session sees no account's but its own.

Indium's first-boot setup (`projects/indium/docs/FIRST_BOOT.md`) makes the
first account with `Authd.add_owner`: an administrator with HYPERVISOR too. A
machine reached by ssh key alone, on EC2, gets `Authd.add_keyed_owner`: an
administrator without HYPERVISOR, whose password nobody is given
(`Authd.add_keyed_user`). Both refuse once the store has an account.

`--phrase` chooses the personal phrase up front, for an image whose first
login is scripted.

`./rz test authd` runs every test on the host.
