"""A DNS server whose TCP side never answers: stalled_dns.py

Over UDP on 127.0.0.1 it answers every query with TC set, so the client asks
again over TCP on the same port. There the accept queue is full and nothing
empties it, so the host drops every SYN and the client's connect hangs. It
prints its port once that is so, then one line per query, until it is killed.
"""

from __future__ import annotations

import socket

QR_RD_RA_TC = b"\x83\x80"
FILLERS = 8
CONNECT_TIMEOUT = 0.5


def _pair() -> tuple[socket.socket, socket.socket]:
    """A UDP and a listening TCP socket on one free port."""
    while True:
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.bind(("127.0.0.1", 0))
        tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            tcp.bind(udp.getsockname())
        except OSError:
            udp.close()
            tcp.close()
            continue
        tcp.listen(0)
        return udp, tcp


def _fill(tcp: socket.socket) -> list[socket.socket]:
    """Connect until a connect hangs; the sockets that hold the queue full."""
    held = []
    for _ in range(FILLERS):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(CONNECT_TIMEOUT)
        try:
            s.connect(tcp.getsockname())
        except TimeoutError:
            s.close()
            return held
        held.append(s)
    raise SystemExit(f"the accept queue took {FILLERS} connections and is not full")


def main() -> None:
    udp, tcp = _pair()
    held = _fill(tcp)
    print(f"stalled: listening on 127.0.0.1:{udp.getsockname()[1]}, {len(held)} held", flush=True)
    while True:
        query, peer = udp.recvfrom(2048)
        if len(query) < 12:
            continue
        # The question comes back alone: no answer, authority or extra record.
        end = 12
        while end < len(query) and query[end] != 0:
            end += query[end] + 1
        question = query[12:end + 5]
        udp.sendto(query[:2] + QR_RD_RA_TC + b"\0\1" + bytes(6) + question, peer)
        print("stalled: query answered TC", flush=True)


if __name__ == "__main__":
    main()
