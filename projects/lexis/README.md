# Lexis

HTML5 and CSS parser for the Tempest web browser - streaming tokenization, DOM events, and style cascade.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

Lexis is the parsing layer for the Tempest web browser. It transforms raw HTML and CSS source bytes into structured DOM events and computed styles that Tempest can use to build and update its DOM tree. The parser is streaming - it processes input incrementally and emits events as they occur, enabling the browser to begin rendering before the full document has loaded.

The HTML tokenizer implements the HTML5 parsing algorithm as a state machine, handling the quirks and error recovery requirements of real-world web content. The CSS parser resolves the cascade, specificity, and inheritance rules to produce a `ComputedStyle` for each element. Lexis delivers `ComputedStyle` objects to Tempest, which forwards them as `StyleEvent` streams to Iris for layout and rendering.

## Features

> **Planned/partial.** The list below describes the design, not what runs today. See [Status](#status).

- HTML5 streaming tokenizer (state machine)
- Incremental DOM event emission - render before full load
- CSS parser with selector engine
- Cascade resolution (specificity, inheritance, `!important`)
- Computed style calculation
- `document.write()` token stream injection for JavaScript
- Error recovery for malformed HTML
- Full CSS selector matching (class, ID, element, pseudo-class)

## Installation

```bash
# Build from source (run from the monorepo root; `rz` sets RITZ_PATH itself)
./rz build lexis
```

This builds `build/debug/lexis` (exit 0 since AGAST #3689). The binary is a
demo: it tokenizes a built-in HTML snippet, parses a built-in stylesheet and
loads it into the style engine. It takes no input file (`--help` prints usage).
`./rz test lexis` runs the `.ritz` tests under `test/`.

If lexis is ever excused as a known build failure, the reason is stated in one
place: its `gate = "build"` entry in [`known-failures/`](../../known-failures/).
This README does not copy it.

## Usage

```ritz
import lib.event { EventSink, TextEvent }
import lib.lexis { HtmlParser, html_parser_new, html_parser_run, css_parse }

# A sink implements EventSink: on_element_start, on_element_end, on_text,
# on_comment, ... (see lib/event.ritz). The parser owns it by value.
var parser = html_parser_new(page_text, my_sink)
html_parser_run(parser)                 # tokenizes and builds to EOF
# the sink is parser.tree_builder.sink

let sheet = css_parse(stylesheet_text)
```

Text and attribute values reach the sink as UTF-8, with character
references (numeric and the full WHATWG named table) decoded. The contents
of `script`, `style`, `title`, `textarea` and the other raw-text elements
arrive as text events, never as markup.

## Dependencies

Lexis has no required dependencies beyond `ritzlib`. Future integration with Iris and Prism for pipeline testing is planned.

## Status

`./rz build lexis` and `./rz test lexis` pass. The library parses a whole
document held in memory (`html_parser_new` + `html_parser_run`) into events
for an `EventSink`; it does not yet take input incrementally, so
`document.write()` and feeding bytes as they arrive are not supported.
Parts of tree construction are simplified (tables, the adoption agency
algorithm, foreign content). The `lexis` binary is a demo that parses
built-in snippets and takes no input file.

## License

MIT License - see LICENSE file
