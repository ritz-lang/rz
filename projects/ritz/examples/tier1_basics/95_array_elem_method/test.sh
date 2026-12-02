#!/bin/bash
# A method on an element of a global or field `[N]S` array runs on the
# element itself: each bump is visible to the next read.
out=$(./array_elem_method) || exit 1
expected=$'11 10 0\n10 20 0\n10\n11 36'
[ "$out" = "$expected" ] || { echo "unexpected output: $out"; exit 1; }
