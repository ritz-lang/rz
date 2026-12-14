---
name: harland-app
description: Make a Ritz program on Indium that uses the network, arguments or files - the package layout rz new makes, how libraries are imported, and a whole program that fetches a URL over HTTP and prints it. Fetch it before you write such a program.
---
# A program on Indium

## The package

`rz new NAME` (Bash: `rz new NAME`) writes:

```
NAME/ritz.toml            the manifest: [package], one [[bin]] for Harland, [dependencies]
NAME/src/main.ritz        the entry: pub fn main(args: Span<StrView>) -> i32
NAME/src/greeting.ritz    a helper module, imported as `import src.greeting { greeting }`
NAME/test/test_NAME.ritz  one [[test]] function
```

Build and run with Bash in the project: `cd NAME; rz build`, then
`cd NAME; rz run` or `cd NAME; rz run -- ARG ...`. `args[0]` is the program name; the first
argument is `args[1]`, and `args.len` counts them all. Return 0 from `main`
on success and anything else on failure.

Leave `ritz.toml` alone. A library from /src/rz/projects is imported by its
package name with no [dependencies] entry: `import grab.fetch { fetch }`
finds /src/rz/projects/grab/lib/fetch.ritz, and the build pulls in what
grab itself depends on.

## Fetching a URL

`grab` (the fetcher in /bin, and the library /src/rz/projects/grab) is the
model. `grab.fetch.fetch` takes the URL, the request options, a function
that dials TCP and a function that looks up a host name. On Indium those are
`dial_harland` (grab.harland_dial, TCP through the network service) and
`lookup_host` (libnet.resolve_client, the resolver service). It follows
redirects, speaks HTTPS for an `https://` URL, and returns the last reply
with its body decoded.

This whole program prints the weather for a place from wttr.in. The second,
optional argument names another server that answers the same way.

```ritz
# weather: print the weather for a place.
#
#   weather [PLACE] [SERVICE]
#
# PLACE defaults to the server's guess from the caller's address; SERVICE
# defaults to wttr.in, whose `?format=3` reply is one line of text.

import ritzlib.span { Span, span_from_vec }
import ritzlib.string { String, string_from, string_new }
import ritzlib.strview { StrView }

import grab.fetch { Fetched, fetch }
import grab.harland_dial { dial_harland }
import http.netd { NetdStream }
import grab.options { Options }
import libnet.resolve_client { lookup_host }

const DEFAULT_SERVICE: StrView = "http://wttr.in/"
const ONE_LINE: StrView = "?format=3"
const HTTP_OK: u16 = 200

# The request URL: the service, the place, and the one-line format.
fn weather_url(args: Span<StrView>) -> String
    var url: String = string_from(DEFAULT_SERVICE)
    if args.len > 2
        url = string_from(args[2])
    if args.len > 1
        url.push_str(args[1])
    url.push_str(ONE_LINE)
    url

pub fn main(args: Span<StrView>) -> i32
    let url: String = weather_url(args)
    let opts: Options = Options.for_url(url.as_view())
    let got: Fetched = match fetch<NetdStream>(url.as_view(), @opts, dial_harland, lookup_host)
        Ok(reply) => reply
        Err(e) =>
            let why: String = e.describe()
            eprint("weather: {why.as_view()}\n")
            return 1
    if got.status != HTTP_OK
        let status: u16 = got.status
        eprint("weather: the server answered {status}\n")
        return 1
    var text: String = string_new()
    text.push_span(span_from_vec<u8>(@got.body))
    print("{text.as_view().trim()}\n")
    0
```

What to notice: `fetch` is generic over the stream type, named in angle
brackets; a `Result` is taken apart with `match`, and the error arm
`return`s; the body is bytes (`Vec<u8>`), copied into a `String` to print.
An `https://` URL needs nothing more: the same call checks the certificate
against the system roots.

## Files and the environment

- `ritzlib.fs`: `read_file(path) -> Result<String, Errno>`, `write_file(path, text)`, `list_dir`, `is_file`, `is_dir`, `path_join`. An `Errno`'s `message()` is its text.
- `ritzlib.os.env`: `env_get("NAME") -> Option<StrView>`.
- Fetch `ritz-errors` before you design your own error type, and `ritz-text` before you parse a reply.
