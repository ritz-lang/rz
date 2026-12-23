---
slug: ritz-sec/2026-12-23-ea9077fd9/valet/valet-c3
parent_slug: ritz-sec/2026-12-23-ea9077fd9/valet
title: "valet-C3: A client Finished with trailing data is accepted"
tags: ["ritz-sec", "chain", "package:valet", "state:proven", "severity:low", "impact:FORGE", "composes:valet-P3"]
---
# valet-C3: A client Finished with trailing data is accepted

**proven** (the test is red: the hole is open). Severity **low**. Impact `FORGE`.

## Theory

If the client's Finished record carries bytes after verify_data, then the server completes the handshake, where RFC 8446 5.1 wants it refused.

**Entry:** the client's Finished record

## Steps

1. `valet-P3` **LEN** (F2) at `projects/valet/lib/tls.ritz:1222`
   - controls: the length of the client's Finished message
   - grants: `FORGE`; needs: the client's own handshake keys
   - process_client_finished checks 32 bytes of verify_data but not that the message, or the record, ends there.

## Proof

`projects/valet/test/test_sec_tls.ritz::test_server_refuses_data_after_the_client_finished`

The red run:

```text
assertion failed: refused; left: 2 right: -1
```
