# Unified diff fixtures

The oracle is real git (DESIGN.md section 5). For each case, `<name>.expected`
is what `git diff --no-index --no-color` prints for the case's two sides,
except for two documented rewrites:

- the `index <old>..<new>` line is dropped. Its two blob IDs are the object
  layer's input; `lib/diff.ritz` renders from text alone.
- `diff --git`, `---` and `+++` name the case's logical path instead of the
  probe files git was handed (`A`/`B`, or `/dev/null`). An absent side still
  prints `/dev/null`.

Every other byte — mode headers, hunk ranges, context, function-context
headings, CRLF, and `\ No newline at end of file` — is git's output unchanged.

`cases.tsv` is the manifest. Its columns are tab-separated:

```
name  path  old  new  old_mode  new_mode  src_prefix  dst_prefix  context
```

`old` and `new` are `1` or `0` for whether the side exists; the content is
`<name>.before` / `<name>.after`. `old_mode`/`new_mode` are git's octal
modes.
`rename_pair.expected` is `rename_delete.expected` followed by
`rename_create.expected`: how git without rename detection shows a move.

Regenerate with the pinned git (2.53.0) from the repository root:

```bash
python3 projects/deckard/test/fixtures/diff/generate.py
```
