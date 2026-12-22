---
slug: ritz-sec/2026-12-22-3ea4d9696/netstack/netstack-c1
parent_slug: ritz-sec/2026-12-22-3ea4d9696/netstack
title: "netstack-C1: A port record with a bad protocol is accepted"
tags: ["ritz-sec", "chain", "package:netstack", "state:sealed", "severity:low", "impact:FORGE", "composes:netstack-P1"]
---
# netstack-C1: A port record with a bad protocol is accepted

**sealed** (was red, is fixed, the test holds it). Severity **low**. Impact `FORGE`.

## Theory

If a port record names protocol 273, then P1 reads it as UDP, so a corrupt record is taken as a good one.

**Entry:** the snapshot a netd successor restores

## Steps

1. `netstack-P1` **LEN** (F2) at `projects/harland/netstack/src/netsnap.ritz:249`
   - controls: the protocol of a port record
   - grants: `FORGE`; needs: nothing
   - The field was narrowed to u8 before it was checked, and ICMP, which has no ports, was accepted.

## Proof

`projects/harland/netstack/test/test_netsnap.ritz::test_ports_restore_refuses_a_protocol_without_ports`

The red run:

```text
assertion failed: refused
```

## Seal

port_proto compares the whole value and allows TCP and UDP only.
