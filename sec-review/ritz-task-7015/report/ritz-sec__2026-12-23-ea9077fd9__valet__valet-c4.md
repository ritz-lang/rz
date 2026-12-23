---
slug: ritz-sec/2026-12-23-ea9077fd9/valet/valet-c4
parent_slug: ritz-sec/2026-12-23-ea9077fd9/valet
title: "valet-C4: A run of empty CCS records exhausts the stack"
tags: ["ritz-sec", "chain", "package:valet", "state:refuted", "severity:medium", "impact:STOP", "composes:valet-P4"]
---
# valet-C4: A run of empty CCS records exhausts the stack

**refuted** (the test was green before any fix). Severity **medium**. Impact `STOP`.

## Theory

If a client sends 819 empty change_cipher_spec records at once, then the recursion exhausts the stack, so the worker dies.

**Entry:** records from a TCP peer after the server's flight

## Steps

1. `valet-P4` **STOP** (F3) at `projects/valet/lib/tls.ritz:992`
   - controls: the number of buffered change_cipher_spec records
   - grants: `STOP`; needs: nothing
   - One recursive call per buffered CCS record, before the client is authenticated.

## Proof

`projects/valet/test/test_sec_tls.ritz::test_server_survives_a_buffer_of_empty_change_cipher_specs`

Refuted by:

```text
MAX_HANDSHAKE_INPUT caps the depth at 819 calls, which the 8 MB process stack holds.
```
