---
slug: ritz-sec/2026-12-24-dbc6ce171/prism
parent_slug: ritz-sec/2026-12-24-dbc6ce171
title: "prism: security review"
tags: ["ritz-sec", "package", "package:prism", "run:2026-12-24"]
---
# prism

`projects/prism`. Chains: 1 sealed. Primitives: 1.

## Chains

| Chain | Severity | State | Impact | What | Page |
|---|---|---|---|---|---|
| `prism-C1` | high | sealed | FORGE | An app with no grants runs a command with all of the account's | `ritz-sec/2026-12-24-dbc6ce171/prism/prism-c1` |

## Primitives

| Id | Class | Site | The attacker controls | Grants | Needs | In |
|---|---|---|---|---|---|---|
| `prism-P1` | OPEN F6 | `projects/prism/src/broker/session.ritz:558` | the command line of a `run` request | FORGE | an app the user started, which holds a control line | prism-C1 |
