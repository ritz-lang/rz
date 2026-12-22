---
slug: ritz-sec/2026-12-22-3ea4d9696/netstack
parent_slug: ritz-sec/2026-12-22-3ea4d9696
title: "netstack: security review"
tags: ["ritz-sec", "package", "package:netstack", "run:2026-12-22"]
---
# netstack

`projects/harland/netstack`. Chains: 1 sealed. Primitives: 1.

## Chains

| Chain | Severity | State | Impact | What | Page |
|---|---|---|---|---|---|
| `netstack-C1` | low | sealed | FORGE | A port record with a bad protocol is accepted | `ritz-sec/2026-12-22-3ea4d9696/netstack/netstack-c1` |

## Primitives

| Id | Class | Site | The attacker controls | Grants | Needs | In |
|---|---|---|---|---|---|---|
| `netstack-P1` | LEN F2 | `projects/harland/netstack/src/netsnap.ritz:249` | the protocol of a port record | FORGE | nothing | netstack-C1 |
