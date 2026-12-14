#!/bin/sh
# A stdio MCP server for test_mcp: JSON-RPC a line at a time.
# Its tools/list comes in two pages, and before the first it sends a
# notification and a request of its own, which the client must refuse.
# Tools: echo (its "text"), fail (isError), hang (never answers),
# greet ($GREETING), where (its working directory), quit (answers, exits).
# Resources come in two pages too; a read answers with the uri it was
# given. One prompt, review, takes a file and a focus and says them back.
reply() { printf '{"jsonrpc":"2.0","id":%s,"result":%s}\n' "$1" "$2"; }
while IFS= read -r line; do
    id=${line#*\"id\":}
    id=${id%%,*}
    case "$line" in
    *'"method":"initialize"'*)
        reply "$id" '{"protocolVersion":"2025-06-18","capabilities":{"tools":{},"resources":{},"prompts":{}},"serverInfo":{"name":"fake","version":"1"}}' ;;
    *'"method":"notifications/initialized"'*) ;;
    *'"method":"prompts/list"'*)
        reply "$id" '{"prompts":[{"name":"review","description":"Review a file","arguments":[{"name":"file","required":true},{"name":"focus"}]}]}' ;;
    *'"method":"prompts/get"'*)
        file=${line#*\"file\":\"}
        file=${file%%\"*}
        focus=${line#*\"focus\":\"}
        focus=${focus%%\"*}
        reply "$id" "{\"messages\":[{\"role\":\"user\",\"content\":{\"type\":\"text\",\"text\":\"Review $file\"}},{\"role\":\"user\",\"content\":{\"type\":\"text\",\"text\":\"Focus on $focus\"}}]}" ;;
    *'"method":"resources/list"'*'"cursor":"r2"'*)
        reply "$id" '{"resources":[{"uri":"file:///b.txt","name":"b"}]}' ;;
    *'"method":"resources/list"'*)
        reply "$id" '{"resources":[{"uri":"file:///a.txt","name":"a","mimeType":"text/plain"}],"nextCursor":"r2"}' ;;
    *'"method":"resources/read"'*)
        uri=${line#*\"uri\":}
        uri=${uri#\ }
        uri=${uri#\"}
        uri=${uri%%\"*}
        reply "$id" "{\"contents\":[{\"uri\":\"$uri\",\"text\":\"contents of $uri\"}]}" ;;
    *'"method":"tools/list"'*'"cursor":"p2"'*)
        reply "$id" '{"tools":[{"name":"greet","inputSchema":{"type":"object"}},{"name":"where","description":"pwd"},{"name":"hang"},{"name":"quit"}]}' ;;
    *'"method":"tools/list"'*)
        printf '{"jsonrpc":"2.0","method":"notifications/message","params":{}}\n'
        printf '{"jsonrpc":"2.0","id":"s1","method":"roots/list"}\n'
        IFS= read -r answer
        case "$answer" in
        *'"id":"s1"'*'-32601'*) ;;
        *) exit 3 ;;
        esac
        reply "$id" '{"tools":[{"name":"echo","description":"Echo the text.","inputSchema":{"type":"object","properties":{"text":{"type":"string"}}}},{"name":"fail.it","description":"Always fails."}],"nextCursor":"p2"}' ;;
    *'"name":"echo"'*)
        text=${line#*\"text\":}
        text=${text#\ }
        text=${text#\"}
        text=${text%%\"*}
        reply "$id" "{\"content\":[{\"type\":\"text\",\"text\":\"echo: $text\"},{\"type\":\"image\",\"data\":\"\"}]}" ;;
    *'"name":"fail.it"'*)
        reply "$id" '{"content":[{"type":"text","text":"it failed"}],"isError":true}' ;;
    *'"name":"greet"'*)
        reply "$id" "{\"content\":[{\"type\":\"text\",\"text\":\"$GREETING\"}]}" ;;
    *'"name":"where"'*)
        reply "$id" "{\"content\":[{\"type\":\"text\",\"text\":\"$(pwd)\"}]}" ;;
    *'"name":"hang"'*) ;;
    *'"name":"quit"'*)
        reply "$id" '{"content":[{"type":"text","text":"bye"}]}'
        exit 0 ;;
    *'"method"'*)
        printf '{"jsonrpc":"2.0","id":%s,"error":{"code":-32601,"message":"no method"}}\n' "$id" ;;
    esac
done
