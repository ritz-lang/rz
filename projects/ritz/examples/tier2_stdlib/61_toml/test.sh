#!/bin/bash
# Golden test for tomldemo (examples/tier2_stdlib/61_toml): ritzlib.toml.
#
# Run by scripts/regression.sh once per compiler, with CWD=pkg_dir and
# ./tomldemo linked to that compiler's build, so passing here under every
# stage means ritz0 and ritz1 builds agree on every case below.
set -uo pipefail
# Scratch from mktemp -d, removed only by this trap: gates share /tmp,
# so a fixed /tmp name is shared with every other gate.
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

want=$(cat <<'EOF'
entries: 9
  title: text
  version: integer
  ratio: float
  enabled: boolean
  tags: array
  released: text
  package: table
  server: table
  bin: array
title: Ritz demo
version: 3
ratio: 0.25
enabled: true
released: 2026-01-02
tags: 2
  cli
  toml
package.name: tomldemo
package.authors[1]: Grace
server pairs: 4
server.port: 8080
server.limits.burst: 8
server.tls.enabled: false
server.limits as TOML: { conn = 64, burst = 8 }
bins: 2
  a -> src/a.ritz
  b -> src/b.ritz
missing key: none
version as text: none
tags[5]: none
error at 3:5: invalid number or value
error at 2:1: duplicate key
--- written ---
title = "Ritz demo"
version = 3
ratio = 0.25
enabled = true
tags = ["cli", "toml"]
released = "2026-01-02"
package = { name = "tomldemo", authors = ["Ada", "Grace"] }

[server]
host = "localhost"
port = 8080
limits = { conn = 64, burst = 8 }
tls = { enabled = false }

[[bin]]
name = "a"
path = "src/a.ritz"

[[bin]]
name = "b"
path = "src/b.ritz"
--- end ---
round trip equal: true
equal to version = 4: false
EOF
)

out=$(./tomldemo 2>"$T"/err); rc=$?
err=$(cat "$T"/err)
[[ "$rc" == 0 ]]        || fail "tomldemo: exit $rc, want 0"
[[ "$out" == "$want" ]] || fail "tomldemo: stdout
--- got ---
$out
--- want ---
$want"
[[ -z "$err" ]]         || fail "tomldemo: stderr '$err', want nothing"

echo "tomldemo: all cases passed"
