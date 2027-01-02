# Harland DNS Resolver (`resolvd`)

| | |
|---|---|
| Status | Approved design (round 1, 2026-11-30); the codec is being built in [`projects/dns`](../../dns/) |
| Audience | Harland networking, `resolvd` and `libnet` implementers |
| Seat | A ring-3 service: a CPL-3 process with service capabilities, its own address space |
| Related | [`RING2_NET.md`](RING2_NET.md) (netd: L2-L4), [`ARCHITECTURE.md`](ARCHITECTURE.md) (D8 ring model), AGAST #5116 (epic), #5119 (D1 codec), #5127 (this document) |

## Decisions

1. **Home: `resolvd`.** DNS is its own ring-3 service. It is a client of
   netd's application exchange over `libnet`'s UDP calls. It is not in netd:
   netd owns the NIC's MMIO, IRQ and DMA, runs pinned to its CPU, and keeps
   untrusted DNS parsing, timers, cache and configuration out of the packet
   path. netd covers L2-L4 (Ethernet, ARP, IPv4, ICMP, DHCP, UDP and port
   demux); DNS is L7.
2. **Policy keys on both the name and the client.** Name policy is split DNS:
   the longest matching suffix wins, and the default is the DHCP lease's
   servers. Client policy is a profile carried by the resolver capability the
   process was spawned with; the process cannot opt out of it.
3. **How an application reaches it.** A resolver capability is handed over at
   spawn by init or the parent. Read-only status is at `/sys/net/dns`, served
   by `resolvd` through the `/sys` mechanism (#5097).
4. **Configuration is `/etc/resolve.toml`,** read with the ritzlib TOML parser
   (#5099). Runtime changes go through `resolvctl`, which needs the admin
   right on the resolver capability.

## Ring model: tiers are grants, not CPU modes

There are no ring-1 or ring-2 CPU modes in Harland. Every non-kernel process,
netd and `resolvd` included, runs at CPL 3 in its own address space with the
kernel half unmapped (`ARCHITECTURE.md`, decision D8). "Ring 1" and "ring 2"
name permission sets: what the kernel grants a process at spawn. A driver's
grants let it program a device; a system service's grants let it serve its
exchange. `resolvd` is a ring-3 service because it holds service grants, not
because it runs at a different privilege level. It holds no device grant and
no port I/O.

## Diagram 1: OKI layers to Harland processes

```mermaid
graph TB
    subgraph L7["L7 application"]
        APP["apps: browser, curl, resolvctl"]
        RESOLVD["<b>resolvd</b><br/>DNS resolver service<br/>CPL 3, service grants"]
    end
    subgraph L56["L5-L6 session / presentation"]
        TLS["TLS 1.3 (cryptosec), in the app"]
        DNSTXT["DNS message codec<br/>projects/dns, in resolvd and libdns"]
    end
    subgraph L4["L4 transport"]
        UDP["UDP + port demux<br/>netd"]
        TCP["TCP (later milestone)<br/>netd"]
    end
    subgraph L3["L3 network"]
        IP["IPv4, ICMP, ARP, DHCP<br/>netd"]
    end
    subgraph L2["L2 link"]
        ETH["Ethernet<br/>netd's NIC library"]
    end
    subgraph L1["L1 physical"]
        NIC["virtio-net / ENA<br/>MMIO, IRQ, DMA grants"]
    end
    subgraph R0["kernel, CPL 0"]
        K["memory, interrupts, IPC, grants"]
    end
    APP -->|resolver capability| RESOLVD
    APP --> TLS
    RESOLVD --> DNSTXT
    TLS --> TCP
    RESOLVD -->|libnet UDP| UDP
    UDP --> IP
    TCP --> IP
    IP --> ETH
    ETH --> NIC
    NIC --> K
    RESOLVD -.->|no device grant| K
    APP -.->|spawn grants| K
```

netd is a single CPL-3 process holding both its NIC's ring-1 grants and its
ring-2 service grants (decision D9 in `RING2_NET.md`); the two lower tiers in
the diagram are permission sets inside that one process.

## Diagram 2: `resolvd` architecture

```mermaid
graph LR
    APP["application<br/>libdns client"] -->|resolver capability| CAP["request / reply<br/>exchange"]
    ADMIN["resolvctl<br/>admin right"] -->|config commands| CAP
    subgraph RESOLVD["resolvd (CPL 3)"]
        CAP --> CORE["resolver core<br/>query, cache, policy"]
        CORE --> CODEC["DNS codec<br/>projects/dns<br/>parse, build, names, rdata"]
        CORE --> POLICY["policy<br/>name suffix + client profile"]
        CORE --> CACHE["answer cache<br/>TTL expiry (Clock trait)"]
        CORE --> CFG["/etc/resolve.toml<br/>ritzlib TOML (#5099)"]
        CORE --> RNG["query id and source port<br/>(Random trait, GetRandom #5121)"]
        CORE --> STAT["/sys/net/dns<br/>read-only status (#5097)"]
    end
    CORE -->|libnet net_send_to / net_recv_from| NETD["netd<br/>L2-L4, app exchange"]
    NETD --> SERVER["upstream DNS server<br/>UDP/53"]
    DHCP["DHCP lease<br/>(netd, NetAddr 225)"] --> CORE
```

The resolver core is pure: I/O, the clock and randomness are traits, so the
whole decision path is host-tested without a network.

## Diagram 3: one lookup

```mermaid
sequenceDiagram
    participant App as application (libdns)
    participant R as resolvd
    participant N as netd
    participant S as upstream server
    App->>R: resolve("www.example.com", A)
    R->>R: policy: longest suffix, client profile
    R->>R: cache lookup
    alt fresh answer cached
        R-->>App: answer
    else miss
        R->>R: query id and source port from Random
        R->>R: build query, RD, EDNS0 UDP 1232
        R->>N: net_send_to(udp, server, 53)
        N->>S: UDP datagram
        S-->>N: UDP datagram
        N-->>R: net_recv_from
        R->>R: check id, source address/port, question
        R->>R: parse_dns_message (bounds, pointers, names)
        alt TC bit set
            R->>N: TCP connect, length-prefixed query (RFC 7766)
            N->>S: TCP stream
            S-->>N: length-prefixed answer
            N-->>R: tcp_read
            R->>R: check id and question, parse_message
            R->>R: cache with TTL
            R-->>App: answer (TCP failure: try the next server)
        else
            R->>R: cache with TTL
            R-->>App: answer
        end
    end
```

## The codec and the resolver core

[`projects/dns`](../../dns/) is the core-library-tier project beside `http`.
It is pure Ritz: its modules import only the ritzlib core
(`gvec`, `option`, `result`, `span`, `string`, `strview`), so the kernel side
could use it later. It has no sockets, no clock and no files.

- `lib/types.ritz`: the message tree. A name is a bounded view into the
  message's arena; per-type rdata enums; one `DnsError` per failure.
- `lib/wire.ritz`: parse and encode. Header, question, answer, authority and
  additional sections; names with compression; A, AAAA, NS, CNAME, PTR, MX,
  TXT, SOA, SRV and OPT; any other type is kept as raw bytes. `build_query`
  emits one question with RD and an EDNS0 OPT advertising 1232 bytes (the DNS
  Flag Day value; below the app exchange's 2048-byte slot).
- `lib/text.ritz`: RFC 1035 presentation text for names and known rdata, and
  RFC 3597 `\# <len> <hex>` for unknown types.

The split between the codec and the resolver (D2 onward) is deliberate: the
codec decides bytes, the resolver decides policy, retries, cache and time.

## Security

Everything a server sends is untrusted input:

- **Randomness.** The query ID and the source port come from `GetRandom`
  (#5121 D5), never a sequential ID.
- **Reply matching.** A reply is accepted only when its ID, source address and
  source port match the outstanding query, and its question matches the
  question that was sent (name compared ASCII case-insensitively, and the
  type and class). A mismatched datagram is dropped without touching the
  cache.
- **Compression.** A name compression pointer must point strictly backwards.
  A self or forward pointer is an error; a name with more than 127 pointer
  hops is an error, so no chain can loop or run long.
- **Limits.** A name is at most 255 wire bytes and 127 labels. Every
  length is compared with what is left of the buffer before it is read. Raw
  names copied out of a packet are capped by the message arena's size, so a
  compression bomb fails instead of expanding without bound.
- **Failure.** A malformed message is a `Result` error from the codec. It
  never stops the process, hangs it or reads past the buffer. The parser also
  rejects bytes after the last counted record.
- **Truncation.** A UDP answer with TC set is asked again over TCP
  (RFC 7766 framing: a two-byte length before each message). A TCP answer
  that is still truncated is reported to the caller and never cached.
- **Cached answers.** An answer is cached for at most a week and a denial for
  at most three hours, whatever TTL the server sent; a TTL with its top bit
  set is zero (RFC 2181 section 8). When the default servers change (the
  lease names others, or a reload does), the whole cache is dropped; a
  renewal with the same servers keeps it.
  A link that drops and returns is another network even when both name the
  same server: netd then writes the lease record more than once between two
  looks, and a renewal writes it once.
- **Looks at the lease.** resolvd reads the lease before each request and
  each read of its status, and each second while a lookup is under way or
  netd has no lease. With a lease and nothing asked it rests, so renewals
  that pass unseen in a long rest count as another network too: the next
  request finds the cache empty.
- **Time.** One lookup ends within 7 seconds, over every server, try and
  CNAME hop, whatever `timeout` and `tries` say, and a TCP connect nobody
  answers holds up no other request. A client waits 15 seconds for its reply.
- **Many clients.** resolvd asks servers for up to 12 names at once, so a slow
  server holds up only its own askers. What the hosts file or the cache holds
  is answered at once. Other names wait in line, first come, first served,
  and a lookup begun while others wait for a place gets 1 second, so even
  the last of 70 clients has its turn within 11 seconds. Clients of one
  profile that want the same name and type share one lookup, so none can have
  many queries in flight for a forged answer to match. Each client exchange
  has one request in flight, and a process may hold 8 exchanges.
- **Changes under a lookup.** When the lease, a rule, the file or the cache is
  changed while a lookup is in flight, it starts again within its 7 seconds,
  and what it was told before is neither answered nor cached.

## Configuration: `/etc/resolve.toml`

Read once at start and on `resolvctl reload` with the ritzlib TOML parser.

```toml
# The default servers and the per-attempt knobs. Without [default] the
# servers are the ones the DHCP lease names, read from netd's address
# snapshot (NetAddr 225), and they follow the lease when it changes. Every
# server is tried once before any is tried again.
[default]
servers = ["10.0.0.53", "10.0.0.54:5353"]
timeout = 2000
tries = 3

# Split DNS: the longest matching suffix wins.
[[rule]]
suffix = "corp.example.com"
servers = ["10.0.0.53", "10.0.0.54"]

# A client profile names the suffixes its resolver capability may ask for,
# and may route them to its own servers. `id` is the profile number a
# capability carries: 1..=65535, unique.
[[profile]]
name = "corp"
id = 1
rules = ["corp.example.com"]
servers = ["10.0.0.53"]

[hosts]
path = "/etc/hosts"
```

The name key selects the servers (longest suffix; default = DHCP lease
servers). The client key restricts what the process may ask: a request
outside the profile's suffixes is refused even if a split rule would resolve
it. A capability carries exactly one profile, chosen at spawn; there is no
per-request override and no way for the process to widen it. Profile number
n is the `[[profile]]` whose `id` is n; a number no profile has is refused.
Number 0 is `default`, which may ask for any name unless the file declares
its own `default` with `id = 0`.

`/bin/resolvctl` shows and changes resolvd's live state over the admin
channel:

```text
resolvctl status                          # servers, lease generation, rules, profiles, cache
resolvctl rule add corp.example.com 10.0.0.53 10.0.0.54:5353
resolvctl rule del corp.example.com
resolvctl flush [www.example.com]         # one name's cached answers, or all
resolvctl cache                           # the fresh cached answers
resolvctl reload                          # re-read /etc/resolve.toml
```

Rule changes and flushes are in-memory and last until the next `reload`; the
file is never written. `reload` installs the file as start does (rules,
profiles, knobs, hosts file), keeps the DHCP lease's servers when the file
defers to the lease, and changes nothing when the file or its hosts file
does not load: resolvctl prints the error with its line and exits 1.

The admin channel is a `ResolverAttach(admin=1)` exchange, which needs WRITE
on the caller's resolver capability. A process narrowed by `confine` holds a
READ-only capability, so the kernel refuses the attach and resolvctl prints a
permission error and exits 1. The messages are `projects/dns` `lib/admin.ritz`
(a version byte, a tag, typed fields, each reply at most one exchange slot:
a status lists the rules and profiles that fit and counts the rest, the
cache comes a page at a time); `lib/admin_serve.ritz` is what resolvd does
with each; `lib/ctl.ritz` is resolvctl's command line and output. Exit
statuses: 0 done, 1 refused, 2 usage, 3 resolvd unavailable.

## The resolver channel

The kernel carries the client's profile; resolvd never takes it from the
client.

- **The capability.** `CAP_TYPE_RESOLVER` (14): its object id is the
  profile number, READ lets the holder resolve, WRITE gives it the admin
  right and GRANT lets it serve. init is seeded with it (profile 0, every
  right) and every child inherits its parent's.
- **Serving.** resolvd calls `ResolverServe`; it needs GRANT, and is
  refused while another live process serves. The seat is the name `resolver`
  in the kernel's registry of services ([SUPERVISOR.md](SUPERVISOR.md)
  section 6).
- **Attaching.** A client calls `ResolverAttach` (`admin` 0 or 1). The
  kernel makes a two-page shared object, gives the client a handle, and
  posts `EVENT_ATTACH` on resolvd's inbox with resolvd's handle and, in the
  event's `grant` word, the capability's profile and admin right. No
  process can write that word. One process may have 8 exchanges open to a
  service (`EXCHANGES_PER_CLIENT`) and is refused more with `MFile`, so it
  cannot take all 70 of resolvd's places. Nine processes still can.
- **Exchanging.** The request slot (page 0) and the reply slot (page 1)
  each carry a seq, a length and the body
  (`driver_abi/src/exchange.ritz`). The body is `projects/dns`'s
  `lib/protocol.ritz`: `Resolve(name, type)` is answered with `Answer(DNS
  message)`, `Failed(ResolveError)`, `Denied` or `BadRequest`.
- **Narrowing.** A parent that wants a child to resolve under another
  profile, or not at all, narrows its own capability with `ResolverNarrow`
  (239) and then spawns: `confine --resolver corp -- CMD` or `confine
  --no-resolver -- CMD`. The narrowed capability is READ alone and can only
  be kept or dropped after that, so nothing below it widens it again.
- **Failure.** svcd starts `/bin/resolvd` after netd and restarts it when it
  fails (`projects/indium/services/resolvd.toml`, [`SUPERVISOR.md`](SUPERVISOR.md)).
  When it exits, each client's handle sees `PEER_CLOSE`, so a call in flight
  fails with `Closed` instead of hanging, and the client attaches again. An
  attach made while svcd is starting it waits until it is ready.
- **netd gone.** resolvd stays when netd restarts: it attaches to the next
  one, and its clients, its cache and what `resolvctl` changed are kept. A
  request made in between is held for up to 3 s, until the new netd has its
  lease. If the lease names other servers the cache goes before the request
  is answered. After 3 s it is answered from the hosts file and the cache,
  and fails if neither has the name; a netd that is up by then with no lease
  is on no network, and the cache goes too.

## The client

An application resolves with `resolve(name) -> Result<Vec<IpAddr>,
ResolveError>` (`harland/libnet/src/resolve_client.ritz`): every A answer, then
every AAAA, asked of resolvd over the process's capability.
`query(name, type)` returns resolvd's whole answer. A literal address
(`"10.0.2.2"`, `"fe80::1"`) is its own answer and never reaches resolvd, so
it resolves even without a capability. A name with no capability is
`ResolveError.NoResolver`; resolvd gone or silent is `Unavailable`. The
platform-free half (`projects/dns/lib/client.ritz`) is `resolve_over`, over
any `ResolverChannel`, which is how it is tested on a host. `/bin/resolve
NAME` prints the addresses, one per line.

## Status: `/sys/net/dns`

`resolvd` serves read-only status files through the `/sys` mechanism
(#5097), a mount nested inside netd's `/sys/net` ([`VFS.md`](VFS.md)). One
value per file, sysfs style; a list is one item per line. No query or answer
content is exposed.

| File | Value |
|---|---|
| `upstreams` | the default servers (DHCP lease or config), one `addr:port` per line, in order; empty with none |
| `lease_generation` | how many times the default servers were replaced |
| `cache_entries` | answers the cache holds |
| `hits`, `misses` | cache lookups a fresh entry answered, and the rest |
| `rules/<n>/suffix` | split rule `n` (from 0, in config order): its canonical suffix |
| `rules/<n>/servers` | its servers, one per line |
| `profiles/<name>/rules` | the suffixes client profile `<name>` may ask for, one per line |

The formatting is `projects/dns/lib/status.ritz` (host-tested); the request
page is answered by `projects/dns/harland/src/dns_sys.ritz`. While `resolvd` is
not running a read is an `Errno`, never a hang, as for any `/sys` service.

## Non-goals and gaps

- **TCP only after TC.** A query starts on UDP; a truncated (TC) answer is
  asked again over TCP with its own timeout, and a server whose TCP fails
  is followed by the next. `dig +tcp` starts on TCP and `dig +ignore` keeps
  the truncated answer. Nothing keeps a TCP connection open between queries
  (no RFC 7766 pipelining).
- **No DoT, DoH or DNSSEC.** DNS is plain UDP. DNSSEC validation, DNS over TLS
  and DNS over HTTPS are out of scope for this design.
- **No mDNS or LLMNR.**
- **No serving DNS to the LAN.** `resolvd` is a client resolver only.
- **No ring-1/2 CPU modes.** As above, tiers are grants.
