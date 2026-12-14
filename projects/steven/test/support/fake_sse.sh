#!/bin/sh
# An SSE MCP listener for test_mcp_sse, run as steven runs its own: the
# config arrives as one JSON line on stdin. After an event of another name
# it names the endpoint, with the folder it runs in as the feed, then
# relays each feed.N the test's fake POST writes (lines already
# `<event> <data>`), in order, once feed.N.done is there.
IFS= read -r config
case "$config" in
*'"url":"https://mcp.example/sse"'*'"Authorization":"Bearer k"'*) ;;
*) exit 3 ;;
esac
here=$(pwd)
echo "progress {\"done\":1}"
echo "endpoint /messages?feed=$here"
n=1
parent=$PPID
while :; do
    # Stop with the test: when the process that started us is gone (a
    # failed test does not drop its server) or its scratch folder is.
    while [ ! -f "$here/feed.$n.done" ]; do
        kill -0 "$parent" 2>/dev/null && [ -d "$here" ] || exit 0
        sleep 0.02
    done
    cat "$here/feed.$n"
    n=$((n + 1))
done
