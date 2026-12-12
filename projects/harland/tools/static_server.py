#!/usr/bin/env python3
# tools/static_server.py - serve one directory read-only on a loopback port.
#
# Usage: static_server.py <directory> <lifetime-seconds>
#
# Binds 127.0.0.1 on an ephemeral port, prints it as the first line, and
# stops itself after the lifetime, so a failed boot test leaves nothing behind.

import functools
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    directory, lifetime = sys.argv[1], int(sys.argv[2])
    handler = functools.partial(Quiet, directory=directory)
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    print(server.server_address[1], flush=True)
    threading.Timer(lifetime, server.shutdown).start()
    server.serve_forever()


if __name__ == "__main__":
    main()
