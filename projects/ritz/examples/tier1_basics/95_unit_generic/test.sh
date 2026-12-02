#!/bin/bash
# Generic fns and a generic struct instantiated with `T = ()`.
out=$(./unit_generic) || exit 1
[ "$out" = "ok err wrap" ] || { echo "unexpected output: $out"; exit 1; }
