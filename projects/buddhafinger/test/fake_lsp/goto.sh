# Definition answers other.ritz beside the open file, at the `e` of
# `pub fn elsewhere` (line 0, character 7). Hover is unused.
read_msg
send "$CAPS"
read_msg
uri=
while read_msg; do
  m="$D/msg.$n"
  id=$(sed -n 's/^{"jsonrpc":"2.0","method":"[^"]*","id":\([0-9]*\).*/\1/p' "$m")
  case $(cat "$m") in
    *'"method":"textDocument/didOpen"'*|*'"method":"textDocument/didChange"'*)
      uri=$(sed -n 's/.*"uri":"\([^"]*\)".*/\1/p' "$m" | head -n 1)
      v=$(version)
      send '{"jsonrpc":"2.0","method":"textDocument/publishDiagnostics","params":{"uri":"'"$uri"'","version":'"$v"',"diagnostics":[]}}' ;;
    *'"method":"textDocument/definition"'*)
      base=$(printf '%s' "$uri" | sed 's|/[^/]*$||')
      send '{"jsonrpc":"2.0","id":'"$id"',"result":{"uri":"'"$base"'/other.ritz","range":{"start":{"line":0,"character":7},"end":{"line":0,"character":16}}}}' ;;
  esac
done
