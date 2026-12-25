---
slug: ritz-sec/2026-12-24-dbc6ce171/prism/prism-c1
parent_slug: ritz-sec/2026-12-24-dbc6ce171/prism
title: "prism-C1: An app with no grants runs a command with all of the account's"
tags: ["ritz-sec", "chain", "package:prism", "state:sealed", "severity:high", "impact:FORGE", "composes:prism-P1"]
---
# prism-C1: An app with no grants runs a command with all of the account's

**sealed** (was red, is fixed, the test holds it). Severity **high**. Impact `FORGE`.

## Theory

If an app that lists no grant sends `run LINE`, then the terminal the session starts holds every grant of the account, so the app captures every process's packets or powers the machine off.

**Entry:** An app's session-control line, sent by any program of the desktop

## Steps

1. `prism-P1` **OPEN** (F6) at `projects/prism/src/broker/session.ritz:558`
   - controls: the command line of a `run` request
   - grants: `FORGE`; needs: an app the user started, which holds a control line
   - submit parses the line and plan_for_terminal starts the registry terminal on it, whose entry lists every account grant.

## Proof

`projects/prism/test/test_broker_session.ritz::test_session_line_from_an_app_holds_no_more_than_the_app`

The red run:

```text
assertion failed: an app that lists none gets none through a terminal
```

## Seal

Session.line_grants gives a requested line the terminal's grants only from the session's own programs, and otherwise those the sender's entry lists too.
