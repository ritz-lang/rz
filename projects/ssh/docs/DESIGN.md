# ssh client design

An SSH client, structured so every protocol layer is **sans-IO**: it is fed
bytes or messages and returns bytes or events, and owns no socket, clock,
terminal or random source. The platform is supplied through five traits. This
document is the contract the layers are built against; RFC references are
normative where they are cited.

The client targets OpenSSH servers. The same layers also run the other way
round as `sshd` (§1b), the server Indium ships on Harland, built for OpenSSH
clients.

## 1. Layers

All layers live in `lib/` and none of them calls a syscall; the one
exception is `lib/linux/`, the Linux platform glue (connect and host-key
settling, key files, the agent socket, the terminal, and `exec.ritz`'s
command channel) that `ssh`, `scp` and deckard's ssh transport share. Bytes cross the
library boundary as `Span<u8>` (`[u8]`); a layer never holds a raw pointer it
did not receive as a slice. Allocation is bounded by the input: every length
read from the wire is checked against both the remaining input and a cap
before anything is allocated or looped over.

| Layer | Module | RFC | Input | Output |
|---|---|---|---|---|
| Wire codec | `wire.ritz` | 4251 | bytes | typed values, `WireError` |
| Key formats | `keys.ritz` | 4253 §6.6, 4251 §6.6 | OpenSSH key blobs | `PublicKey`, `PrivateKey`, fingerprints |
| Transport | `transport.ritz` | 4253, 8731, 5656 | bytes, KEX messages | packets, `TransportEvent` |
| Userauth | `userauth.ritz`, `userauth/` | 4252, 4256, 8332, 8709 | packets | `AuthEvent`, requests |
| Connection | `connection.ritz` | 4254 | packets | `ChannelEvent`, channel data |

Each layer above the wire codec is a **state machine** with the same shape:

- `feed(self: @&T, input: [u8]) -> Result<(), LayerError>` appends bytes and
  advances as far as whole messages allow. A partial message is retained, not
  re-parsed.
- a `next(self: @&T) -> Option<Event>` that yields completed events until it
  returns `None`.
- `take_output(self: @&T, out: [u8]) -> i64` (or a queue drained by the
  driver) for bytes the layer wants sent. The lower layer never writes to the
  socket itself.

### Wire codec (`wire.ritz`)

RFC 4251 §5 types: `byte`, `boolean`, `uint32`, `uint64`, `string` (a
length-prefixed byte run), `mpint` and `name-list`. A `Reader` over a
`Span<u8>` checks each read against the remaining length and returns
`WireError.Truncated` rather than reading past the slice; a `Writer` appends
into a caller-provided buffer and returns `WireError.Full` when it does not
fit. Known enums (message numbers, disconnect reasons) have `from`/`name`
methods so an unknown wire value is a handled case, not a default.

### Key formats (`keys.ritz`)

The RFC 4253 §6.6 public-key blob (`string algorithm, string key`) and the
OpenSSH private-key format. A host key is verified as bytes against
`known_hosts` **before** it is parsed into a curve point, so a malformed key
is rejected at the boundary.

### Randomart (`randomart.ritz`)

`ssh-keygen -l -v` draws the drunken-bishop picture: a 17×9 field walked by
the two low bits of each SHA-256 byte of the key blob (bit 0 moves left or
right, bit 1 up or down, clamped to the field), with the start cell marked
`S` and the end cell `E`. The symbol table is `" .o+=*BOX@%&#/^SE"`: a visit
count saturates at `^` (index 14), so a count never collides with the `S`/`E`
slots, and `E` wins when the walk ends where it began. The output is
byte-identical to OpenSSH's: `test/test_randomart.ritz` pins the two
saturation boundaries and a returning walk with fixed key fixtures, and the
random-key parity test in `test/test_ssh_keygen.ritz` covers the rest.

### Transport (`transport.ritz`)

Version exchange (RFC 4253 §4.2), binary packet protocol (§6), algorithm
negotiation (§7.1), key exchange, `NEWKEYS`, rekeying, and the strict-KEX
sequencing of RFC 4253 as amended by OpenSSH's `kex-strict-*-v00@openssh.com`
(CVE-2023-48795, "Terrapin"). It produces `TransportEvent.KeyEstablished`,
`.Packet`, `.Disconnect`, `.NeedRekey`.

### Userauth (`userauth.ritz`)

The state machine is `userauth.ritz`; beside it, `userauth/requests.ritz`
encodes what the client sends, `userauth/messages.ritz` parses what the
server sends, `userauth/identity.ritz` holds the publickey identities and
signs with them, and `userauth/options.ritz` the method order.

RFC 4252 methods over the `ssh-userauth` service: `publickey` (signed by a
local key or by the `Agent` trait), `password`, and RFC 4256
`keyboard-interactive`, with RFC 8308 `ext-info` / `server-sig-algs`. `none`
is used only to probe the server's method list. RFC 8332 (`rsa-sha2-256/512`)
and RFC 8709 (`ssh-ed25519`) fix which signature algorithm may sign a
public-key authentication request.

Methods are tried as OpenSSH's client tries them: in the
`PreferredAuthentications` order (default `publickey,keyboard-interactive,
password`), skipping any the server's FAILURE does not list. A method with
nothing left to send (no more identities, or `NumberOfPasswordPrompts` tries
used) is disabled, and a FAILURE with a different method list, as after a
partial success, starts the order again. `BatchMode` disables the two
prompting methods. The layer never prompts itself: `password` raises
`AuthEvent.PasswordNeeded` and `keyboard-interactive` raises
`AuthEvent.InfoRequest`, and the driver answers through the `Tty` trait with
`answer_password`, `answer_info` or `decline`. A `PASSWD_CHANGEREQ` ends
authentication with `PasswordChangeRequested`; password change is not
supported.

### Connection (`connection.ritz`)

RFC 4254 channels: open/confirm/failure, window adjust, data, extended data,
EOF and close, plus global and channel requests. The client offers `session`
only; `direct-tcpip` and forwarding are out of scope (§6). `Connection`
(`connection.ritz`) takes one message payload at a time from the transport
and queues payloads and `ChannelEvent`s; the codec is
`connection/messages.ritz`, pty-req's terminal modes `connection/modes.ritz`
and the exit mapping `connection/exit.ritz`. `Client` (`client.ritz`) routes
packets to it once userauth succeeds.

- **Requests:** `exec`, `shell` and `pty-req` ask for a reply and report
  `RequestDone`; `env`, `window-change` and `signal` ask for none, as
  OpenSSH's don't. Only `LANG` is passed by default.
- **Flow control:** each session grants a 2 MiB window and a 32 KiB maximum
  packet (OpenSSH's defaults) and returns what arrived in one
  `WINDOW_ADJUST` once half the window is used. Data the caller writes waits
  in the channel until the peer's window and maximum packet admit it; EOF
  goes after the last byte. A peer that sends past its window, or a packet
  past our maximum, is a protocol error.
- **Closing:** each side's CLOSE is sent once; the channel is released when
  both have crossed, in either order. Our `close` drops unsent data.
- **Exit:** `exit-status` is the client's exit code (modulo 256);
  `exit-signal` is 128 + the signal's number, or 255 for a signal RFC 4254
  does not list.
- **Global requests:** `keepalive@openssh.com` is acknowledged; any other
  that wants a reply gets `REQUEST_FAILURE`. A channel the server opens
  towards us is refused.

## 1a. scp

`scp` runs `scp -t` (an upload) or `scp -f` (a download) on the server over
the same exec channel `ssh host command` uses, and speaks the legacy scp
protocol (RFC 4254 carries it; OpenSSH documents it in `scp.c`). The
protocol is a lock-step exchange of control lines (`C0644 5 name`,
`D0755 0 name`, `E`) and file bytes, each answered by a status byte: 0 for
yes, 1 or 2 plus a message line for a warning or a fatal error.

- `scp.ritz` is the sans-IO codec: `Sink` (the receiving end, which holds a
  header until the caller accepts or refuses it), `ReplyReader` (what a
  sender is told back), the header formatter and the remote command line.
- `scp_transfer.ritz` is the engine both binaries run: an `Upload` reads
  local files and sends a chunk only when nothing it wrote still waits for
  the peer's window; a `Download` writes what arrives. It does only file I/O
  through ritzlib, so it is the same on Linux and Harland.
- `scp_cli.ritz` parses `[-P port] [-i key] [-o option] [-r] [-q] [-v]
  source... target` and the `[user@]host:path` ends.
- The hosted `scp` shares `remote.ritz` with `ssh` (known_hosts, agent, key
  files, config); `scp.harland` is `ssh.harland.exec`'s channel (§2) with a
  transfer on it.

A hostile server is held to the directory the user named: a name that holds
a slash, or is `.` or `..`, ends the transfer, a status message's control
bytes are replaced before they are printed, and a control line is capped at
4 KiB. The exit code is the remote scp's, or 1 when it was happy but a file
was skipped or the stream ended mid-file.

## 1b. sshd

`lib/server/` is the server side of the same layers, sans-IO like the client
and tested the same way: the tree's own client logs in to it through memory
(`test/test_server.ritz`).

| Layer | Module | Role |
|---|---|---|
| Transport | `server/transport.ritz` | sends its version and KEXINIT first, answers KEX_ECDH_INIT with a reply signed by the ed25519 host key, answers every client-started rekey |
| Userauth | `server/userauth.ritz` | `publickey` with `ssh-ed25519` only; PK_OK to a query for a key the account holds; FAILURE to everything else |
| Session | `server/channel.ritz` | one `session` channel: `pty-req`, `shell`, `exec`, `window-change`; output paced by the client's window |
| Facade | `server/server.ritz` | `serve`, `feed`/`advance`/`take_output`, `ServerEvent`s, `write`, `exit` |

- **Algorithms** are the client's list (§3) with one host-key type,
  `ssh-ed25519`. Strict KEX is required both ways: a client that does not
  offer `kex-strict-c-v00@openssh.com` is refused (`negotiate_server`).
- **Who may log in** is the platform's `Accounts` trait: a user name and a
  key blob in, yes or no out. The Harland binary answers from authd's
  accounts and the user's `~/.ssh/authorized_keys`; root never logs in.
  There is no password or keyboard-interactive method, and the `none` probe
  is answered with FAILURE naming `publickey`.
- **Attempts are capped**: after `MAX_AUTH_ATTEMPTS` (6, OpenSSH's
  MaxAuthTries) refused attempts the server sends DISCONNECT
  `NO_MORE_AUTH_METHODS_AVAILABLE`. Each refusal is an `AuthRefused` event so
  the driver can log it and throttle the peer's address.
- **Nothing of the connection protocol is taken before login**: a message
  numbered 80 or more ends the connection.
- **One session per connection.** A second `session`, any other channel
  type, `subsystem` and X11 forwarding are refused. TERM is capped at
  64 bytes, a command at 16 KiB and a dimension at 4096.
- **Exit**: `exit(status)` sends `exit-status`, EOF and CLOSE once the
  output the client's window held back has gone.
- **A login has a job of its own** (`src/sshd_jobs.ritz`), made once its user
  has authenticated. svcd is told whose session it is before the program
  starts, and that it is over once the job has ended. Every way out of a
  connection ends the job, and with it whatever the login left running:
  nothing started over ssh outlives its connection. A client that vanishes
  without closing its TCP connection is noticed by netd's keepalive, within
  two minutes.
- **A forwarded agent is sshd's, not the session's.** sshd takes
  `auth-agent-req@openssh.com` and tells the session nothing of it. It opens
  an agent channel only to have a key of `/var/lib/sshd/elevate_keys` approve
  a `sudo` of the session (`lib/server/elevate.ritz`,
  `lib/server/agent_channel.ritz`), one at a time, and closes it after. The
  design is prism's `docs/ELEVATION.md`, "Over ssh".

## 2. Platform traits

Five traits isolate the platform, plus a sixth for the local authentication
agent and a seventh, `Console`, for the terminal an interactive shell runs on. Each layer that needs one takes it as a generic bound
(`<S: SocketStream>`); there are no trait objects, so the binary
monomorphises the stack once for the platform it targets.

```text
trait SocketStream
               fn recv_into(self: @&Self, buf: @&Vec<u8>, max: i64) -> Result<i64, Errno>
               fn recv_within(self: @&Self, buf: @&Vec<u8>, max: i64, wait_ms: i32) -> Result<i64, Errno>
               fn send_all(self: @&Self, data: Span<u8>) -> Result<i64, Errno>
               fn close(self: @&Self)
trait Tty      fn show(self: @&Self, text: StrView)
               fn read_line(self: @&Self, prompt: StrView, echo: bool) -> Result<Secret, TtyError>
trait Clock    fn monotonic_ms(self: @&Self) -> u64
trait Rng      fn fill(self: @&Self, buf: [u8]) -> Result<(), CryptoError>
trait KeyStore fn known_host(self: @&Self, host: StrView, port: i64) -> Option<PublicKey>
               fn remember_host(self: @&Self, host: StrView, port: i64, key: @PublicKey) -> Result<(), KeyStoreError>
trait Agent    fn sign(self: @&Self, key: @PublicKey, data: [u8]) -> Result<Signature, AgentError>
trait Console  fn enter_raw(self: @&Self) -> bool
               fn restore(self: @&Self)
               fn read_typed(self: @&Self, buf: @&Vec<u8>, max: i64, wait_ms: i32) -> Typed
               fn size(self: @&Self) -> TermSize
               fn term(self: @&Self) -> StrView
```

`Console` is what `lib/driver.ritz`'s pty session needs: with no command, or
under `-t`, `run_client` asks for a pty (the console's TERM and size), takes the console raw once the session is accepted, and alternates short
waits on the socket (`recv_within`) and the keyboard (`read_typed`),
forwarding typed bytes through the `~` escapes and sending a window-change
when `size` changes. It restores the console on every path out. The Linux
binary has its own poll(2) session (`src/session.ritz`) and does not use it.

`Agent` is the client's *local* authentication agent (`$SSH_AUTH_SOCK`): it
signs a public-key authentication request with a key the agent holds, so the
private key never enters the client's memory. It is not an agent server, and
the client does not forward the agent to the far side (§6).

| Platform | SocketStream | Tty | Clock | Rng | KeyStore | Agent |
|---|---|---|---|---|---|---|
| Linux | `lib/linux/socket.ritz` for the exec channel; `src/main.ritz` drives `ritzlib.net`'s `Socket` directly | `ritzlib.term` | `ritzlib.time` | `cryptosec.random` | `~/.ssh/known_hosts` via `ritzlib.fs` | the `$SSH_AUTH_SOCK` UNIX socket |
| Harland | `libnet.TcpStream` through netd (`lib/harland/net.ritz`) | the console (`lib/harland/tty.ritz`) | `ritzlib.timer` | `getrandom` | `~/.ssh/known_hosts` via `ritzlib.fs` | none: `AgentError.Unavailable` |

A program that needs one remote command as a byte pipe (deckard's ssh
remotes) imports `ssh.linux.exec` or `ssh.harland.exec`: each reaches the
host its own way (ssh_config and `~` alike, the socket, RNG and terminal its
platform's) and hands the connection to `ssh.exec`'s `ExecSession`, which
settles the host key through `ssh.host_check`, authenticates and carries the
command's stdin, stdout and exit status, or an scp transfer. `scp` on
Harland is that channel with a transfer on it.

The test fakes are the second implementation each trait earns its place on
(§5): a scripted socket, a recording terminal, a fixed clock, a seeded Rng and
a scripted agent.

## 3. Algorithm set

Negotiation order is best first; the client sends these name-lists and
refuses a server that offers no algorithm it can use. SHA-1 constructions
(`ssh-rsa`, `hmac-sha1`, `diffie-hellman-group1/14-sha1`) are not offered and
not accepted.

**KEX**
1. `curve25519-sha256` (RFC 8731)
2. `curve25519-sha256@libssh.org`
3. `ecdh-sha2-nistp256` (RFC 5656)
4. `ecdh-sha2-nistp384`
5. `diffie-hellman-group14-sha256` (RFC 8268)

Pseudo-methods: `ext-info-c` (RFC 8308) and `kex-strict-c-v00@openssh.com`.

**Strict KEX is required.** The client sends `kex-strict-c-v00@openssh.com`
and, if the server's KEXINIT does not offer `kex-strict-s-v00@openssh.com`,
**refuses to continue**: it sends a `Disconnect` and returns
`SshTransportError.StrictKexUnavailable`. With strict KEX negotiated, the first
key-exchange message must be `SSH_MSG_KEX_ECDH_INIT`, no IGNORE/DEBUG/unknown
message may appear inside the key exchange, and the sequence number is reset
on `NEWKEYS`; any violation disconnects.

**Host key**
1. `ssh-ed25519` (RFC 8709)
2. `ecdsa-sha2-nistp256` (RFC 5656)
3. `ecdsa-sha2-nistp384`
4. `rsa-sha2-512` (RFC 8332)
5. `rsa-sha2-256`

**Cipher**
1. `chacha20-poly1305@openssh.com`
2. `aes256-gcm@openssh.com`
3. `aes128-gcm@openssh.com`
4. `aes256-ctr`
5. `aes192-ctr`
6. `aes128-ctr`

**MAC** (used only with a non-AEAD cipher)
1. `hmac-sha2-512-etm@openssh.com`
2. `hmac-sha2-256-etm@openssh.com`
3. `hmac-sha2-512`
4. `hmac-sha2-256`

**Compression:** `none` only. zlib is not offered.

**Userauth:** `publickey` (`ssh-ed25519`, `ecdsa-sha2-nistp256`,
`rsa-sha2-512`), `keyboard-interactive`, `password`, `none`. `password` and
`keyboard-interactive` are full methods, not fallbacks.

Every construction is the cryptosec idiomatic API (fixed arrays and slices,
`Result`): no layer is built on a `*u8` + length function.

## 4. Threat model

The attacker is on the network (can read, drop, reorder, inject) and may run
a malicious server. They are not assumed to control the client's machine.

- **Host key: TOFU with a hard failure.** A first contact pins the host key
  and records it in `known_hosts`. A later mismatch is **fatal**: the client
  disconnects and reports `HostKeyMismatch`; it never silently accepts, and
  never prompts when stdin is not a terminal. Accepting a changed key needs an
  explicit, separate user action outside this client.
- **Packet framing is bounded before use.** `packet_length` is capped
  (`MAX_PACKET_LEN`, 256 KiB) and checked for the blocksize and the 4-byte
  length field before allocation; a packet that does not fit is a protocol
  error. Every `string`/`name-list`/count from the wire is length-checked
  against the remaining bytes.
- **Secrets are zeroed on drop.** Keys and shared secrets are cryptosec
  `Ed25519SecretKey`, `X25519Secret`, `SharedSecret` and AEAD key types, whose
  `Drop` wipes them; session keys live in the same kinds of type.
  A password or keyboard-interactive answer lives only in a `Secret`
  (`lib/secret.ritz`): fixed capacity, so it is never reallocated into a
  stale copy, wiped on drop, and with no way to print it. The request that
  carries it is built to its exact size in a `Secret` too, and the cipher
  wipes its plaintext staging buffer after sealing. Server text shown at a
  prompt has its control bytes replaced, so a server cannot drive the
  terminal.
- **Tag and MAC checks are constant-time.** `open` returns `Result` and the
  tag comparison is constant-time inside cryptosec (`mem_eq`); a failed tag
  leaves the plaintext buffer untouched. Host-key fingerprints compare in
  constant time too.
- **The client forwards no agent.** `session` only; agent forwarding and
  port forwarding are not implemented in it (§6), and an unknown request is refused
  (`SSH_MSG_CHANNEL_FAILURE`), never ignored into success.
- **Strict KEX** (§3) closes the prefix-truncation attack class; without it
  the client refuses the connection.

## 5. Test strategy

- **Unit: recorded transcripts with fixed randomness.** Every sans-IO layer
  is driven from hex fixtures captured from a real session: handshake
  messages, encrypted packets and channel exchanges. `Rng`, `Clock` and the
  socket fakes are deterministic, so a test asserts the exact bytes a layer
  emits, not just that it "works". Key-exchange fixtures are the published
  RFC vectors (RFC 8731, 5656, 8032) and the cryptosec idiomatic-API vectors.
- **Integration: a throwaway OpenSSH `sshd` on 127.0.0.1.** The test starts a
  local `sshd` with a generated host key on a scratch port and connects to
  it. It is hermetic: nothing leaves the host and no external host is
  contacted. Our built `ssh` logs in with a key file and through a real
  `ssh-agent` with no `-i`, runs a command and returns its exit status, gives
  a raw-tty shell on a pty (window change, `~?`, `~.`), asks on first contact
  with the key's SHA256 fingerprint and records it, and refuses a changed
  key. A non-root sshd can verify no one's password, so password and
  keyboard-interactive are proved against it only to the server's FAILURE
  answer; a password that logs in is the manual acceptance below. If no
  `sshd` binary is present the test is **skipped with a stated reason** — it
  is never reported as passed. A local `ssh`/`sshd`
  invocation passes `-F /dev/null` so a developer's own config cannot change
  what the test exercises.
- **Guest: the shipped Harland `/bin/ssh` against the same sshd.**
  `tools/test_ssh_boot.sh` packs the harness's user key in the Indium image,
  boots Harland with a translating network, and connects to the host at
  slirp's `10.0.2.2`. Init's `run=` mode proves the handshake and an `id`
  command round-trip on COM1; a Prism boot proves the same in a prismterm,
  that `ssh` with no command gives a remote shell that runs a typed line and
  returns to rzsh on `exit`, and that two wrong passwords and Ctrl-C at the
  prompt end in `Permission denied` and exit 255. Its image is packed with a
  `known_hosts` naming the server.
  `tools/test_ssh_shell_boot.sh` starts from nothing at `make shell`'s
  prompt: `/bin/ssh-keygen` makes the key, `StrictHostKeyChecking=accept-new`
  records the server's, `uname -a` and a command's exit status come back, and
  an unknown or a changed host key is refused with 255.
- **Manual acceptance outside CI: `test.rebex.net` and `git@github.com`.**
  `test.rebex.net` (user `demo`, password `password`) exercises password and
  keyboard-interactive authentication, an `exec` command and an interactive
  `shell` against a server that is not OpenSSH. `git@github.com` exercises
  `publickey` authentication with an `ssh-ed25519` key. A human runs these by
  hand; they are never in CI and never gate a merge. The runs and their
  output are in [ACCEPTANCE.md](ACCEPTANCE.md).
- **Failure paths have tests.** A bad tag, a short packet, a changed host key,
  a missing strict-KEX offer and a truncated name-list each have a test that
  reaches the error.

## 6. Out of scope

- In the server: password and keyboard-interactive authentication, host
  keys other than ed25519, more than one session per connection, and
  server-started rekeys (the client starts them).
- **Agent server** (`SSH_AUTH_SOCK` serving), agent forwarding by the client,
  and handing a session the agent its client forwarded.
- **Port forwarding**: `direct-tcpip`, `tcpip-forward`, remote forwarding.
- **sftp** and the SFTP subsystem. `scp` speaks the legacy protocol (§1a); `-p` (preserved times), `-3`, `-l`, `-S` and remote-to-remote copies are not offered.
- **Post-quantum KEX** `mlkem768x25519-sha256` (its own later card).
- **zlib compression**.
