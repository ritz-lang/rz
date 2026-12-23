---
slug: ritz-sec/2026-12-23-ea9077fd9/cryptosec
parent_slug: ritz-sec/2026-12-23-ea9077fd9
title: "cryptosec: security review"
tags: ["ritz-sec", "package", "package:cryptosec", "run:2026-12-23"]
---
# cryptosec

`projects/cryptosec`. Chains: 2 proven. Primitives: 2.

## Chains

| Chain | Severity | State | Impact | What | Page |
|---|---|---|---|---|---|
| `cryptosec-C1` | low | proven | LEAK | Traffic keys outlive a freed client | `ritz-sec/2026-12-23-ea9077fd9/cryptosec/cryptosec-c1` |
| `cryptosec-C2` | low | proven | FORGE | Plaintext bytes after the ServerHello are silently ignored | `ritz-sec/2026-12-23-ea9077fd9/cryptosec/cryptosec-c2` |

## Primitives

| Id | Class | Site | The attacker controls | Grants | Needs | In |
|---|---|---|---|---|---|---|
| `cryptosec-P1` | SECRET F5 | `projects/cryptosec/lib/tls13_client.ritz:287` | nothing: any completed connection | LEAK | a read of freed or reused memory | cryptosec-C1 |
| `cryptosec-P2` | OPEN F6 | `projects/cryptosec/lib/tls13_client.ritz:531` | bytes after the ServerHello inside its record | FORGE | a position on the path | cryptosec-C2 |
