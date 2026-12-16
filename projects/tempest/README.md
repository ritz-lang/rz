# Tempest

Web browser built on the Ritz ecosystem - multi-process architecture with full HTML5, CSS, and JavaScript support.

**Part of the [Ritz Ecosystem](../ritz/docs/ECOSYSTEM.md)**

## Overview

Tempest is a web browser built entirely from the Ritz ecosystem libraries. It uses a multi-process architecture where the main browser process manages tabs, navigation, and network requests, while each tab runs in an isolated child process that handles DOM ownership, JavaScript execution, and rendering.

The browser delegates to dedicated ecosystem libraries for each component: Lexis parses HTML and CSS, z8 executes JavaScript, Iris computes layout and painting, Prism composites the final output to the display, cryptosec provides TLS 1.3 for HTTPS, squeeze handles content-encoding, and http implements the wire protocol.

Tempest demonstrates the Ritz ecosystem end-to-end: from raw TCP bytes arriving via Valet, through TLS decryption (cryptosec), HTTP parsing (http), HTML/CSS parsing (Lexis), JavaScript execution (z8), layout (Iris), and final display (Prism).

## Features

> **Planned/partial.** The list below describes the design, not what runs today. See [Status](#status).

- Multi-process architecture (browser process + per-tab processes)
- HTML5 parsing via Lexis with streaming incremental rendering
- CSS cascade and computed styles via Lexis
- JavaScript execution via z8 (ECMAScript engine)
- Layout engine via Iris (block, inline, flexbox)
- Display compositing via Prism (windows, GPU layers)
- HTTP/1.1, HTTP/2, and HTTP/3 via http library
- TLS 1.3 HTTPS via cryptosec
- gzip/deflate content encoding via squeeze
- Tab isolation - a crashing tab cannot affect the browser

## Installation

```bash
# Build from source (run from the monorepo root; `rz` sets RITZ_PATH itself)
./rz build tempest
```

This builds both declared binaries, `build/debug/tempest` and
`build/debug/tempest-tab` (exit 0 since AGAST #3609). `./rz test tempest` runs
the `.ritz` tests under `test/`.

If tempest is ever excused as a known build failure, the reason is stated in
one place: its `gate = "build"` entry in [`known-failures/`](../../known-failures/).
This README does not copy it.

## Usage

`tempest-dump` prints a page or a local HTML file as text:

```
tempest-dump https://example.com/              # fetch and dump a page
tempest-dump page.html                         # dump a local file
tempest-dump --dump-styles page.html           # each element's computed style
```

Indium ships it as `/bin/tempest-dump` (the `tempest-dump.harland` bin): the
same program, dialling through netd with grab's Harland dial and resolving
names through resolvd. `tools/test_indium_boot.sh` boots it against
`test/page_server.py` on the host.

Today `tempest` accepts only `--help`. Run with no arguments, it starts the
browser event loop, reports opening one tab and shuts down. It does not fetch
or render anything.

The intended CLI is:

```
tempest https://example.com                    # open a URL
tempest --debug-layout https://example.com     # with layout debugging
```

Neither works yet: the URL argument is ignored.

```ritz
# Browser process entry point
import http { Client }
import cryptosec { TlsContext }
import lexis { HtmlParser }
import z8.api { Engine }
import iris { RenderEngine }
import prism { Window }

pub fn main(args: Span<StrView>) -> i32
    let window = prism_create_window(800, 600, "Tempest")
    let tab = spawn_tab_process(window.id)
    tab.navigate(args[1])
    event_loop(window)
    0
```

```ritz
# Tab process entry point (tab_process.ritz)
pub fn main(args: Span<StrView>) -> i32
    let renderer = iris_connect(prism_connect())
    let js_engine = z8_create()
    let parser = lexis_create(renderer, js_engine)
    let net = http_client_new()

    # Fetch and render the page
    let resp = net.get(url)
    parser.feed(resp.body, resp.body_len)
    0
```

## Architecture

```
Browser Process
  Tab management | Navigation | Network | UI chrome

Tab Process (one per tab)
  Lexis (parse) -> DOM (owned) <- z8 (JS)
                     |
                  StyleEvent
                     |
                   Iris (layout, paint)
                     |
                  IPC to Prism

Prism (display server)
  Compositor -> Framebuffer -> Screen
```

## Dependencies

- `http` - HTTP/1.1, HTTP/2, HTTP/3 wire protocol
- `cryptosec` - TLS 1.3 for HTTPS
- `squeeze` - Content-Encoding (gzip, deflate)
- `lexis` - HTML5 and CSS parsing
- `iris` - Layout, painting, and layer compositing
- `z8` - JavaScript engine
- `prism` - Display server and window compositor

## Status

**`tempest-dump` works; the graphical browser does not browse yet.**

`tempest-dump URL|FILE` prints a page as text, the way `lynx -dump` does:
blocks on their own lines, headings underlined, lists bulleted or numbered,
links numbered with a list of references at the end, and `head`, `script`
and `style` left out. It fetches `http://` and `https://` addresses through
[grab](../grab)'s client (names resolved with [dns](../dns), redirects
followed, gzip and deflate undone by [squeeze](../squeeze)) and parses with
[lexis](../lexis). A page that declares a charset other than UTF-8, in its
Content-Type or a `<meta>`, is refused by name. `./rz test tempest` checks it
against fixture pages and a local HTTP server; `tempest-dump
https://example.com/` prints that page.

`tempest-dump --dump-styles URL|FILE` prints every element, indented by
depth, with its computed style (`lib/styles`): display, colour, font,
width and height, margin, padding, border and flex, each line that is not
at its initial value. The page's `<style>` elements and `<link
rel=stylesheet>` sheets (fetched against the page's address, or read beside
the file) cascade with lexis over its user-agent sheet, with each element's
`style` attribute. `test/fixtures/styles/` holds the expected tables.
Attribute selectors don't match yet: lexis's `ElementInfo` asks for
attributes through a function with no element to read them from.

The `tempest` and `tempest-tab` binaries are scaffolding: the browser and tab
processes, the multi-process architecture and basic navigation exist in
source, but nothing is drawn.

`tempest-dump` runs a page's scripts through [z8](../z8) before the text
dump, in document order: inline ones, and external ones fetched the way the
page was (`src` resolved against its address, or beside the file). A
script sees a DOM subset over Tempest's own document (`lib/document.ritz`,
`lib/z8_bridge.ritz`): `document.getElementById`, `querySelector` (tag,
`#id`, `.class` and descendant combinators), `createElement`,
`createTextNode`, `appendChild`, `removeChild`, `textContent`,
`getAttribute`/`setAttribute`, `addEventListener`, `dispatchEvent` and
`click()` with bubbling, and `DOMContentLoaded`/`load` once the scripts have
run; `console.log` goes to stderr. A script that throws or does not parse is
reported on stderr, the rest still run and the page is dumped.
`test/fixtures/scripts/` holds pages and their expected dumps.

What each piece does with a page today, measured, and the milestones from a
headless dump to a Prism window: [docs/BROWSER.md](docs/BROWSER.md).

## License

MIT License - see LICENSE file
