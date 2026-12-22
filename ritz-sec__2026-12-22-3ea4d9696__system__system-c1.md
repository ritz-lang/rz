---
slug: ritz-sec/2026-12-22-3ea4d9696/system/system-c1
parent_slug: ritz-sec/2026-12-22-3ea4d9696/system
title: "system-C1: An app sends UDP from a port another app holds"
tags: ["ritz-sec", "chain", "package:system", "state:sealed", "severity:medium", "impact:FORGE", "composes:system-P1"]
---
# system-C1: An app sends UDP from a port another app holds

**sealed** (was red, is fixed, the test holds it). Severity **medium**. Impact `FORGE`.

## Theory

If an app's request ring carries an APP_SEND_TO naming its TCP listener's handle, then P1 sends the datagram from that port number, so the app speaks as whichever app holds the UDP port.

**Entry:** an attached app's request ring, any local app

## Steps

1. `system-P1` **OPEN** (F6) at `projects/harland/system/src/netsvc.ritz:4747`
   - controls: the handle of an APP_SEND_TO
   - grants: `FORGE`; needs: a live TCP listener of its own
   - app_send looked the port up by handle alone; with separate TCP and UDP port spaces the number can be another app's UDP port.

## Proof

`projects/harland/system/test/test_netsvc.ritz::test_send_to_refuses_a_listeners_handle`

The red run:

```text
assertion failed: no datagram leaves from the listener's port
```

## Seal

AppPorts.port_of takes the protocol; app_send asks for UDP.
