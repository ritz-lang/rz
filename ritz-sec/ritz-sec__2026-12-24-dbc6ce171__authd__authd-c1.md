---
slug: ritz-sec/2026-12-24-dbc6ce171/authd/authd-c1
parent_slug: ritz-sec/2026-12-24-dbc6ce171/authd
title: "authd-C1: A bundle bit that names no grant is stored"
tags: ["ritz-sec", "chain", "package:authd", "state:refuted", "severity:medium", "impact:FORGE", "composes:authd-P1"]
---
# authd-C1: A bundle bit that names no grant is stored

**refuted** (the test was green before any fix). Severity **medium**. Impact `FORGE`.

## Theory

If a request carries an unknown bundle bit, then the account keeps it, so a later grant takes effect that nobody gave.

**Entry:** A request on the login channel

## Steps

1. `authd-P1` **OPEN** (F6) at `projects/authd/lib/wire.ritz:231`
   - controls: the 32 bundle bits of an AddUser or Grant
   - grants: `FORGE`; needs: nothing
   - The decoded word reaches the stored bundle, which session_caps maps to capabilities.

## Proof

`projects/authd/test/test_account.ritz::test_bundle_from_bits_refuses_unknown_bits`

Refuted by:

```text
Bundle.from_bits answers None and decode_request BadBundle.
```
