---
slug: ritz-sec/2026-12-23-ea9077fd9/valet
parent_slug: ritz-sec/2026-12-23-ea9077fd9
title: "valet: security review"
tags: ["ritz-sec", "package", "package:valet", "run:2026-12-23"]
---
# valet

`projects/valet`. Chains: 3 proven, 1 refuted. Primitives: 4.

## Chains

| Chain | Severity | State | Impact | What | Page |
|---|---|---|---|---|---|
| `valet-C4` | medium | refuted | STOP | A run of empty CCS records exhausts the stack | `ritz-sec/2026-12-23-ea9077fd9/valet/valet-c4` |
| `valet-C1` | low | proven | LEAK | Traffic keys outlive a freed server connection | `ritz-sec/2026-12-23-ea9077fd9/valet/valet-c1` |
| `valet-C2` | low | proven | READ | A malformed supported_versions list can select TLS 1.3 | `ritz-sec/2026-12-23-ea9077fd9/valet/valet-c2` |
| `valet-C3` | low | proven | FORGE | A client Finished with trailing data is accepted | `ritz-sec/2026-12-23-ea9077fd9/valet/valet-c3` |

## Primitives

| Id | Class | Site | The attacker controls | Grants | Needs | In |
|---|---|---|---|---|---|---|
| `valet-P1` | SECRET F5 | `projects/valet/lib/tls.ritz:460` | nothing: any completed connection | LEAK | a read of freed or reused memory | valet-C1 |
| `valet-P2` | LEN F2 | `projects/valet/lib/tls.ritz:572` | an odd supported_versions list length | READ | nothing | valet-C2 |
| `valet-P3` | LEN F2 | `projects/valet/lib/tls.ritz:1222` | the length of the client's Finished message | FORGE | the client's own handshake keys | valet-C3 |
| `valet-P4` | STOP F3 | `projects/valet/lib/tls.ritz:992` | the number of buffered change_cipher_spec records | STOP | nothing | valet-C4 |
