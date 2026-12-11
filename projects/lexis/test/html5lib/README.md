# html5lib tree-construction tests

The `.dat` files here are copied unchanged from
[html5lib-tests](https://github.com/html5lib/html5lib-tests) at commit
`9329e64694e7835d0dcff9811e22856ef6ad16f9`, directory `tree-construction/`:
the last revision before the suite moved to web-platform-tests. They are
under the MIT license (`LICENSE`).

## The driver

`test/test_html5lib.ritz` (run by `./rz test lexis`) reads each file, parses
every case's `#data` as a whole document (or, for a `#document-fragment`
case, as a fragment in that context element) and writes the tree with
`dump_html5lib` (`lib/html/tree_dump.ritz`), which must equal the case's
`#document` byte for byte. It prints one summary line per file and one for
all of them, then `FAIL <file> #<index>: <data>` for each failing case, the
first few with the whole got/want dump.

Cases are skipped, and counted by reason, when they need something lexis
does not do:

- `#script-on`: the scripting flag;
- `<svg ` or `<math ` in the expected tree, or a fragment context with a
  namespace prefix (`svg path`): foreign content;
- a line for the case in `skips.txt`.

The test fails when fewer than 90% of all cases pass, or when any case that
is not skipped fails: a known failure belongs in `skips.txt` with its reason.

## skips.txt

One case per line, `<file>.dat <case-index> <reason>`, the index counted
from 0 within its file. A line starting with `#` is a comment. A listed case
is not parsed at all, so a case that hangs the parser can be listed too.

```
tests1.dat 76 tokenizer: an attribute name past 256 bytes is cut short (open #6285)
```
