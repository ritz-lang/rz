---
slug: ritz-sec/2026-12-23-ea9077fd9/cryptosec/cryptosec-c2
parent_slug: ritz-sec/2026-12-23-ea9077fd9/cryptosec
title: "cryptosec-C2: Plaintext bytes after the ServerHello are silently ignored"
tags: ["ritz-sec", "chain", "package:cryptosec", "state:proven", "severity:low", "impact:FORGE", "composes:cryptosec-P2"]
---
# cryptosec-C2: Plaintext bytes after the ServerHello are silently ignored

**proven** (the test is red: the hole is open). Severity **low**. Impact `FORGE`.

## Theory

If the ServerHello's record carries more bytes, then the client drops them and completes the handshake, where RFC 8446 5.1 wants it refused.

**Entry:** the server's first record, from anyone on the path

## Steps

1. `cryptosec-P2` **OPEN** (F6) at `projects/cryptosec/lib/tls13_client.ritz:531`
   - controls: bytes after the ServerHello inside its record
   - grants: `FORGE`; needs: a position on the path
   - process_server_hello consumes the whole record but hashes only the ServerHello, so trailing bytes are dropped unseen.

## Proof

`projects/valet/test/test_sec_tls.ritz::test_client_refuses_data_after_the_server_hello`

The red run:

```text
assertion failed: refused; left: 1 right: -1
```
