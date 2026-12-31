#!/usr/bin/env python3
"""Deepest static kernel-stack chain of an ELF (lxk): a frame per function
from its prologue (pushes, `sub $N,%rsp`, return address), edges from direct
calls and tail calls, recursion collapsed to its largest member, indirect
calls not followed. Usage: kstack_chain.py ELF TOP ROOT VIA prints the
deepest chain from ROOT (syscall_entry) that passes through VIA (a symbol,
e.g. commit_image__d1636908 or walk_rest$HostLinks_GuestSearch__...), and
its total up to and including host_call_as."""
import re
import subprocess
import sys
from collections import defaultdict

elf = sys.argv[1]
top = int(sys.argv[2]) if len(sys.argv) > 2 else 5
dis = subprocess.run(["objdump", "-d", "--no-show-raw-insn", elf],
                     capture_output=True, text=True, check=True).stdout

fn_re = re.compile(r"^[0-9a-f]+ <([^>]+)>:$")
call_re = re.compile(r"\scall\s+[0-9a-f]+ <([^>+]+)>")
jmp_re = re.compile(r"\sjmp\s+[0-9a-f]+ <([^>+]+)>$")
sub_re = re.compile(r"\ssub\s+\$0x([0-9a-f]+),%rsp")
frame = {}
calls = defaultdict(set)
indirect = 0
cur = None
in_prologue = 0
for line in dis.splitlines():
    m = fn_re.match(line)
    if m:
        cur = m.group(1)
        frame[cur] = 8          # return address
        in_prologue = 12
        continue
    if cur is None:
        continue
    if in_prologue > 0:
        in_prologue -= 1
        if re.search(r"\spush\s", line):
            frame[cur] += 8
        s = sub_re.search(line)
        if s:
            frame[cur] += int(s.group(1), 16)
    c = call_re.search(line)
    if c:
        calls[cur].add(c.group(1))
        continue
    j = jmp_re.search(line)   # tail call to another function
    if j and j.group(1) != cur:
        calls[cur].add(j.group(1))
        continue
    if re.search(r"\scall\s+\*", line):
        indirect += 1

# Tarjan SCC (iterative)
index = {}
low = {}
onstack = set()
stack = []
comp = {}
comps = []
counter = 0
for root in frame:
    if root in index:
        continue
    work = [(root, iter(sorted(calls[root])))]
    index[root] = low[root] = counter
    counter += 1
    stack.append(root)
    onstack.add(root)
    while work:
        v, it = work[-1]
        nxt = next(it, None)
        if nxt is not None:
            if nxt not in frame:
                continue
            if nxt not in index:
                index[nxt] = low[nxt] = counter
                counter += 1
                stack.append(nxt)
                onstack.add(nxt)
                work.append((nxt, iter(sorted(calls[nxt]))))
            elif nxt in onstack:
                low[v] = min(low[v], index[nxt])
            continue
        work.pop()
        if work:
            low[work[-1][0]] = min(low[work[-1][0]], low[v])
        if low[v] == index[v]:
            members = []
            while True:
                w = stack.pop()
                onstack.discard(w)
                comp[w] = len(comps)
                members.append(w)
                if w == v:
                    break
            comps.append(members)

cframe = [max(frame[m] for m in ms) for ms in comps]
cedges = defaultdict(set)
for v, outs in calls.items():
    for w in outs:
        if w in comp and v in comp and comp[v] != comp[w]:
            cedges[comp[v]].add(comp[w])
# Components come out in reverse topological order: callees first.
best = [0] * len(comps)
nxt_of = [None] * len(comps)
for c in range(len(comps)):
    b, n = 0, None
    for d in cedges[c]:
        if best[d] > b:
            b, n = best[d], d
    best[c] = cframe[c] + b
    nxt_of[c] = n


# Deepest chain from sys.argv[3] that passes through sys.argv[4]: the deepest
# path from the root down to it, then best[] below it.
root, via = comp[sys.argv[3]], comp[sys.argv[4]]
# longest path root->c (inclusive of c), components in topological order (callers first)
down = {root: cframe[root]}; prev = {root: None}
for c in reversed(range(len(comps))):
    if c not in down: continue
    for d in cedges[c]:
        v = down[c] + cframe[d]
        if v > down.get(d, -1): down[d] = v; prev[d] = c
if via not in down: print("unreachable"); sys.exit()
up = []; k = via
while k is not None: up.append(k); k = prev[k]
up.reverse(); k = nxt_of[via]
while k is not None: up.append(k); k = nxt_of[k]
total = sum(cframe[k] for k in up); part = 0
for k in up:
    part += cframe[k]
    if any(m.startswith('host_call_as') for m in comps[k]): break
names = [f"{max(comps[k], key=lambda m: frame[m])}:{cframe[k]}" for k in up]
print(f"{total} B via {sys.argv[4]}, {part} B up to host_call_as")
print("   " + " > ".join(names))
