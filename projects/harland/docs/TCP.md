# Harland TCP

| | |
|---|---|
| Status | Draft |
| Audience | Harland network service |
| Seat | The TCP core is a pure library in `netstack`; `/bin/netd` drives it. |

This is the design for the TCP milestone named but not drawn in
[`RING2_NET.md`](RING2_NET.md) "TCP". That section keeps the first-cutover
status and the service's place in the stack; this document decides the
layout, the app ABI, the buffers, the timers, the random values and the
`libnet` calls every later TCP card builds on. Where a later card and this
document disagree, this document wins and is fixed in the same commit.

The wire format, the checksum and the option set are
`netstack/src/tcp/segment.ritz`; that file's header is the normative list
of the fields and options it carries.

## 1. Layout

The core is sans-I/O. It reads bytes, states and a clock value, and returns
what to send and what to tell the app. It never calls a syscall, reads a
clock, draws a random number, allocates, or touches a NIC. That is what
lets netd, the host tests and a later Linux port compile the same code, on
the `netstack/` leaf-package pattern (no kernel imports, no ritzlib
imports).

| Path | Contents | Card |
|---|---|---|
| `netstack/src/tcp/segment.ritz` | The segment codec: header, options, the IPv4 pseudo-header checksum, sequence arithmetic | #5144 (T1) |
| `netstack/src/tcp/conn.ritz` | One connection's RFC 9293 state machine, and `on_segment` / `on_timer` / `on_app` | T2 |
| `netstack/src/tcp/table.ritz` | The connection table: 4-tuple lookup, listeners, ephemeral-port assignment | T2 |
| `net_abi/src/app.ritz` | The stream request and event kinds (section 2) | T3 |
| `libnet/src/tcp.ritz` | `TcpStream` and `TcpListener` over the app exchange (section 6) | T3 |

The state machine never blocks and never owns a thread. Its three entry
points are pure functions of the connection's state, the input and the
current time:

```ritz
# One received segment, from ipv4_parse's protocol 6.
pub fn on_segment(self: @&Conn, seg: @Segment, now_ms: u64) -> Actions

# Every timer due at now_ms: RTO, delayed ACK, TIME_WAIT, keepalive.
pub fn on_timer(self: @&Conn, now_ms: u64) -> Actions

# One decoded app request (APP_CONNECT, APP_WRITE, ...).
pub fn on_app(self: @&Conn, cmd: AppCommand, now_ms: u64) -> Actions
```

`Actions` is a fixed-capacity value owned by the caller, not a `Vec`:
`MAX_ACTIONS_PER_CALL` outgoing `Reply`s and `MAX_EVENTS_PER_CALL` app
events, each with a count. A `Reply` says which flags to set, which
sequence bytes it covers, which bytes of the send ring it carries and
which options to emit; netd serialises each one with
`Segment.write_to` and hands it to IPv4. An `Event` is an `AppDesc`-sized
record for the app exchange. The bounded shape is deliberate: the core
runs in netd, which has no allocator, so a burst can never make it grow.

`netd` owns the loop and the IPv4 protocol 6 arm (`RING2_NET.md`
"Polling on a dedicated core"): it parses the segment, finds the
connection in the table, calls the entry point, serialises the replies,
and posts the events. The table call is `table.on_segment(seg, src, dst,
now_ms) -> Actions`, so a segment for no connection is dropped in one
place.

Two inputs the core cannot invent are passed in through traits, and the
trait has two implementations: netd's and a test's fake, which is how the
state machine is tested on the host.

```ritz
# Monotonic milliseconds. netd reads CLOCK_MONOTONIC; a test advances it.
pub trait Clock
    fn now_ms(self: @Clock) -> u64

# A 32-bit random value. netd reads GetRandom (#5121); a test seeds a
# deterministic sequence.
pub trait Rng
    fn next_u32(self: @&Rng) -> u32
```

The traits are thread-like objects (`Rng.next_u32()` changes its own
state), so `on_connect` takes `@&Rng`; the clock is read-only.

## 2. App ABI

The app exchange is `net_abi`'s `AppDesc`, unchanged: kind, id, handle,
port, status, addr, length and arena offset. Stream requests and events
are new kinds on the same records and the same two rings; no new syscall
and no new mapping is introduced.

Requests, app to service:

| Kind | Value | Meaning |
|---|---|---|
| `APP_CONNECT` | 6 | Already reserved by `net_abi.app`. The addr and port are the peer; the reply is `EV_CONNECTED` or `EV_ERROR`. |
| `APP_WRITE` | 7 | Already reserved. Handle plus arena bytes; `EV_WRITABLE` repeats the notice when the window reopens. |
| `APP_LISTEN` | 8 | Bind and listen on the port, with a backlog; the reply is `EV_BOUND` and the handle is the listener. |
| `APP_ACCEPT` | 9 | Take the next completed connection of a listener; the reply is `EV_ACCEPTED`, whose handle and addr are the stream and the peer. |
| `APP_SHUTDOWN` | 10 | Half-close: no more app bytes, emit FIN; the reply is `EV_CLOSED` when the send side and the peer's are done. |

Events, service to app:

| Kind | Value | Meaning |
|---|---|---|
| `EV_STREAM` | 21 | Already reserved. In-order bytes for a stream handle, in the arena. |
| `EV_CONNECTED` | 22 | The handshake completed; the handle is the stream. |
| `EV_ACCEPTED` | 23 | A stream from a listener; handle, peer addr and port. |
| `EV_WRITABLE` | 24 | The peer advertised window reopened; the app may write again. |
| `EV_EOF` | 25 | The peer's FIN was received and acknowledged, after every byte before it was posted in order. |

A failure is `EV_ERROR` with a negative status, the same `Errno` numbers
`RING2_NET.md` uses elsewhere:

| Status | Meaning |
|---|---|
| `-104` | Reset (`ECONNRESET`): a valid RST dropped the connection |
| `-110` | Timed out (`ETIMEDOUT`): the handshake or a retransmit gave up |
| `-111` | Refused (`ECONNREFUSED`): a RST answered our SYN |
| `-113` | Unreachable (`EHOSTUNREACH`): IPv4 has no next hop |

`libnet` maps these to its `NetError`, so a ring-3 caller never sees a
number.

An accepted stream is a new handle on the listening attachment. Handles
start at 1, are never reused within an attachment, and belong to that
attachment only; a request id or handle from another attachment is
rejected as the UDP path already rejects one. A listener with a full
backlog refuses new SYNs (no SYN-ACK); it does not queue unboundedly.

## 3. Buffers

Two byte areas, both private to netd, both fixed at boot; no connection
allocates after the table is built.

**Send.** Each connection owns a `SND_CAP`-byte ring (default 32 KiB)
holding application bytes not yet acknowledged. `APP_WRITE` is accepted
for at most the free space in that ring; the rest of that request is not
consumed and the app retries after `EV_WRITABLE`. The sender segments
from the ring to the minimum of the link MTU and the peer MSS, after the
TCP, IPv4 and Ethernet headers, as `RING2_NET.md` requires. Bytes leave
the ring only when an ACK covers them; retransmission rereads the ring at
the same sequence offset, so no copy is kept for the wire.

**Receive.** The core does not buffer out-of-order data. It accepts only
the next in-order bytes and copies them into the app's event arena as one
or more `EV_STREAM` slots. A gap is answered with a duplicate ACK carrying
SACK blocks (when SACK-permitted), and the peer retransmits. The
advertised window is the free receive space, which opens when the app
consumes event slots (`read_idx` advances), not when a segment arrives,
exactly as `RING2_NET.md "TCP"` states. `RCV_CAP` (default 32 KiB) bounds
the bytes posted to the app but not yet consumed; the event ring's
2048-byte slots hold the actual bytes.

Per-connection caps are `SND_CAP` and `RCV_CAP`; the table cap is
`MAX_CONN = 16` connections plus listeners. The static worst case is
`MAX_CONN * (SND_CAP + RCV_CAP)`, about 1 MiB of accounting (receive bytes
physically live in the app arenas). An attachment that stops consuming
fills its event ring, the window closes at zero and the peer stalls; the
service, other connections and the rest of netd keep running.

## 4. Timers

There is no timer thread. netd's pinned loop (`RING2_NET.md "Polling on a
dedicated core"`) calls `table.on_timer(now_ms)` once per turn, before it
sleeps; the call returns the actions of every timer that is due. A
connection carries one `next_deadline_ms` for the timer that matters now,
because `MAX_CONN` is 16 and a linear scan of the table is a few
nanoseconds. A timer wheel or a min-heap buys nothing at this size and
costs code and memory the kernel does not need; if `MAX_CONN` grows past
a few hundred, revisit this paragraph.

The timers, each rescheduled by the state machine:

- **RTO.** Retransmit the oldest unacknowledged segment. The initial RTO
  is 1 s (RFC 6298), doubled on every retransmit up to 60 s, and the
  connection gives up after a bounded number of tries with `EV_ERROR`
  `-110`. RFC 6298's clock granularity and Karn's rule (never time a
  retransmitted segment) apply.
- **Delayed ACK.** 40 ms, or every second full segment, whichever first
  (RFC 1122).
- **SYN retransmit.** The same RTO schedule around the handshake; expiry
  fails the connect.
- **TIME_WAIT.** 2 * MSL = 2 minutes after the active close completes
  (RFC 9293). The 4-tuple is not reusable until it expires.
- **Keepalive.** A connection with no traffic for `KEEPALIVE_IDLE` (2 h)
  probes; a configurable startup value is not part of this milestone.

netd converts a wake into `now_ms` and calls `on_timer`; every action it
returns is sent before the next sleep, so a timer never waits for traffic.

## 5. ISNs and ephemeral ports

Both come from `Rng`, which netd fills from GetRandom (#5121; a syscall
whose bytes are the kernel's CSPRNG). The core never reads the generator
directly, so a host test seeds a fixed sequence.

**Initial sequence numbers** follow RFC 6528's shape: a per-boot 64-bit
secret key, a 4-microsecond monotonic timer, and a keyed hash of the
connection's 4-tuple:

```text
ISN = M + F(local_ip, local_port, remote_ip, remote_port, secret)
```

`M` is the clock's `now_ms * 250` (one tick per 4 µs), truncated to 32
bits. `F` is a small keyed hash over the five words; it only has to make
the ISN unpredictable to an off-path attacker, not be cryptographic.
GetRandom supplies the key once at startup. The same scheme seeds the
ephemeral-port search.

**Ephemeral ports** follow RFC 6056's simple randomized-start, sequential
scan: draw a start in `49152..=65535`, then scan for a port whose 4-tuple
is free (no live connection, no listener, no TIME_WAIT for that peer).
The scan wraps once; a full range fails the connect with `EV_ERROR`
`-110`. The range never includes 67 or 68, the DHCP client's, as
`netstack.app` already fixes for UDP.

## 6. libnet API

The ring-3 surface is `libnet` over the app exchange, not a socket
syscall, on the same calls `RING2_NET.md "Userspace interface"` already
names. Text and bytes are spans; nothing takes a status code or an
out-param (STANDARD.md S-RESULT-1, S-PTR-1).

`libnet` never blocks, the same as its datagram calls: a call that needs
the service's answer and has not got it returns `Ok(None)`, the caller
waits on the attachment's `DATA` and calls again. Pending is not an error,
so it is an `Option`, not a `NetError`.

```ritz
# A TCP endpoint address: an IPv4 address and a port.
pub struct SocketAddr
    addr: [4]u8
    port: u16

# Why a stream call failed.
pub enum NetError
    NoDev                            # no network service attached
    Refused
    Reset
    TimedOut
    Unreachable
    Closed                           # the peer closed, or this side half-closed
    Io                               # the exchange ring failed validation

pub struct TcpStream
    # handle, the exchange it was opened on, and its peer
    ...

impl TcpStream
    # Connect to addr; Ok(None) while the handshake is still in flight.
    pub fn connect(ex: @&NetExchange, addr: SocketAddr) -> Result<Option<TcpStream>, NetError>
    # The next in-order bytes, at most buf.len. Ok(Some(0)) is EOF,
    # Ok(None) is nothing available yet.
    pub fn read(self: @TcpStream, buf: [u8]) -> Result<Option<i64>, NetError>
    # Queue bytes; Ok(n) is the bytes accepted, less than len when the
    # window or the request ring is full. write takes one arena slot,
    # write_all fills the ring.
    pub fn write(self: @TcpStream, bytes: [u8]) -> Result<i64, NetError>
    pub fn write_all(self: @TcpStream, bytes: [u8]) -> Result<i64, NetError>
    # Half-close: no more writes; reads drain what the peer already sent.
    # Ok(None) while the request ring is full.
    pub fn shutdown(self: @TcpStream) -> Result<Option<()>, NetError>
    # The remote end of this stream.
    pub fn peer(self: @TcpStream) -> SocketAddr

pub struct TcpListener
    ...

impl TcpListener
    pub fn bind(ex: @&NetExchange, addr: SocketAddr) -> Result<Option<TcpListener>, NetError>
    # The next completed connection. Ok(None) until one completes; the
    # caller waits on DATA and calls again.
    pub fn accept(self: @TcpListener) -> Result<Option<TcpStream>, NetError>
```

`read` returns `Ok(Some(0))` at end of stream, the POSIX byte-stream
convention, because zero is a real answer and not a failure. `write`
returning less than `bytes.len` is the window or the request ring being
full, and the caller waits for `EV_WRITABLE`; it is not an error.
`accept` returns the next completed connection, and `peer()` names its
remote end. Dropping a stream or a listener publishes `APP_CLOSE` for its
handle, best effort: a drop cannot wait on a full request ring, and the
service reaps every handle when the attachment detaches.

No HTTP, TLS or DNS is defined here. DNS stays an application on UDP, as
`RING2_NET.md` already says.

## 7. Out of scope

IPv6, TCP Fast Open, ECN negotiation and marking (ECE/CWR are carried as
header bits and otherwise ignored), and BBR are later work. Congestion
control in this milestone is RFC 5681 (slow start, congestion avoidance,
fast recovery) with NewReno's fast-retransmit heuristic; SACK is used for
retransmission hints, not for a SACK loss-recovery algorithm.

## References

- [`RING2_NET.md`](RING2_NET.md) "TCP", "Ring-3 app exchange", "Userspace
  interface", "Polling on a dedicated core"
- `projects/harland/netstack/src/tcp/segment.ritz` — the codec this design
  builds on
- `projects/harland/net_abi/src/app.ritz` — `AppDesc`, the request and
  event kinds
- `projects/harland/libnet/src/` — the ring-3 calls over the exchange
- RFC 9293 (TCP), RFC 6298 (RTO), RFC 1122 (delayed ACK), RFC 5681
  (congestion control), RFC 2018 (SACK), RFC 7323 (window scale and
  timestamps), RFC 6528 (ISNs), RFC 6056 (ephemeral ports)
