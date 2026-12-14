"""The screen a GL display shows, read over QEMU's VNC server.

QMP's screendump has no surface on a GL display (egl-headless, the Venus
machine): the scanout is a host texture. egl-headless reads that texture
back on every flush for a VNC client, so a VNC read is the picture the
display shows, which guest memory is not: the session paints its frame in
guest memory and presents it whole (prism backend/harland_fb present).

A minimal RFB 3.8 client: no security, 32-bit true colour, raw encoding,
one whole-screen update per read, following the screen's size.
"""
from __future__ import annotations

import socket
import struct
import time

PROTOCOL = b"RFB 003.008\n"
SECURITY_NONE = 1
SET_PIXEL_FORMAT = 0
SET_ENCODINGS = 2
UPDATE_REQUEST = 3
SERVER_UPDATE = 0
SERVER_COLOURS = 1
SERVER_BELL = 2
SERVER_CUT_TEXT = 3
ENCODING_RAW = 0
# The pseudo-encoding by which the server says the screen changed size.
ENCODING_DESKTOP_SIZE = -223
# 32 bits a pixel, depth 24, little-endian, true colour, 8 bits a channel,
# red at bit 16, green at 8, blue at 0: B G R X in memory.
PIXEL_FORMAT = struct.pack(">BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)


class VncScreen:
    """A connection to QEMU's VNC server at a unix socket path."""

    def __init__(self, path: str, deadline: float):
        while True:
            self.sock = socket.socket(socket.AF_UNIX)
            try:
                self.sock.connect(path)
                break
            except OSError:
                self.sock.close()
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        self.sock.settimeout(10)
        if self._exact(12)[:4] != b"RFB ":
            raise ConnectionError("not an RFB server")
        self.sock.sendall(PROTOCOL)
        count = self._exact(1)[0]
        if count == 0:
            raise ConnectionError("the VNC server refused the connection")
        if SECURITY_NONE not in self._exact(count):
            raise ConnectionError("the VNC server asks for a password")
        self.sock.sendall(bytes([SECURITY_NONE]))
        if struct.unpack(">I", self._exact(4))[0] != 0:
            raise ConnectionError("VNC security failed")
        self.sock.sendall(b"\x01")  # shared
        self.width, self.height = struct.unpack(">HH", self._exact(4))
        self._exact(16)  # the server's pixel format: replaced below
        self._exact(struct.unpack(">I", self._exact(4))[0])  # the desktop name
        self.sock.sendall(struct.pack(">B3x", SET_PIXEL_FORMAT) + PIXEL_FORMAT)
        self.sock.sendall(struct.pack(">BxHii", SET_ENCODINGS, 2, ENCODING_RAW, ENCODING_DESKTOP_SIZE))

    def close(self) -> None:
        self.sock.close()

    def _exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("the VNC server closed the connection")
            out += chunk
        return bytes(out)

    def read(self) -> tuple[int, int, bytes]:
        """(width, height, RGB bytes) of the whole screen now."""
        self.sock.sendall(struct.pack(">BBHHHH", UPDATE_REQUEST, 0, 0, 0, self.width, self.height))
        while True:
            kind = self._exact(1)[0]
            if kind == SERVER_UPDATE:
                break
            if kind == SERVER_COLOURS:
                _pad, _first, n = struct.unpack(">BHH", self._exact(5))
                self._exact(6 * n)
            elif kind == SERVER_BELL:
                continue
            elif kind == SERVER_CUT_TEXT:
                self._exact(3)
                self._exact(struct.unpack(">I", self._exact(4))[0])
            else:
                raise ConnectionError(f"unknown VNC message {kind}")
        _pad, rects = struct.unpack(">BH", self._exact(3))
        bgrx = bytearray(self.width * self.height * 4)
        for _ in range(rects):
            x, y, w, h, encoding = struct.unpack(">HHHHi", self._exact(12))
            if encoding == ENCODING_DESKTOP_SIZE:
                self.width, self.height = w, h
                bgrx = bytearray(w * h * 4)
                continue
            if encoding != ENCODING_RAW:
                raise ConnectionError(f"VNC encoding {encoding}, not raw")
            data = self._exact(w * h * 4)
            for row in range(h):
                at = ((y + row) * self.width + x) * 4
                if at + w * 4 <= len(bgrx):
                    bgrx[at:at + w * 4] = data[row * w * 4:(row + 1) * w * 4]
        rgb = bytearray(self.width * self.height * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = bgrx[2::4], bgrx[1::4], bgrx[0::4]
        return self.width, self.height, bytes(rgb)
