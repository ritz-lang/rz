---
slug: ritz-sec/2026-12-22-3ea4d9696/system/system-c3
parent_slug: ritz-sec/2026-12-22-3ea4d9696/system
title: "system-C3: A restored count stops netd"
tags: ["ritz-sec", "chain", "package:system", "state:sealed", "severity:low", "impact:STOP", "composes:system-P3"]
---
# system-C3: A restored count stops netd

**sealed** (was red, is fixed, the test holds it). Severity **low**. Impact `STOP`.

## Theory

If a snapshot carries a taken count near the top of u64, then P3 overflows on the first pass, so every app loses the network.

**Entry:** the snapshot a netd successor restores

## Steps

1. `system-P3` **STOP** (F2) at `projects/harland/system/src/netsvc_snapshot.ritz:532`
   - controls: the taken count of a connection record
   - grants: `STOP`; needs: nothing
   - send_limit adds the send room to the restored count; near the top of u64 the sum overflows and stops netd.

## Proof

`projects/harland/system/test/test_netsvc_snapshot.ritz::test_restore_refuses_a_written_count_no_stream_reaches`

The red run:

```text
assertion failed: refused
```

## Seal

svc_slot_restore refuses a count above TAKEN_MAX, and compares pend_at and pend_len without adding them.
