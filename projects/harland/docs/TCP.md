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
state), so the table's active open takes `@&Rng`, which supplies the ISN;
the ephemeral port comes from the table's own keyed walk (section 5). The
clock is read-only, and the entry points take `now_ms` directly.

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
| `APP_KEEPALIVE` | 11 | Turn keepalive on or off for a stream handle; the payload is `AppKeepalive`. No reply on success; `EV_ERROR` `-22` for a malformed payload, `-9` for an unknown handle. |
| `APP_HOLD` | 16 | Where a stream's unread bytes wait; `port` says which. `APP_HOLD_KEEP` (1): netd takes the handle's unread `EV_STREAM` and `EV_EOF` events back off the ring, rewrites each to `EV_VOID`, and posts no more for it. `APP_HOLD_DELIVER` (0): it posts them again, in order. No reply on success; when netd cannot take the events back it sets the first one's status to `-16` (`EBUSY`) and leaves them. A pass serves an app's holds up to a budget of ring reads (`HOLD_SCAN_BUDGET`); the rest wait in the request ring for the next pass. |

`APP_KEEPALIVE`'s payload is `APP_KEEPALIVE_BYTES` (12) little-endian
bytes, `net_abi.app.AppKeepalive`:

| Offset | Field | Meaning |
|---|---|---|
| 0 | `on: u8` | 0 off, 1 on; any other value is `-22` |
| 1 | `probes: u8` | unanswered probes before the drop; 0 is the default, 9 |
| 2 | `u16` | zero |
| 4 | `idle_ms: u32` | silence before the first probe; 0 is the default, 2 h |
| 8 | `interval_ms: u32` | between unanswered probes; 0 is the default, 75 s |

Off carries no tuning: an off payload with any non-zero byte is `-22`.

Events, service to app:

| Kind | Value | Meaning |
|---|---|---|
| `EV_STREAM` | 21 | Already reserved. In-order bytes for a stream handle, in the arena. |
| `EV_CONNECTED` | 22 | The handshake completed; the handle is the stream. |
| `EV_ACCEPTED` | 23 | A stream from a listener; handle, peer addr and port. |
| `EV_WRITABLE` | 24 | The peer advertised window reopened; the app may write again. Not repeated for a stream while an earlier one is unread, so an app that only writes need not read them. |
| `EV_EOF` | 25 | The peer's FIN was received and acknowledged, after every byte before it was posted in order. |
| `EV_VOID` | 29 | An event `APP_HOLD` took back. Skip it. |

The event ring is one queue for every handle, so a stream its app does not
read would stop the events behind it. `libnet` queues what it can beside the
ring; when a stream's event has sat at the head for `UNREAD_STALL_MS` (20 ms)
while the app waits on another handle, it sends `APP_HOLD_KEEP`, and
`APP_HOLD_DELIVER` once that stream is read again. The bytes stay in netd's
hold meanwhile, inside the receive window, so a slow reader slows its own peer
and nobody else.

The request ring is one queue too. An `APP_WRITE` netd cannot place would stay
at its head, so an app sends no more than netd has room for: the region's send
limits (`RING2_NET.md`) say, for each stream, the total number of bytes its app
may have written since it opened. netd raises a stream's limit as its send
buffer drains.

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
When an accept is already waiting and both ends negotiated window scaling,
one ACK after that SYN-ACK carries the scaled receive window, so the peer
can send as soon as its handshake completes. The SYN-ACK field itself
stays unscaled, and the handshake ACK does not advertise zero after that
update. A peer that sends into the closed window anyway has its segments
dropped, unacknowledged, and retransmitted after accept.

## 3. Buffers

Two byte areas, both private to netd, both fixed at boot; no connection
allocates after the table is built.

**Send.** Each connection owns a `SND_CAP`-byte ring (256 KiB)
holding application bytes not yet acknowledged. `APP_WRITE` is accepted
for at most the free space in that ring; the rest of that request is not
consumed and the app retries after `EV_WRITABLE`. The sender segments
from the ring to the minimum of the link MTU and the peer MSS, after the
TCP, IPv4 and Ethernet headers, as `RING2_NET.md` requires. A timestamps
option is taken out of that MSS: the MSS counts payload only, and the
option shares the datagram a 1500-byte link can carry. Bytes leave
the ring only when an ACK covers them; retransmission rereads the ring at
the same sequence offset, so no copy is kept for the wire. Nagle holds a
short segment while earlier bytes are unacknowledged. A half-close is the
last send, so that remainder leaves with the FIN instead of waiting for
the ACK.

On virtio-net, a frame larger than the pending-TX slot whose next hop is
already resolved leaves the folded pseudo-header sum in the TCP checksum
and asks the device to finish it (`VIRTIO_NET_F_CSUM`, csum_start 34,
csum_offset 16). A shorter segment, one waiting on ARP, and a NIC that
did not offer the feature carry the complemented checksum. The IPv4 header
checksum stays software. A received `DATA_VALID` skips the TCP check;
`NEEDS_CSUM` is finished in the buffer and then accepted; a header with
neither is verified as before. UDP, ICMP and ARP are not offloaded.

**Receive.** In-order bytes are copied into the app's event arena as one
or more `EV_STREAM` slots and `rcv_nxt` advances. A segment that starts
past `rcv_nxt` is kept in a bounded out-of-order queue (`OOO_MAX = 4`
segments of at most `MAX_SEG` bytes; a segment queued again at the same
sequence reuses its slot); the gap is answered with a duplicate ACK.
When the missing bytes arrive, they and every queued segment they make
contiguous are staged as one run and posted as one `EV_STREAM` event, so
a gap fill never needs more events than one entry point can return. A
queued segment a differently cut retransmission partly covers delivers
only its new tail; one wholly covered is freed. netd splits a run longer
than an event slot (`APP_SLOT`, 32768 bytes) into slot-sized events. The
request ring is 2048 slots of 2048 bytes, so a 4 MiB publish fits in one
ring. The app copies an event longer than its 2048-byte private buffer straight
from that slot. A segment beyond the advertised window, or an old one wholly below
`rcv_nxt`, is dropped and ACKed. A peer's FIN is the app's `EV_EOF` in
every state that can receive one, including after the app's own
`APP_SHUTDOWN` (FIN-WAIT-1, FIN-WAIT-2). netd posts that `EV_EOF` only
once every accepted byte is on the app ring: a byte still in the hold
is not posted yet, so the FIN waits until the next pass drains it.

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

**Writes the send ring cannot take.** libnet counts an `APP_WRITE`'s
bytes as written once the request is in the ring, so netd never drops
one: it keeps one unaccepted tail per connection, one request slot wide,
so a full slot is taken and the writer is woken. While that tail is
occupied, the attachment's next `APP_WRITE` for that stream stays in
the request ring until an ACK makes room. A writer whose request ring is
full parks on the exchange's `SPACE` as well as `DATA`, so the slots netd
frees wake it.

**Reads the app has not made.** The connection's receive cap (`RCV_CAP`,
default 32 KiB; `Conn.set_recv_cap` raises it to `RCV_CAP_MAX`, 4 MiB)
bounds the bytes accepted but not yet consumed. netd raises every new
connection to 4 MiB before its SYN, so the window scale negotiated on
the handshake covers that cap. The event ring's 2048-byte slots hold one
receive cap. Bytes past the free slots sit in a per-connection hold of
the same size and are posted as the app reads. The advertised window is the cap less what the
out-of-order queue holds and less the bytes not yet consumed
(`Conn.on_consumed`); it is not the ring's free slots. When a read lifts
the window from under a segment to at least one, the core sends a window
update (RFC 1122 section 4.2.3.3). netd remembers the ring index and size
of each `EV_STREAM` it posts and credits the connection as the app's read
index passes it, looking again every `TCP_CREDIT_RETRY_MS` while events
are unread, since the app does not notify on a read. A segment carrying
data or a FIN is not given to the core when the ring is short of
`STREAM_EVENT_RESERVE` slots and the hold cannot take one delivery
either: unacknowledged, it comes back as a retransmission, so a stream
byte is never acknowledged and then dropped.

Per-connection caps are `SND_CAP` (256 KiB), the receive hold (256 KiB)
and the reassembly area: the out-of-order queue (`OOO_MAX * MAX_SEG`)
plus the staging arena (`RCV_ARENA`) a gap fill is gathered into. An in-order segment with an empty queue is not copied; `event_data` borrows it until the next entry point. The table
cap is `MAX_CONN = 256` connections plus listeners, each with its own send
slot (`SEND_SLOTS`). The send slots and the receive holds are anonymous
memory netd maps at bring-up (`tcp_buffers_map`), so a send allocates
nothing and a connection costs memory only for the bytes its rings have
held. An active open past the cap is `OpenError.TableFull`:
the app's `EV_ERROR` status is `ENFILE` (-23), libnet's `NetError.Full`;
with no ephemeral port free it is `EADDRNOTAVAIL` (-99). A SYN past the cap
is dropped. An attachment that
stops consuming fills the hold, the window closes at zero and the peer
stalls; the service, other connections and the rest of netd keep
running.

## 4. Timers

There is no timer thread. netd's pinned loop (`RING2_NET.md "Polling on a
dedicated core"`) calls `table.on_timer(now_ms)` once per turn, before it
sleeps; the call returns the actions of every timer that is due. A
connection carries one `next_deadline_ms` for the timer that matters now,
because `MAX_CONN` is 256 and a linear scan of the table is about a
microsecond. A timer wheel or a min-heap buys nothing at this size and
costs code and memory the kernel does not need; if `MAX_CONN` grows past
a few hundred, revisit this paragraph.

The timers, each rescheduled by the state machine:

- **RTO.** Retransmit the oldest unacknowledged segment and go back to
  sending from just after it (go-back-N), as the window reopens; with a
  FIN already sent, the bytes below it go again and the FIN follows them.
  The initial RTO is 1 s (RFC 6298), doubled on every retransmit up to
  60 s, and the connection gives up after a bounded number of tries with
  `EV_ERROR` `-110`. A segment whose TSval is older than the last one
  echoed is an old duplicate: PAWS drops it and answers with an ACK.
- **Delayed ACK.** At most 40 ms, or every ten full segments, whichever
  first. Ten is one initial congestion window (RFC 6928). Linux sizes
  its next TSO burst from the segments the previous ACK freed, and an
  ACK every second segment (RFC 1122's SHOULD) leaves that burst at one
  MSS once a full window is in flight. Forty milliseconds is inside
  RFC 1122's half-second bound, long enough that those ten segments
  arrive first on the bridge, and short enough that a flight under ten
  (a congestion window collapsed by loss) does not wait 200 ms a round.
  A full segment is one payload of what the MSS can carry once a
  timestamps option is on the connection; those twelve bytes come out
  of the MSS. A coalesced frame counts as every full segment it holds.
  A segment that leaves less than one MSS of receive window is
  acknowledged immediately: the peer cannot send until that ACK, and
  waiting out the timer holds the window shut.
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
- **Keepalive.** Off by default, as RFC 9293 section 3.8.4 and RFC 1122
  section 4.2.3.6 require: an idle connection is left alone. A socket turns
  it on with `APP_KEEPALIVE` (`TcpStream.set_keepalive`), with RFC 1122's
  defaults (2 hours of silence, then a probe every 75 s, dropped with
  `ETIMEDOUT` after 9 unanswered) or its own idle time, interval and count.
  A probe is a bare ACK one byte before SND.NXT, so the peer answers it
  without data; any segment in either direction restarts the idle clock
  and forgets the unanswered count. Only an ESTABLISHED connection probes.
  `Conn.set_keepalive(None, now)` turns it off again and stops the clock.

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

Sequence numbers come from `Rng`, which netd seeds from GetRandom (#5121; a
syscall whose bytes are the kernel's CSPRNG). Ports come from a keyed hash
whose 64-bit key is a GetRandom draw of its own. The core never reads
GetRandom directly, so a host test fixes both.

**Initial sequence numbers** are drawn from `Rng` in this milestone. The
RFC 6528 shape below lands with the service loop, which owns the per-boot
secret key and the 4-microsecond timer:

```text
ISN = M + F(local_ip, local_port, remote_ip, remote_port, secret)
```

`M` is the clock's `now_ms * 250` (one tick per 4 µs), truncated to 32
bits. `F` is a small keyed hash over the five words; it only has to make
the ISN unpredictable to an off-path attacker, not be cryptographic.
GetRandom supplies the key once at startup.

**Ephemeral ports** follow RFC 6056 Algorithm 3 (simple hash-based):

```text
port = 49152 + (F(local_ip, remote_ip, remote_port, key) + next_ephemeral) % 16384
```

`F` is SipHash-1-3 under netd's port key (`ConnTable.key_ports`), and
`next_ephemeral` steps once per port probed. The key is never the `Rng`
seed: peers see what the seed produces and can work it back. UDP's port-0
binds (`AppPorts`) use the same key over a count of their draws. The scan skips a port
whose 4-tuple is not free (a live connection, a listener, our own
TIME_WAIT for that peer, a NIC-steered class) and wraps once; a full range
fails the connect with `EV_ERROR` `-110`. Successive connects to one peer
take successive ports, so a port comes back to that peer only after a lap
of the range. That matters when the peer closed first: it holds the tuple
in TIME_WAIT, where we keep no record of it, and QEMU's slirp, for one,
silently drops a SYN on that tuple whose sequence is below the old one's
until its 2MSL (10 s) ends, longer than a 10 s connect timeout lasts. A
random start per connect reused such a tuple about once in 16k connects.
The range never includes 67 or 68, the DHCP client's, as `netstack.app`
already fixes for UDP.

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
    Full                             # netd's connection table is at its cap
    ServiceGone                      # netd exited and the exchange was retired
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
    # Keepalive off, on with the service's defaults, or tuned. Ok(None)
    # while the request ring is full.
    pub fn set_keepalive(self: @TcpStream, ka: Keepalive) -> Result<Option<()>, NetError>
    # The remote end of this stream.
    pub fn peer(self: @TcpStream) -> SocketAddr

# Keepalive for one stream (section 4, "Keepalive").
pub enum Keepalive
    Off
    On                               # 2 h idle, a probe every 75 s, 9 probes
    Tuned(KeepaliveTuning)

# None keeps that field's default; a Some(0) is taken as 1.
pub struct KeepaliveTuning
    idle_ms: Option<u32>
    interval_ms: Option<u32>
    probes: Option<u8>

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

Once netd exits, the exchange is retired: the ring's close mark, or
`PEER_CLOSE` on a park (`NetExchange.retire`), ends every use of its
rings, because the kernel unmaps the region `SHM_DETACH_TIMEOUT_MS` after
the exit and a later access faults. A read still returns bytes already
copied into the stream's queue; every other stream call is
`ServiceGone`, and a drop publishes nothing. `libnet.blocking` releases
the handle at once, so the next `net_attach` attaches to the new netd.

An app reaches its exchange through `libnet.session`: `Session.attach()`
is NetAttach then ShmMap and returns a `Session` (the exchange handle and
the mapped region); `session.wake(published)` posts `DATA` after the app
published requests, and `session.park(ms)` (`park_writer(ms)` for a writer
whose request ring is full) waits for the service's `DATA`. These are Harland's syscalls, so the module is Harland
only; the calls above stay host-testable against a fake ring.

No HTTP, TLS or DNS is defined here. DNS stays an application on UDP, as
`RING2_NET.md` already says. HTTP is valet's: its Harland build
(`projects/valet/src/harland.ritz`) serves valet's request exchange on a
`TcpListener`, one loop over at most eight streams, and
`tools/test_valet_boot.sh` boots it as `/bin/init` and fetches its page
with host `curl` through QEMU's `hostfwd`, 50 requests at a time.

## 7. Out of scope

TCP Fast Open, ECN negotiation and marking (ECE/CWR are carried as
header bits and otherwise ignored), CUBIC and BBR are later work.

**IPv6** runs the same core. A connection's addresses are
`ritzlib.net_addr.IpAddr`, so one table holds both families and an IPv4
tuple never matches an IPv6 one. `segment.ritz`'s `_v6` functions verify
and fill the checksum over the RFC 8200 section 8.1 pseudo-header and
frame a segment in a 40-byte IPv6 header with no extension headers. netd
advertises an MSS of the MTU less 60 (never under 1220), accepts an IPv6
segment to any of its IPv6 addresses, and sends to the neighbour cache's
MAC for the peer. An `APP_CONNECT` to an IPv6 address opens from the
source address chosen for it; a listener takes SYNs of both families, and
one whose `APP_LISTEN` named an IPv6 address needs no DHCP lease.
`EV_CONNECTED` and `EV_ACCEPTED` carry the peer's address. An ICMPv6
Packet Too Big lowers the MSS through `on_frag_needed`, which subtracts
the family's header.

**Congestion control** is NewReno (`netstack/src/tcp/congestion.ritz`):
RFC 6928's initial window (ten segments, at most 14600 bytes; the 4 MiB
receive cap when a segment is already larger than that ceiling; one
segment after a lost SYN), RFC 5681 slow start and congestion avoidance with byte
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
line per counter, in the order the fields are declared, with `time_wait`
after `connections`: how many of the live connections are only waiting out
TIME_WAIT's 2 MSL, counted from the table when the file is read. A closed
stream leaves `connections` equal to `time_wait` until that clock runs out,
so `connections - time_wait` is the count of connections still in use. It
is read-only and takes no lock, because the service's loop is the only
writer and the reader.

## 9. Fault injection and the baseline

Three harnesses run the core through a lossy wire. All three use one
seeded fault model: per frame, loss, a one-bit flip, duplication, a hold
of a fixed time (reordering) and a delay with jitter.

**Host.** `netstack/src/linksim.ritz` is the model as a pure value (one
`Link` per direction, a SplitMix64 per link, a fixed frame pool whose
overflow is a counted tail drop). `netstack/src/tcp/bulk.ritz`'s
`BulkPeer` is one connection that streams `tools/tcp_wire.py`'s bulk
pattern (a prime 65521-byte period, so bytes at a wrong offset read
wrong) and checks every byte its peer sends; it speaks IPv4 packets, so a
flipped bit meets the IPv4 or the TCP checksum. `test/test_tcp_faults.ritz`
runs two `BulkPeer`s on a simulated clock, 16 MiB each way at once and
then both close, with a 10 ms one-way delay. The whole matrix takes under
two seconds of host CPU, so it runs in CI with `./rz test`; there is no
separate long run. Each case also has a ceiling (the baseline below plus
a quarter), so a change that slows the core fails, and one that speeds it
up lowers the ceiling. The 5% ceiling is a quarter over the 710681 ms
run it was set from. The mixed ceiling is a quarter over its 375192 ms
run. The same seed replays a run exactly.

`test/test_tcp_gbn.ritz` runs the guest boot test's up phase on the same
simulated clock: one `BulkPeer` sends 16 MiB to `test/support/gbn.ritz`,
a receiver shaped like `tools/tcp_wire.py`'s bulk service (an MSS option
and nothing else, no out-of-order queue, a cumulative ACK for every
segment), through `tools/test_tcp_boot.sh`'s default faults, from 16
seeds. Each loss costs the rest of the window there, so the core goes back
to SND.UNA after most of them, often with its FIN already sent. Every
seed must finish without one wait for in-order bytes past 30 s. A sender
that sends nothing below its FIN after a timeout recovers the tail one
segment per backed-off RTO, up to a minute each, and fails it.

**Interop.** `netstack/tools/tcp_interop.ritz` (a host `[[bin]]`) runs
one `BulkPeer` in real time against `tools/tcp_interop_peer.py`, a Linux
TCP socket, through a tun device, with the same faults on every packet;
`tools/test_tcp_interop.sh` makes the device and runs 0, 1% and 5% loss.
Making a tun device needs `CAP_NET_ADMIN`; without it the script prints
`SKIP: <reason>` and exits 77, never a pass. The fleet's room hosts have
neither the capability nor a readable kernel image to boot a Linux peer
in QEMU instead, so this runs on a developer machine with the capability.

**Guest.** `tools/test_tcp_boot.sh`'s `bulk` check: tier1's `tcp_test`
sends 16 MiB to `tools/tcp_wire.py`'s port 7004, closes its half and
reads 16 MiB back, checking every byte; the fixture checks the 16 MiB it
receives, verifies every segment's checksums and retransmits what it
loses (go-back-N with a 200 ms RTO and fast retransmit). The echo and HTTP
ports resend a segment unacknowledged for 1 s and log each one (`resend port`):
no fault is injected there, so one points at the guest. Between QEMU and
the fixture, `tools/lossy_proxy.py` faults the bulk port's frames only
(`BULK_*` in the script: 0.5% loss, 0.2% corruption, 0.5% duplication and
0.5% reordering by default). The gate runs it on each NIC with a tenth of
those.

### Baseline

The host matrix at two points: before the RFC 6298 estimator, NewReno and
SACK, when the RTO was a fixed 1 s, a loss was repaired only when it
expired, by going back to `snd_una`, and the receiver queued at most four
out-of-order segments; and with them. The ceilings follow the second.

| Host, 16 MiB each way at once | Before: time to both EOFs, goodput | With RTO, NewReno, SACK |
|---|---|---|
| Clean | 10.4 s, 3.2 MB/s | 10.4 s, 3.2 MB/s (the 32 KiB window over a 20 ms RTT) |
| 1% loss | 131 s, 257 KB/s | 131 s, 257 KB/s |
| 5% loss | 631 s, 53 KB/s | 711 s, 47 KB/s |
| Every fault (1% loss, 0.5% flip, 1% dup, 2% held 15 ms, 0-5 ms jitter) | 4252 s, 7.9 KB/s | 390 s, 86 KB/s |

Each fault alone, no loss, before and with: 1% duplication costs
nothing; 0.5% bit flips cost about as much as that much loss (87.4 s,
83.6 s); 2% reordering took 223 s and takes 149 s; 0-5 ms of jitter
alone took 1428 s and takes 190 s. Reordering was what the core handled
worst: a reordered window overflowed the four-segment out-of-order
queue, and each drop waited a full RTO. The 1% loss case is unchanged.

| Guest, TCG, 16 MiB each way in turn | Up (guest to host) | Down (host to guest) |
|---|---|---|
| virtio-net, clean | 2.26-2.77 s, 5.8-7.1 MiB/s | 0.48-0.70 s, 23.0-33.1 MiB/s |
| virtio-net, default faults | 185 s, 0.09 MiB/s | 32.1 s, 0.50 MiB/s |
| e1000e, clean | 1.7 s, 9.3 MiB/s | 3.4 s, 4.7 MiB/s |
| e1000e, default faults | 163 s, 0.10 MiB/s | 31.0 s, 0.52 MiB/s |

The virtio-net clean row is two runs with the RFC 6298 estimator,
NewReno and SACK (`NIC=virtio` and every `BULK_*` fault at 0 in
`tools/test_tcp_boot.sh`); before them it was 1.8 s, 8.8 MiB/s up and
2.6 s, 6.2 MiB/s down. The fixture logs no retransmit down, and the
guest's window never leaves its 64 KiB ceiling. Down once took 24-27 s
with 136-165 spurious retransmits: the segment that filled the guest's
window waited out the 200 ms delayed-ACK timer, the fixture's 200 ms RTO
fired first, and every window repeated that stall. The receiver now
ACKs at once a segment that leaves less than one MSS of window, and the
fixture no longer counts a window update as a duplicate ACK
(RFC 5681 section 2). An app's reads move the window too: once they can
move its right edge a segment past where the last ACK put it, a bare ACK
says so (RFC 9293 section 3.8.6.2.2, `Conn.on_consumed`). Without it a
reader through libnet saw 0.33 MB/s down under KVM, a 64 KiB window per
200 ms delayed ACK; with it, 33 MB/s (`tools/test_netd_swap_live_boot.sh`). Up runs the guest's core as the sender; TCG makes
it vary between runs. The e1000e
clean row still predates the estimator, NewReno and SACK. The faulted
rows are with them, and no better than the earlier 158 s and 148 s up,
29.5 s and 29.3 s down. Up is the guest's
core sending to a fixture that offers no SACK and keeps no out-of-order
data: every segment past a hole is discarded, so each loss costs the
rest of the window, which NewReno resends one segment per round trip.
Down is the fixture's sender (fast retransmit, 200 ms RTO) against the
guest's receiver, whose four-segment queue drops the rest of a window
behind a hole. Clean, down is paced by the app's reads: the window holds
what the app has not read, and netd's credit pass reopens it.

## References

- [`RING2_NET.md`](RING2_NET.md) "TCP", "Ring-3 app exchange", "Userspace
  interface", "Polling on a dedicated core"
- `projects/harland/netstack/src/tcp/segment.ritz` — the codec this design
  builds on
- `projects/harland/net_abi/src/app.ritz` — `AppDesc`, the request and
  event kinds
- `projects/harland/libnet/src/` — the ring-3 calls over the exchange
- `projects/harland/netstack/src/linksim.ritz`, `src/tcp/bulk.ritz`,
  `test/test_tcp_faults.ritz` — the fault model, the pattern peer and the
  host matrix (section 9)
- RFC 9293 (TCP), RFC 6298 (RTO), RFC 1122 (delayed ACK), RFC 5681
  (congestion control), RFC 2018 (SACK), RFC 7323 (window scale and
  timestamps), RFC 6528 (ISNs), RFC 6056 (ephemeral ports)
