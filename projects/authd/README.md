# authd

Harland's account service (`projects/harland/docs/USERS.md`, stage U2). It
owns the accounts, turns a password into a login, and answers which user
owns a job. Capabilities stay the only authority: authd holds the only
NAMESPACE that reaches `/etc/authd/`.

| Module | What it is |
|---|---|
| `lib/account.ritz` | an account: name, stable id, display name, home, login bundle, password hash |
| `lib/password.ritz` | Argon2id hashes (cryptosec) and their PHC string form |
| `lib/store.ritz` | the store: `/etc/authd/accounts`, saved whole by rename, mode 0600 |
| `lib/authd.ritz` | the service: verify, login, `owner_of`, adduser, passwd |
| `lib/throttle.ritz` | failures per name, and the lockout |
| `lib/wire.ritz` | requests and replies as bytes on authd's channel |
| `lib/serve.ritz`, `lib/client.ritz` | the two ends of the channel |
| `lib/local.ritz` | a channel served in-process, for the tools and the tests |
| `lib/system_host.ritz` | the clock, entropy and jobs authd runs on |
| `src/` | `adduser` and `passwd` on a store directory |

## Logins

An unknown name and a wrong password both answer `Rejected`, after the same
Argon2id work and a fixed one-second delay. Five failures in a row throttle
a name for a minute, during which no password is tried; a flood of other
names cannot evict a running lockout. A login creates a job through the
`Host` and records whose it is, which is what `owner_of` answers. Until the
kernel has jobs (stage U1), `SystemHost` refuses to create one, so a login is
`Unavailable` and verify, adduser and passwd work.

## Tools

```
printf 'new\nadmin\n' | adduser --store DIR [--as ADMIN] [--admin] [--display NAME] USER
printf 'old\nnew\n' | passwd --store DIR USER
```

Passwords come on standard input, never in arguments: adduser reads the new
account's, then ADMIN's. Only a machine's first account is added without
`--as`; every later one needs an administrator's name and password, checked
and throttled as a login is. Both tools serve their one request
in-process, so an image's first account can be made before it boots.
`--admin` gives the POWER and CLOCK bundle.

`./rz test authd` runs every test on the host.
