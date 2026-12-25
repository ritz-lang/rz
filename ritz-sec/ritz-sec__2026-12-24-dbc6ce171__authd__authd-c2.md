---
slug: ritz-sec/2026-12-24-dbc6ce171/authd/authd-c2
parent_slug: ritz-sec/2026-12-24-dbc6ce171/authd
title: "authd-C2: A store line with an unknown grant word opens"
tags: ["ritz-sec", "chain", "package:authd", "state:refuted", "severity:low", "impact:FORGE", "composes:authd-P2"]
---
# authd-C2: A store line with an unknown grant word opens

**refuted** (the test was green before any fix). Severity **low**. Impact `FORGE`.

## Theory

If a store line names a word that is no grant, then it is read as some other bundle, so a session holds what was not granted.

**Entry:** The account store

## Steps

1. `authd-P2` **OPEN** (F6) at `projects/authd/lib/store.ritz:374`
   - controls: the bundle field of a store line
   - grants: `FORGE`; needs: write access to the store
   - parse_store reads the words that decide what a session holds.

## Proof

`projects/authd/test/test_account.ritz::test_bundle_renders_and_parses`

Refuted by:

```text
parse_bundle answers None and the store is refused as corrupt.
```
