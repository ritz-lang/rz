# dns

DNS for Ritz: the RFC 1035 wire codec, the resolver core that decides which
server answers, caches the reply and follows CNAMEs, and `dig`, a compatible
lookup tool for Linux and Harland.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md).** The Harland
resolver that uses it is designed in
[`projects/harland/docs/DNS.md`](../harland/docs/DNS.md).

## Overview

The codec half has no I/O: it imports only the ritzlib core, so a kernel or a
userspace service can use it. A parsed message owns an arena; names and raw
rdata are bounds into it, and a failed parse frees everything it built.

- `lib/types.ritz`: the message tree, per-type rdata, `DnsError`, and
  presentation type/class names.
- `lib/wire.ritz`: `parse_dns_message`, `encode_message`, and `build_query`.
- `lib/text.ritz`: RFC 1035 presentation text and RFC 3597 generic rdata.
- `lib/tcp_frame.ritz`: RFC 1035 §4.2.1 two-byte length framing for DNS over
  a TCP byte stream, both the streaming reader and `write_frame`.
- `lib/stream.ritz`: the platform-free half of a TCP exchange: the query's
  frame, and the first received frame that answers the query.
- `lib/name.ritz`: canonical names and suffix matching for policy and cache.
- `lib/transport.ritz`: the `DnsTransport`, `Clock` and `Random` seams.
- `lib/cache.ritz`: the TTL-bounded answer cache, negative entries included.
- `lib/policy.ritz`: split-DNS suffix rules, client profiles and the lease.
- `lib/hosts.ritz`: the hosts file, answered before the cache.
- `lib/resolver.ritz`: the resolver core over those pieces, with a datagram
  and a stream transport: a truncated answer is asked again over the stream.
- `lib/drain.ritz`: releasing a `Vec`'s owning elements from an owner's `Drop`.
- `lib/reverse.ritz`: the `in-addr.arpa` / `ip6.arpa` name for `dig -x`.
- `lib/admin.ritz`, `lib/admin_wire.ritz`: resolvd's admin channel messages
  (status, rule add/del, flush, cache, reload) and the fields, limits and
  wire sizes they are built from.
- `lib/admin_serve.ritz`: what resolvd does with each admin request.
- `lib/ctl.ritz`: `resolvctl`'s command line, output and exit statuses; the
  Harland binary is `projects/dns/harland/src/resolvctl.ritz`.

The lookup half is Linux userspace, over ritzlib's UDP and TCP sockets:

- `lib/transport.ritz`: the `DnsTransport` trait (carry a query to a server,
  return the first matching reply), `Reply`, and `reply_matches`, which drops
  a datagram whose source address/port, ID or question does not match.
- `lib/udp.ritz`: `UdpTransport`, one exchange per socket, with the query ID
  from `getrandom(2)`.
- `lib/tcp.ritz`: `TcpTransport`, one connection per exchange.
- `lib/resolve.ritz`: retries with a per-attempt deadline; a truncated (TC)
  UDP answer is asked again over TCP unless the `QueryPlan` keeps it
  (`+ignore`) or starts on TCP (`+tcp`); and `resolve_servers`, which tries a
  list in order, the lease's DNS servers as dig uses them.
- `lib/config.ritz`: the default server, the first `nameserver` in
  `/etc/resolv.conf`.
- `lib/output.ritz`: dig's header and QUESTION/ANSWER/AUTHORITY/ADDITIONAL
  sections, `;; Query time`, `;; SERVER`, and `+short`.

`src/dig/main.ritz` is the `dig` binary:

```bash
dig [@server] [-p port] [-x addr] [+short] [+norecurse] [+timeout=N] [+tries=N]
    [+tcp | +vc] [+notcp | +novc] [+ignore | +noignore] name [type] [class]
```

As dig does, a truncated UDP answer is asked again over TCP and printed after
`;; Truncated, retrying in TCP mode.`; `+tcp` starts on TCP and `+ignore`
prints the truncated answer instead. It exits 0 when a reply arrived (any
RCODE), 9 when there was no reply or the answer it prints is truncated, and
10 for an internal error — dig's codes. Servers are IPv4 addresses:
ritzlib's sockets are `AF_INET` (an IPv6 `@server` or nameserver is reported
as an internal error).

`src/fixture/main.ritz` is `fixture`, a canned UDP and TCP server (A, MX,
PTR, NXDOMAIN, TC for example.test, and a 40-record `big.example.test` that
is truncated over UDP and whole over TCP). The Harland dig boot
(`projects/harland/tools/test_dig_boot.sh`) runs it on the host, reached from
the guest through QEMU's user network at `10.0.2.2`; `test/test_dig_tc.ritz`
and `test/test_parity.ritz` run it on loopback.

Supported rdata: A, AAAA, NS, CNAME, PTR, MX, TXT, SOA, SRV, and OPT (EDNS0).
Any other type is kept as bytes and printed as `\# <len> <hex>`.

`harland/` is the package `dns-harland`: the Harland programs built on this
codec and on harland's `libnet`. They are a package of their own because
`libnet` depends on `dns`, so `dns` cannot depend on `libnet` back:

- `dig.harland`, shipped as `/bin/dig`; `src/dig_cli.ritz` picks its servers.
- `resolvd`, the resolver service (`src/dns_sys.ritz` answers
  `/sys/net/dns`; `src/sys_mount.ritz` registers it), and its boot-test
  probe `/test/resolvd_probe`.
- `resolve`, `resolvctl` and `confine`, resolvd's clients: a lookup, the
  admin channel (`src/resolvctl_channel.ritz`) and a narrower resolver
  capability for a command.

## Usage

```ritz
import dns.types
import dns.wire

match build_query(0x1234, "example.com", RecordType.A)
    Ok(packet) =>
        match parse_dns_message(@packet)
            Ok(message) => handle(message)
            Err(e) => report(e.describe())
    Err(e) =>
        report(e.describe())
```

A resolver is built over the transport, clock and random seams and answers
from the hosts file, the cache or the servers policy selects:

```ritz
import dns.policy
import dns.resolver

var resolver = resolver_new(transport, clock, random)
resolver.set_policy(policy)
match resolver.resolve("example.com", RecordType.A, "unrestricted")
    Ok(message) => handle(message)
    Err(e) => report(e.describe())
```

## Safety

Every length is checked against what is left of the buffer. Compression
pointers must point strictly backwards, a name is capped at 255 bytes and 127
labels, and a chain is capped at 127 pointer hops. Malformed input is a
`Result` error, never a crash, a hang or an overread.

## Tests

```bash
./rz test dns
./rz test projects/dns/harland   # dns-harland's host tests
```

The codec suite covers every decoded type, round trips, golden responses
(including a compressed CNAME chain and an NXDOMAIN with SOA authority),
malformed input (truncations, bad pointers, length overruns) and a deterministic
random-bytes run. The lookup suite drives `UdpTransport` against a forked
fixture server on 127.0.0.1, tests reply matching (wrong ID, source or
question), the retry and truncation rules, the command line, the dig report,
and compares our QUESTION and ANSWER sections with the system `dig` (skipped
with a reason when `dig` is not installed).
