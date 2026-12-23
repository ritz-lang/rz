#!/usr/bin/env python3
"""fnsplit.py <in.ll> <fn regex> <only.ll> <rest.ll>: split a module by function; prints the names taken."""
import re, sys
src, rx, a, b = sys.argv[1:5]
L = open(src).read().split("\n")
def sig(l):                       # a define line as a declare
    s = l.replace("define ", "declare ", 1)
    s = re.sub(r"\s*(personality .*)?\{\s*$", "", s); s = re.sub(r"\s*!dbg !\d+", "", s)
    s = re.sub(r"\b(internal|private|available_externally|linkonce_odr|weak_odr|weak|dso_local)\s+", "", s)
    s = re.sub(r" %[-\w.$]+(?=[,)])", "", s)
    return re.sub(r'\ssection "[^"]*"|\salign \d+(?=\s*$)', "", s)
only, rest, took, i = [], [], [], 0
while i < len(L):
    l = L[i]
    if l.startswith("define "):
        j = i
        while L[j] != "}": j += 1
        name = re.search(r'@("?[^"( ]+"?)\(', l).group(1); body = L[i:j+1]
        body[0] = body[0].replace("define internal ", "define ").replace("define private ", "define ")
        hit = re.search(rx, name); 
        if hit: took.append(name)
        (only if hit else rest).extend(body); (rest if hit else only).append(sig(l)); i = j + 1; continue
    m = re.match(r'(@[\w.$"-]+) = (.*)', l)
    if m and not re.search(r"\b(external|private)\b", m.group(2)):   # one owner: rest
        d = m.group(2).replace("internal ", "")
        rest.append(f"{m.group(1)} = {d}")
        t = re.search(r"\b(global|constant)\s+(.*)", d); ty = t.group(2)
        dep = 0
        for k, c in enumerate(ty):
            dep += c in "[{<("; dep -= c in "]}>)"
            if c == " " and dep == 0: ty = ty[:k]; break
        only.append(f"{m.group(1)} = external {t.group(1)} {ty}")
    else: only.append(l); rest.append(l)
    i += 1
open(a, "w").write("\n".join(only)); open(b, "w").write("\n".join(rest)); print(" ".join(took))
