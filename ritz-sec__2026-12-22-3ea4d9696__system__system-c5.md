---
slug: ritz-sec/2026-12-22-3ea4d9696/system/system-c5
parent_slug: ritz-sec/2026-12-22-3ea4d9696/system
title: "system-C5: One app slows a pass for every other app"
tags: ["ritz-sec", "chain", "package:system", "state:theory", "severity:low", "impact:SPIN", "composes:system-P5"]
---
# system-C5: One app slows a pass for every other app

**theory** (not run: nobody knows). Severity **low**. Impact `SPIN`.

## Theory

If an app with a full unread event ring fills its request ring with APP_HOLD, then P5 scans the event ring for each one, so other apps wait longer for that pass.

**Entry:** an attached app's request ring, any local app

## Steps

1. `system-P5` **CAP** (F3) at `projects/harland/system/src/netsvc.ritz:3187`
   - controls: the number of APP_HOLD requests in one pass
   - grants: `SPIN`; needs: its event ring full and unread
   - Each APP_HOLD may scan the whole event ring, so one full request ring costs up to APP_REQ_DEPTH times APP_DEPTH descriptor reads in a pass. Bounded, not measured.
