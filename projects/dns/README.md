# dns

DNS for Ritz: the RFC 1035 wire codec and the resolver core that decides
which server answers, caches the reply and follows CNAMEs.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md).** The Harland
resolver that uses it is designed in
[`projects/harland/docs/DNS.md`](../harland/docs/DNS.md).

## Overview

`projects/dns` is pure Ritz with no I/O. It imports only the ritzlib core, so a
kernel or a userspace service can use it. A parsed message owns an arena; names
and raw rdata are bounds into it, and a failed parse frees everything it built.

- `lib/types.ritz`: the message tree, per-type rdata, and `DnsError`.
- `lib/wire.ritz`: `parse_message`, `encode_message`, and `build_query`.
- `lib/text.ritz`: RFC 1035 presentation text and RFC 3597 generic rdata.
- `lib/tcp_frame.ritz`: RFC 1035 §4.2.1 two-byte length framing for DNS over
  a TCP byte stream, both the streaming reader and `write_frame`.
- `lib/name.ritz`: canonical names and suffix matching for policy and cache.
- `lib/transport.ritz`: the `DnsTransport`, `Clock` and `Random` seams.
- `lib/cache.ritz`: the TTL-bounded answer cache, negative entries included.
- `lib/policy.ritz`: split-DNS suffix rules, client profiles and the lease.
- `lib/hosts.ritz`: the hosts file, answered before the cache.
- `lib/resolver.ritz`: the resolver core over those pieces.
- `lib/drain.ritz`: releasing a `Vec`'s owning elements from an owner's `Drop`.

Supported rdata: A, AAAA, NS, CNAME, PTR, MX, TXT, SOA, SRV, and OPT (EDNS0).
Any other type is kept as bytes and printed as `\# <len> <hex>`.

## Usage

```ritz
import lib.types
import lib.wire

match build_query(0x1234, "example.com", RecordType.A)
    Ok(packet) =>
        match parse_message(@packet)
            Ok(message) => handle(message)
            Err(e) => report(e.describe())
    Err(e) =>
        report(e.describe())
```

A resolver is built over the transport, clock and random seams and answers
from the hosts file, the cache or the servers policy selects:

```ritz
import lib.policy
import lib.resolver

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
```

The suite covers every decoded type, round trips, golden responses
(including a compressed CNAME chain and an NXDOMAIN with SOA authority),
malformed input (truncations, bad pointers, length overruns) and a deterministic
random-bytes run.
