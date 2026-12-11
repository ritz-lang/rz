#!/usr/bin/env python3
"""Answer one HTTP request on stdin/stdout the way wttr.in's `?format=3` does.

The Prism steven stage starts QEMU with
`guestfwd=tcp:10.0.2.100:80-cmd:python3 weather_responder.py`, so each guest
connection to 10.0.2.100:80 runs this with the connection as its stdio. It
reads the request head, and answers `GET /PLACE?...` with the one line
`PLACE: sunny +21C`. Nothing leaves the host.
"""

import sys
from urllib.parse import unquote, urlsplit

FORECAST = "sunny +21C"


def answer(request_line: str) -> bytes:
    parts = request_line.split()
    if len(parts) < 2 or parts[0] != "GET":
        body, status = "only GET\n", "405 Method Not Allowed"
    else:
        place = unquote(urlsplit(parts[1]).path.strip("/")) or "Here"
        body, status = f"{place}: {FORECAST}\n", "200 OK"
    data = body.encode()
    head = (f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\n"
            f"Content-Length: {len(data)}\r\nConnection: close\r\n\r\n")
    return head.encode() + data


def main() -> int:
    stdin = sys.stdin.buffer
    request_line = stdin.readline().decode("latin-1")
    while True:
        line = stdin.readline()
        if line in (b"", b"\r\n", b"\n"):
            break
    sys.stdout.buffer.write(answer(request_line))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
