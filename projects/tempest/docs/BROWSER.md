# The browser: what works today, and the plan

Tempest is the browser. The name stays here: Aaron decided (#5880) that
`projects/tempest` remains the browser and the window manager keeps the name
prism-wm, so nothing moves. This note is the plan for the Browser epic
(#5879): what each piece does today, measured, and the milestones B1 to B5
with their gates and cards.

## 1. Measured today

Measured on `4cef3b25e` (2026-12-06) on Linux x86_64, with ritz1_bootstrap
through `./rz`. Every row is a command you can rerun from the workspace root.

### Builds and suites

| Package | Role in the browser | `./rz build` | `./rz test` |
|---|---|---|---|
| tempest | the shell | exit 0 | 13 tests, 3 files, pass |
| lexis | HTML and CSS parse, cascade | exit 0 | 238 tests, 12 files, pass |
| iris | layout and paint | exit 0 | 83 tests, 7 files, pass |
| grab | HTTP(S) fetch CLI | exit 0 | 154 tests, 10 files, pass |
| http | HTTP/1.1 wire library | nothing to build | 683 tests, 31 files, pass |
| sage | the old JS interpreter | exit 0 | 176 tests, 5 files, pass |
| z8 | the JS engine replacing sage | exit 0 | 477 tests, 31 files, pass |

Green suites say little here: what follows is what each piece does with a
page.

### What a page goes through

| Piece | Command | Works | Fails |
|---|---|---|---|
| tempest | `projects/tempest/build/debug/tempest https://example.com` | prints that it opened a tab and exits 0 | everything else: it ignores the URL, and its network, document, lexis, iris and sage bridges are stubs (`lib/*.ritz` TODOs) |
| lexis HTML | `projects/lexis/build/debug/lexis --tree FILE` on [`fixtures/`](fixtures/) | doctype, head/body insertion, nesting of inline elements, attributes (quoted, unquoted, boolean), comments, void elements, `<p>` closed by a block start tag, `</p>` `</h1>` `</b>` `</a>`; the plain-HTTP body of example.com parses to the right tree | see [lexis HTML](#lexis-html) |
| lexis CSS | `./rz test lexis` (`test_cascade`, `test_style_engine`, `test_cascade_declarations`); `tempest-dump --dump-styles FILE` | stylesheet parse, the UA stylesheet's `display`, selector matching, specificity, inheritance, `!important`, the style attribute, shorthand expansion (see [lexis CSS](#lexis-css)) | attribute selectors (`ElementInfo` has no element to read attributes from); `font` and `background` shorthands; a `font-family` list keeps its first name |
| iris (old render tree) | `./rz test iris`, `projects/iris/build/debug/iris --test` | block layout: auto width, padding/border/margin, collapsing margins, `display: none` | inline boxes are empty (`test_inline_child_is_empty_for_now`); paint has no text (`lib/paint/mod.ritz` TODO); nothing feeds it lexis output |
| iris.core (new) | `./rz test iris` (`test_core_*`) | flex rows and columns, grow/shrink, wrap, grid tracks, stack, measure protocol, keyed diff | no CSS lowering yet (I9 #5759); paint is I2 #5752, in flight |
| grab, HTTP | `grab -H 'Host: example.com' -o out.html http://<example.com's IPv4>/` | exit 0, 577-byte page | |
| grab, HTTPS | `grab -k https://127.0.0.1:18443/index.html` against `openssl s_server -tls1_3 -WWW` | TLS 1.3 handshake and body | |
| grab, public HTTPS | `grab https://example.com/` | | exit 6: no resolver (#5741, in flight). By IP literal, exit 60 "tls protocol error": no host name, so no SNI. `--cacert` against a certificate with an IP SAN fails "certificate does not match the hostname" |
| sage | `projects/sage/build/debug/sage FILE.js` | functions, loops, arrays, objects, `typeof`, `console.log` | no `JSON`; no DOM |
| z8 | `projects/z8/build/debug/z8 FILE.js` | | exit 1 "z8: engine not implemented": no parser yet (#5973), VM dispatch is #5804 |

The local TLS server for the HTTPS row:

```sh
d=$(mktemp -d)
cp projects/tempest/docs/fixtures/basic.html "$d/index.html"
cd "$d"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
    -keyout k.pem -out c.pem -days 1 -subj /CN=127.0.0.1
openssl s_server -accept 18443 -cert c.pem -key k.pem -tls1_3 -WWW
```

### lexis HTML

`lexis --tree` prints the tree lexis's tree builder makes, one node per
line. On the fixtures:

- **End tags of block elements are dropped.** `stack_has_element_in_scope`
  in `lib/html/tree_builder.ritz` is a loop whose body is `pass`, so it
  always says "not in scope", and `</div>`, `</ul>`, `</ol>`, `</table>`
  are ignored. In `basic.html` everything after the first list ends up
  inside the nested `<li>`. `close_element` pops one node whatever its
  target.
- **No implied end tags.** `<li>first<li>second` nests the second item in
  the first (`test_tree_builder_start_tag.ritz` pins the same wrong shape
  for `<dt>` inside `<li>`). `<td>cell<td>cell2` nests the cells.
- **No table modes.** Every table insertion mode forwards to "in body": no
  implied `<tbody>`, no foster parenting.
- **No adoption agency.** `<b>bold <i>both</b> italic</i>` leaves
  " italic" inside `<b>`; the spec moves it into a new `<i>`.
- **The tokenizer** follows the standard's state machine (character
  references, escaped script data, DOCTYPE identifiers, CDATA) and passes
  the vendored html5lib-tests tokenizer suites
  (`projects/lexis/test/test_html5lib_tokenizer.ritz`) but for their
  ProcessingInstruction cases. It still switches to RCDATA, RAWTEXT and
  script data by tag name itself, not on the tree builder's word.
- After `</script></body></html>` (example.com) the builder emits a stray
  `<head>`-close and a second `<body>`.

### lexis CSS

Cascading `body { color: black; font-size: 20px }`, `p { color: red;
margin: 1px 2px }`, `.a { color: green }`, `#main { color: blue;
border-left-width: 9px }` and `p.a { border-left-width: 5px !important }`
over `<body><p id=main class=a>` measured `border-left-width` 9px (the
cascade sorted whole rules by an importance flag nothing set) and `margin`
as one declaration holding 1px. B2 (#5883) made `!important` per
declaration and expands `margin`, `padding`, `border*` and `flex` into
longhands; `tempest-dump --dump-styles test/fixtures/styles/cascade.html`
in `projects/tempest` prints that page's styles.

## 2. Milestones

Each milestone ends in a command a person can run and a gate CI runs.

| Id | Milestone | Gate | Cards |
|---|---|---|---|
| B0 | this note | the table above, rerunnable | #5881 |
| B1 | headless fetch, parse and text dump on Linux (`lynx -dump`-like), local file or http(s) URL | fixture pages give expected dumps; https://example.com by hand | #5882; the tree builder #5974 and tokenizer #5975 to their html5lib-tests bars; the resolver #5741 for public URLs |
| B2 | computed styles over the B1 DOM, `--dump-styles` | expected style tables: specificity, inheritance, `!important`, shorthand expansion | #5883 |
| B3 | block and inline layout through Iris, `--dump-layout`, a raster | expected box tables at two widths; a golden image through Iris I2 | #5976 (inline formatting, box tree), Iris I9 #5759 (CSS boxes onto iris.core, flex), after I1 #5751 and I2 #5752 |
| B4 | the browser as a Prism toplevel | it appears, resizes with Configure and repaints on damage | #5977 (the dump on Harland), then #5582 (Prism M5.3) |
| B5 | scripts through z8 | fixture pages whose scripts change the DOM give the expected dump | #5978, after z8's parser #5973 and VM #5804 |

The order is a chain: B1 makes the tree every later milestone reads; B2
styles it; B3 lays it out; B4 shows it; B5 makes it change. B4a (#5977) and
B5 (#5978) can start as soon as B1 lands and their own dependencies clear;
they don't wait for B3.

### Decisions this plan takes

- **One process first.** The README's multi-process design (a browser
  process and tab processes over IPC) waits until there is something to
  isolate. B1 to B3 are one binary with subcommands (`--dump`,
  `--dump-styles`, `--dump-layout`), host-tested.
- **The fetch is grab's.** Tempest's `lib/network.ritz` (raw sockets, C-style
  constants, TODO imports) is replaced by the client grab is built on (http,
  cryptosec's TLS, squeeze), not grown.
- **lexis's output is the contract.** Tempest builds its document from
  lexis's events; `lexis --tree` is the reference view of a parse, and the
  html5lib-tests suites are the bar for it.
- **Computed styles move to Tempest's side**, as iris/docs/DESIGN.md §11
  says: Iris is a UI toolkit; CSS boxes are lowered onto it (I9), not
  modelled inside it.
- **z8, not sage.** Tempest keeps sage in its `ritz.toml` until B5 replaces
  `sage_bridge` with `z8_bridge` (z8's ZM5, DESIGN.md §8.3); no new work goes
  into sage.
