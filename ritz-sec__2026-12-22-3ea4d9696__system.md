---
slug: ritz-sec/2026-12-22-3ea4d9696/system
parent_slug: ritz-sec/2026-12-22-3ea4d9696
title: "system: security review"
tags: ["ritz-sec", "package", "package:system", "run:2026-12-22"]
---
# system

`projects/harland/system`. Chains: 1 theory, 4 sealed. Primitives: 5.

## Chains

| Chain | Severity | State | Impact | What | Page |
|---|---|---|---|---|---|
| `system-C1` | medium | sealed | FORGE | An app sends UDP from a port another app holds | `ritz-sec/2026-12-22-3ea4d9696/system/system-c1` |
| `system-C2` | medium | sealed | READ | A new app reads the last app's stream bytes | `ritz-sec/2026-12-22-3ea4d9696/system/system-c2` |
| `system-C5` | low | theory | SPIN | One app slows a pass for every other app | `ritz-sec/2026-12-22-3ea4d9696/system/system-c5` |
| `system-C3` | low | sealed | STOP | A restored count stops netd | `ritz-sec/2026-12-22-3ea4d9696/system/system-c3` |
| `system-C4` | low | sealed | FORGE | An app takes a restored listener's TCP port | `ritz-sec/2026-12-22-3ea4d9696/system/system-c4` |

## Primitives

| Id | Class | Site | The attacker controls | Grants | Needs | In |
|---|---|---|---|---|---|---|
| `system-P1` | OPEN F6 | `projects/harland/system/src/netsvc.ritz:4747` | the handle of an APP_SEND_TO | FORGE | a live TCP listener of its own | system-C1 |
| `system-P2` | RACE F8 | `projects/harland/system/src/netsvc.ritz:4308` | when its attachment slot is taken | READ | the slot's last app was closed inside a pass with bytes held | system-C2 |
| `system-P3` | STOP F2 | `projects/harland/system/src/netsvc_snapshot.ritz:532` | the taken count of a connection record | STOP | nothing | system-C3 |
| `system-P4` | OPEN F6 | `projects/harland/system/src/netsvc_snapshot.ritz:768` | a port record without a protocol | FORGE | a snapshot from a build before the protocol field | system-C4 |
| `system-P5` | CAP F3 | `projects/harland/system/src/netsvc.ritz:3187` | the number of APP_HOLD requests in one pass | SPIN | its event ring full and unread | system-C5 |
