---
slug: ritz-sec/2026-12-23-ea9077fd9/valet/valet-c1
parent_slug: ritz-sec/2026-12-23-ea9077fd9/valet
title: "valet-C1: Traffic keys outlive a freed server connection"
tags: ["ritz-sec", "chain", "package:valet", "state:proven", "severity:low", "impact:LEAK", "composes:valet-P1"]
---
# valet-C1: Traffic keys outlive a freed server connection

**proven** (the test is red: the hole is open). Severity **low**. Impact `LEAK`.

## Theory

If a server connection is freed, then its traffic keys stay in memory until the pages go, so a memory disclosure before then decrypts the session.

**Entry:** a completed server connection

## Steps

1. `valet-P1` **SECRET** (F5) at `projects/valet/lib/tls.ritz:460`
   - controls: nothing: any completed connection
   - grants: `LEAK`; needs: a read of freed or reused memory
   - tls_server_free wipes the key schedule but not the record keys in conn.

## Proof

`projects/valet/test/test_sec_tls.ritz::test_server_free_wipes_the_record_keys`

The red run:

```text
assertion failed: the server write key is wiped
```
