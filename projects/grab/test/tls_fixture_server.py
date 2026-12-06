#!/usr/bin/env python3
# test/tls_fixture_server.py - the hermetic HTTP and HTTPS servers the TLS
# tests fetch.
#
# Like fixture_server.py, but binds two loopback ports: plain HTTP and an
# OpenSSL-backed HTTPS listener that serves the certificate and key named on
# the command line. It prints the plain port, then the TLS port, one per
# line, then serves until killed or its lifetime passes (`--lifetime SECS`,
# default 60). The extra endpoints let a plain request redirect to https and
# an https request redirect back to http, so a fetch can cross the scheme
# boundary either way; each redirect names the host the request did, so a
# guest that reaches the fixture by another address follows it there.
# Given `--ca FILE`, `/ca.pem` serves that bundle over either port. When the
# host has IPv6 loopback, plain HTTP is also served on [::1] at the same
# port, which a slirp guest reaches as [fec0::2].

import os
import socket
import ssl
import sys
import threading
from http.server import ThreadingHTTPServer

from fixture_server import Handler as BaseHandler
from fixture_server import lifetime


class Handler(BaseHandler):
    http_port = 0
    tls_port = 0
    ca_pem = None

    def asked_host(self):
        """The host part of the request's Host header (IPv4 or a name)."""
        host = self.headers.get("Host", "127.0.0.1")
        return host.rsplit(":", 1)[0]

    def respond(self, head):
        if self.path == "/to-tls":
            self.redirect(302, "https://%s:%d/body" % (self.asked_host(), self.tls_port))
        elif self.path == "/to-http":
            self.redirect(302, "http://%s:%d/body" % (self.asked_host(), self.http_port))
        elif self.path == "/ca.pem" and self.ca_pem is not None:
            self.plain(200, self.ca_pem, head)
        else:
            super().respond(head)


class Http6Server(ThreadingHTTPServer):
    address_family = socket.AF_INET6
    daemon_threads = True


class TlsServer(ThreadingHTTPServer):
    daemon_threads = True
    context = None

    def get_request(self):
        sock, addr = self.socket.accept()
        try:
            secure = self.context.wrap_socket(sock, server_side=True)
        except (ssl.SSLError, OSError):
            sock.close()
            raise
        return secure, addr

    # A client that refuses the certificate aborts the handshake: that is the
    # case under test, not a server fault.
    def handle_error(self, request, client_address):
        pass


def argument(name):
    args = sys.argv[1:]
    for i, value in enumerate(args):
        if value == name and i + 1 < len(args):
            return args[i + 1]
    return None


def main():
    cert = argument("--cert")
    key = argument("--key")
    if cert is None or key is None:
        print("usage: tls_fixture_server.py --cert FILE --key FILE"
              " [--ca FILE] [--lifetime SECS]", file=sys.stderr)
        return 2
    ca = argument("--ca")
    if ca is not None:
        with open(ca, "rb") as f:
            Handler.ca_pem = f.read()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    tlsd = TlsServer(("127.0.0.1", 0), Handler)
    tlsd.daemon_threads = True
    tlsd.context = context

    Handler.http_port = httpd.server_address[1]
    Handler.tls_port = tlsd.server_address[1]
    print(Handler.http_port, flush=True)
    print(Handler.tls_port, flush=True)

    try:
        httpd6 = Http6Server(("::1", Handler.http_port), Handler)
        threading.Thread(target=httpd6.serve_forever, daemon=True).start()
    except OSError:
        pass                    # no IPv6 loopback: the IPv4 servers are the promise

    threading.Timer(lifetime(sys.argv[1:]), lambda: os._exit(0)).start()
    threading.Thread(target=tlsd.serve_forever, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
