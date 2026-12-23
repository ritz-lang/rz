---
slug: ritz-sec
parent_slug: 
title: "Ritz security reviews"
tags: ["ritz-sec"]
---
# Ritz security reviews

Runs of `/ritz-sec` over the Ritz workspace: SCAN the code for exploit primitives, CHAIN them into
theories, PROVE each theory as a failing test, SEAL it with a fix. One child per run, newest last.
Each run reads top down: the overview, a page per package, a page per chain.

The durable record is in the tree, not here: every sealed chain is a `test_sec_*` test or a fuzz
corpus file that `./rz test` runs.
