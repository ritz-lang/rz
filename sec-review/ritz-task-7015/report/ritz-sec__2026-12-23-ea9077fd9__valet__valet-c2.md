---
slug: ritz-sec/2026-12-23-ea9077fd9/valet/valet-c2
parent_slug: ritz-sec/2026-12-23-ea9077fd9/valet
title: "valet-C2: A malformed supported_versions list can select TLS 1.3"
tags: ["ritz-sec", "chain", "package:valet", "state:proven", "severity:low", "impact:READ", "composes:valet-P2"]
---
# valet-C2: A malformed supported_versions list can select TLS 1.3

**proven** (the test is red: the hole is open). Severity **low**. Impact `READ`.

## Theory

If the list length is odd, then the parser reads one byte past the list, so a version that is not in it counts as offered.

**Entry:** a ClientHello from any TCP peer

## Steps

1. `valet-P2` **LEN** (F2) at `projects/valet/lib/tls.ritz:572`
   - controls: an odd supported_versions list length
   - grants: `READ`; needs: nothing
   - The loop reads a pair whose second byte lies one past the list; the ClientHello is unauthenticated.

## Proof

`projects/valet/test/test_sec_tls.ritz::test_supported_versions_refuses_a_version_past_its_list`

The red run:

```text
assertion failed: the second byte lies past the extension; left: 1 right: 0
```
