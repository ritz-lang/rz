---
slug: ritz-sec/2026-12-24-dbc6ce171/authd
parent_slug: ritz-sec/2026-12-24-dbc6ce171
title: "authd: security review"
tags: ["ritz-sec", "package", "package:authd", "run:2026-12-24"]
---
# authd

`projects/authd`. Chains: 2 refuted. Primitives: 2.

## Chains

| Chain | Severity | State | Impact | What | Page |
|---|---|---|---|---|---|
| `authd-C1` | medium | refuted | FORGE | A bundle bit that names no grant is stored | `ritz-sec/2026-12-24-dbc6ce171/authd/authd-c1` |
| `authd-C2` | low | refuted | FORGE | A store line with an unknown grant word opens | `ritz-sec/2026-12-24-dbc6ce171/authd/authd-c2` |

## Primitives

| Id | Class | Site | The attacker controls | Grants | Needs | In |
|---|---|---|---|---|---|---|
| `authd-P1` | OPEN F6 | `projects/authd/lib/wire.ritz:231` | the 32 bundle bits of an AddUser or Grant | FORGE | nothing | authd-C1 |
| `authd-P2` | OPEN F6 | `projects/authd/lib/store.ritz:374` | the bundle field of a store line | FORGE | write access to the store | authd-C2 |
