---
slug: ritz-sec/2026-12-22-3ea4d9696/system/system-c4
parent_slug: ritz-sec/2026-12-22-3ea4d9696/system
title: "system-C4: An app takes a restored listener's TCP port"
tags: ["ritz-sec", "chain", "package:system", "state:sealed", "severity:low", "impact:FORGE", "composes:system-P4"]
---
# system-C4: An app takes a restored listener's TCP port

**sealed** (was red, is fixed, the test holds it). Severity **low**. Impact `FORGE`.

## Theory

If a snapshot has a listener's port with no protocol, then P4 restores it as UDP, so another app can bind the same TCP port.

**Entry:** the snapshot a netd successor restores, written by an older build

## Steps

1. `system-P4` **OPEN** (F6) at `projects/harland/system/src/netsvc_snapshot.ritz:768`
   - controls: a port record without a protocol
   - grants: `FORGE`; needs: a snapshot from a build before the protocol field
   - An absent protocol reads as UDP, a listener's included, so its TCP port looks free.

## Proof

`projects/harland/system/test/test_netsvc_snapshot.ritz::test_restore_refuses_a_listeners_port_to_the_next_tcp_bind`

The red run:

```text
assertion failed: the listener holds its TCP port
```

## Seal

svc_restore_all marks each live listener's endpoint as TCP.
