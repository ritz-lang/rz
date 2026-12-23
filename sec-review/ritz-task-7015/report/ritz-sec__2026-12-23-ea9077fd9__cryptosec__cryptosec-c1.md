---
slug: ritz-sec/2026-12-23-ea9077fd9/cryptosec/cryptosec-c1
parent_slug: ritz-sec/2026-12-23-ea9077fd9/cryptosec
title: "cryptosec-C1: Traffic keys outlive a freed client"
tags: ["ritz-sec", "chain", "package:cryptosec", "state:proven", "severity:low", "impact:LEAK", "composes:cryptosec-P1"]
---
# cryptosec-C1: Traffic keys outlive a freed client

**proven** (the test is red: the hole is open). Severity **low**. Impact `LEAK`.

## Theory

If a client connection is freed, then its traffic keys stay in memory, so a later memory disclosure decrypts the recorded session.

**Entry:** a completed client connection

## Steps

1. `cryptosec-P1` **SECRET** (F5) at `projects/cryptosec/lib/tls13_client.ritz:287`
   - controls: nothing: any completed connection
   - grants: `LEAK`; needs: a read of freed or reused memory
   - tls_client_free wipes the key schedule but not conn.read_state/write_state, which hold copies of the traffic keys and IVs.

## Proof

`projects/valet/test/test_sec_tls.ritz::test_client_free_wipes_the_record_keys`

The red run:

```text
assertion failed: the client write key is wiped
```
