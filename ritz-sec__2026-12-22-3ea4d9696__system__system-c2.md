---
slug: ritz-sec/2026-12-22-3ea4d9696/system/system-c2
parent_slug: ritz-sec/2026-12-22-3ea4d9696/system
title: "system-C2: A new app reads the last app's stream bytes"
tags: ["ritz-sec", "chain", "package:system", "state:sealed", "severity:medium", "impact:READ", "composes:system-P2"]
---
# system-C2: A new app reads the last app's stream bytes

**sealed** (was red, is fixed, the test holds it). Severity **medium**. Impact `READ`.

## Theory

If an app attaches right after netd closed another inside a pass, then P2 posts the closed app's held stream bytes on the new app's ring, so it reads another app's data.

**Entry:** an attach that follows a close inside a pass

## Steps

1. `system-P2` **RACE** (F8) at `projects/harland/system/src/netsvc.ritz:4308`
   - controls: when its attachment slot is taken
   - grants: `READ`; needs: the slot's last app was closed inside a pass with bytes held
   - close_app only marked connections for abort; they kept their attachment index, and flush_holds runs before the tick that resets them.

## Proof

`projects/harland/system/test/test_netsvc.ritz::test_attach_refuses_the_last_apps_held_bytes`

The red run:

```text
assertion failed: the new app reads nothing of the old one's stream
```

## Seal

close_app clears the connection's attachment and send-limit entry at once.
