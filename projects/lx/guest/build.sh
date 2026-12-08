#!/bin/sh
# Static musl hello: one unknown syscall, a write, then exit.
# musl-gcc -static -no-pie -O2 -s -o hello-musl hello.c
set -eu
cd "$(dirname "$0")"
musl-gcc -static -no-pie -O2 -s -o hello-musl hello.c
