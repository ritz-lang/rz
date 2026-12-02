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
| `netstack/src/tcp/rto.ritz` | The RFC 6298 RTO estimator (section 4) | T7 |
| `netstack/src/tcp/congestion.ritz` | The `Congestion` trait and NewReno (section 7) | T7 |
| `netstack/src/tcp/sack.ritz` | Sequence-range sets: the receiver's SACK blocks and the sender's scoreboard | T8 |
| `netstack/src/tcp/table.ritz` | The connection table: 4-tuple lookup, the RST for no connection, listeners, ephemeral-port assignment | T2 (T3 adds accept) |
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
`MAX_REPLIES` (4) outgoing `Reply`s and `MAX_EVENTS` (4) app events, each
with a count. A `Reply` says which flags to set, which sequence bytes it
covers, which bytes of the send ring it carries and which options to emit;
netd turns each into a `Segment` with `Reply.to_segment`, serialises it
with `Segment.write_to` and hands it to IPv4.
`Conn.reply_payload` reads a reply's bytes out of the send ring and
`Conn.event_data` reads an event's bytes out of the receive arena; both
views last until the connection's next entry-point call. An `Event` is an
`AppDesc`-sized record for the app exchange. The bounded shape is
deliberate: the core runs in netd, which has no allocator, so a burst can
never make it grow.

`netd` owns the loop and the IPv4 protocol 6 arm (`RING2_NET.md`
"Polling on a dedicated core"): it parses the segment, finds the
connection in the table, calls the entry point, serialises the replies,
and posts the events. The table call is
`table.on_segment(seg, src, dst, now_ms) -> Routed`; a `Routed` carries the
connection's slot and its `Actions`, because a reply's payload is a view
into that connection's send ring. A segment for no connection gets the
RFC 9293 RST from the same call and needs no slot.

Two inputs the core cannot invent are passed in through traits, and the
trait has two implementations: netd's and a test's fake, which is how the
state machine is tested on the host.

```ritz
# Monotonic milliseconds. netd reads CLOCK_MONOTONIC; a test advances it.
pub trait Clock
    fn now_ms(self: @Self) -> u64

# A 32-bit random value. netd reads GetRandom (#5121); a test seeds a
# deterministic sequence.
pub trait Rng
    fn next_u32(self: @&Self) -> u32
```

The traits are thread-like objects (`Rng.next_u32()` changes its own
state), so the table's active open takes `@&Rng`, which supplies both the
ephemeral port and the ISN; the clock is read-only, and the entry points
take `now_ms` directly.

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
backlog refuses new SYNs (no SYN-ACK); it does not queue unboundedly. The
backlog counts the connections still waiting for the app (half-open and
completed-but-unaccepted), so accepting one frees its place at once.

Independently of the per-listener backlog, a global half-open cap
(`MAX_HALF_OPEN`) bounds the table's SYN-RECEIVED entries across every
listener; a SYN over the cap is dropped with no SYN-ACK. There are no SYN
cookies yet: a flood costs the dropped SYNs, and the cap's slots stay
reserved until their SYN-ACK retransmissions give up or a RST releases
them. This is the flood trade-off the next SYN-cookies milestone removes.

A passive connection's SYN-ACK advertises a zero window until the app
accepts the stream: there is no handle to deliver bytes under yet, and a
per-connection pre-accept buffer would have to repeat the receive window's
accounting. The backlog bounds how many connections can be held this way.
`APP_ACCEPT` opens the window with one ACK carrying the real receive space,
and the peer's data then follows normally; a peer that sends into the
closed window anyway has its segments dropped, unacknowledged, and
retransmitted after accept.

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

**Receive.** In-order bytes are copied into the app's event arena as one
or more `EV_STREAM` slots and `rcv_nxt` advances. A segment that starts
past `rcv_nxt` is kept in a bounded out-of-order queue (`OOO_MAX = 4`
segments of at most `MAX_SEG` bytes); the gap is answered with a
duplicate ACK, and when the missing bytes arrive the queue drains in
order and those bytes are posted too. A queued segment beyond the
advertised window, or an old one wholly below `rcv_nxt`, is dropped and
ACKed. The advertised window is the free receive space, less the bytes
still held in the out-of-order queue, and capped by the free space in the
app's event ring at one MSS a slot: a slot holds one `EV_STREAM` and the
peer is never told it may send bytes the ring cannot take. The
connection's receive cap (`RCV_CAP`, default 32 KiB; `Conn.set_recv_cap`
raises it to `RCV_CAP_MAX`, 1 MiB) bounds the bytes posted to the app but
not yet consumed; the event ring's 2048-byte slots hold the actual bytes.

**Options.** The SYN offers window scaling, timestamps and SACK
(RFC 7323, RFC 2018), as the connection's `TcpOffer` names; each is on
only when the peer's SYN offers it too, and a peer that offers none gets a
plain RFC 9293 connection. The window-scale shift is the smallest that
carries the receive cap in a 16-bit field, fixed by the SYN, so a window
grows past 64 KiB only when the cap is raised before the handshake.
While the out-of-order queue holds data, every ACK carries it as SACK
blocks, the block holding the latest arrival first: four, or three beside
a timestamps option. The sender keeps the peer's blocks in a bounded
scoreboard (`tcp/sack.ritz`).

Per-connection caps are `SND_CAP` (32 KiB) and the reassembly area: the
out-of-order queue (`OOO_MAX * MAX_SEG`) plus the in-order staging arena
(`(OOO_MAX + 1) * MAX_SEG`); the table cap is `MAX_CONN = 32` connections
plus listeners. The static worst case is about 1.5 MiB of accounting
(receive bytes physically live in the app arenas). An attachment that
stops consuming fills its event ring, the window closes at zero and the
peer stalls; the service, other connections and the rest of netd keep
running.

## 4. Timers

There is no timer thread. netd's pinned loop (`RING2_NET.md "Polling on a
dedicated core"`) calls `table.on_timer(now_ms)` once per turn, before it
sleeps; the call returns the actions of every timer that is due. A
connection carries one `next_deadline_ms` for the timer that matters now,
because `MAX_CONN` is 32 and a linear scan of the table is a few
nanoseconds. A timer wheel or a min-heap buys nothing at this size and
costs code and memory the kernel does not need; if `MAX_CONN` grows past
a few hundred, revisit this paragraph.

The timers, each rescheduled by the state machine:

- **RTO.** Retransmit the oldest unacknowledged segment. The initial RTO
  is 1 s (RFC 6298), doubled on every retransmit up to 60 s, and the
  connection gives up after a bounded number of tries with `EV_ERROR`
  `-110`. A segment whose TSval is older than the last one echoed is an
  old duplicate: PAWS drops it and answers with an ACK.
- **Delayed ACK.** At most 200 ms, or every second full segment,
  whichever first (RFC 1122).
- **SYN retransmit.** The same RTO schedule around the handshake; expiry
  fails the connect.
- **TIME_WAIT.** 2 * MSL = 2 minutes after the active close completes
  (RFC 9293). The 4-tuple is not reusable until it expires. A SYN that
  reaches any synchronized state, TIME_WAIT included, is answered with a
  challenge ACK and dropped (RFC 9293 section 3.10.7.4, RFC 5961). RFC
  9293 section 3.6.1's optional reopening directly from TIME-WAIT (MAY-2)
  is not implemented, and neither is the timestamp-option alternative, so
  a new incarnation of the same 4-tuple waits out the 2 MSL. The
  ephemeral-port scan never picks a 4-tuple that is still in TIME_WAIT.
- **Keepalive.** Not in this milestone: an idle connection is left alone
  until the service loop adds the probe.

**The RTO estimator** is `RtoEstimator` (`netstack/src/tcp/rto.ritz`),
RFC 6298 as written: the first sample sets SRTT = R and RTTVAR = R/2,
later ones smooth with alpha 1/8 and beta 1/4, and RTO = SRTT + max(G,
4 * RTTVAR) with G one millisecond, the clock's tick. SRTT and RTTVAR are
kept in microseconds so the fractions survive a millisecond clock. The
connection times one segment at a time, the SYN or SYN-ACK first, and
never one that went out below SND.MAX (Karn), so a backed-off RTO stays
until a segment sent once is acknowledged. A SYN that had to be resent
leaves no sample, and the data phase starts at 3 s (RFC 6298 5.7). With
timestamps the samples come from the echoes instead: every ACK of new
data carries one, and Karn's rule does not apply, since an echo names
the transmission it times (RFC 7323 section 4).

**The minimum RTO is 1 s**, RFC 6298 2.4's value, and
`Conn.set_min_rto` lowers it per connection. Linux uses 200 ms, which
recovers a lost segment faster on a LAN; the cost is spurious
retransmits wherever the peer delays its ACK by up to 200 ms (RFC 1122
allows 500), each one halving the congestion window for nothing.
Timestamps now give netd RTT measurements, but the floor guards against
the peer's delayed ACK, which they don't measure; the
retransmit counters in `/sys/net/tcp` will show whether a LAN workload
needs it; until then the conservative RFC value stands.

netd converts a wake into `now_ms` and calls `on_timer`; every action it
returns is sent before the next sleep, so a timer never waits for traffic.

## 5. ISNs and ephemeral ports

Both come from `Rng`, which netd fills from GetRandom (#5121; a syscall
whose bytes are the kernel's CSPRNG). The core never reads the generator
directly, so a host test seeds a fixed sequence.

**Initial sequence numbers** are drawn from `Rng` in this milestone. The
RFC 6528 shape below lands with the service loop, which owns the per-boot
secret key and the 4-microsecond timer:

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

An app reaches its exchange through `libnet.session`: `attach_exchange()`
is NetAttach then ShmMap and returns a `Session` (the exchange handle and
the mapped region); `wake_exchange(handle, published)` posts `DATA` after
the app published requests, and `park_exchange(handle, ms)` waits for the
service's `DATA`. These are Harland's syscalls, so the module is Harland
only; the calls above stay host-testable against a fake ring.

No HTTP, TLS or DNS is defined here. DNS stays an application on UDP, as
`RING2_NET.md` already says. HTTP is valet's: its Harland build
(`projects/valet/src/harland.ritz`) serves valet's request exchange on a
`TcpListener`, one loop over at most eight streams, and
`tools/test_valet_boot.sh` boots it as `/bin/init` and fetches its page
with host `curl` through QEMU's `hostfwd`, 50 requests at a time.

## 7. Out of scope

IPv6, TCP Fast Open, ECN negotiation and marking (ECE/CWR are carried as
header bits and otherwise ignored), CUBIC and BBR are later work.

**Congestion control** is NewReno (`netstack/src/tcp/congestion.ritz`):
RFC 6928's initial window (ten segments, at most 14600 bytes; one segment
after a lost SYN), RFC 5681 slow start and congestion avoidance with byte
counting, fast retransmit on the third duplicate ACK, and RFC 6582 fast
recovery: duplicates inflate the window, a partial ACK resends the next
hole and deflates it, and the ACK that covers `recover` exits at
min(ssthresh, FlightSize + MSS). A timeout drops the window to one
segment and halves ssthresh the first time. The connection sends no more
than the smaller of the peer's window and cwnd.

The connection reaches the algorithm only through the `Congestion`
trait: it reports each new ACK, each duplicate and each timeout, and is
told when to resend the oldest segment. A second algorithm is a new
`impl Congestion` and a type parameter on `Conn` in place of its `NewReno`
field; netd has no allocator, so the choice is static, not a trait
object.

**SACK loss recovery** rides on NewReno's loss signal. When it asks for a
resend (the third duplicate ACK, or a partial ACK in recovery) and the
scoreboard holds the peer's blocks, every hole below the highest SACKed
byte is resent once, in the same round trip, rather than only the
segment at `snd_una`; each further duplicate in recovery resends any hole
it newly reveals. With an empty scoreboard the connection falls back to
NewReno's single resend. An RTO forgets the scoreboard, since the
receiver may renege (RFC 2018 section 8). The holes are paced by the
reply budget, not by RFC 6675's pipe estimate.

## 8. Counters

`netstack/src/tcp/stats.ritz` is the one counter block, `TcpStats`: fixed
size, no allocation, owned by netd's service and updated by its
single-threaded loop as the table and the state machine move. Every counter
but `connections` (the live count) only grows: active and passive opens,
established and closed, retransmits, RTO expiries, keepalive and zero-window
probes, RSTs sent and received, drops by reason (checksum, no listener,
backlog full, half-open cap, malformed), and payload bytes in and out.

`/sys/net/tcp` is that block, generated when it is read: one `key value`
line per counter, in the order the fields are declared. It is read-only and
takes no lock, because the service's loop is the only writer and the reader.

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
