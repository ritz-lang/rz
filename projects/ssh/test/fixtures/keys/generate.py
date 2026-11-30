#!/usr/bin/env python3
"""Regenerate the openssh-key-v1 test fixtures.

For each key it runs ssh-keygen, decodes the armor into `.bin` (the binary
container the Ritz module takes) and, with an independent decryptor, writes
`.inner` (the private-key section the module must return).

The decryptor uses libbcrypt for bcrypt_pbkdf and `cryptography` for
AES-256-CTR, so it does not share any code with the Ritz implementation it
checks. Requires:

    python3 -m pip install bcrypt cryptography

Run from anywhere: python3 generate.py
"""
import base64
import os
import subprocess
import sys

import bcrypt
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MAGIC = b"openssh-key-v1\0"
HERE = os.path.dirname(os.path.abspath(__file__))

# name -> (passphrase, comment)
KEYS = {
    "ed25519_none": ("", "ritz encryption test none"),
    "ed25519_pass_a": ("ritz-test-pass-a", "ritz encryption test a"),
    "ed25519_pass_b": ("ritz-test-pass-b", "ritz encryption test b"),
}


def read_string(buf, at):
    n = int.from_bytes(buf[at:at + 4], "big")
    start = at + 4
    end = start + n
    if end > len(buf):
        raise ValueError("truncated string")
    return buf[start:end], end


def payload(path):
    text = open(path, "rb").read()
    body = b"".join(l for l in text.splitlines() if not l.startswith(b"-----"))
    return base64.b64decode(body)


def decrypt(container, password):
    if not container.startswith(MAGIC):
        raise ValueError("bad magic")
    at = len(MAGIC)
    cipher, at = read_string(container, at)
    kdf, at = read_string(container, at)
    kdfopts, at = read_string(container, at)
    nkeys = int.from_bytes(container[at:at + 4], "big")
    at += 4
    public, at = read_string(container, at)
    encrypted, at = read_string(container, at)
    if at != len(container):
        raise ValueError("trailing bytes")
    if nkeys != 1:
        raise ValueError("nkeys != 1")
    if cipher == b"none":
        return encrypted
    if cipher != b"aes256-ctr" or kdf != b"bcrypt":
        raise ValueError("unexpected cipher/kdf")
    salt, sat = read_string(kdfopts, 0)
    rounds = int.from_bytes(kdfopts[sat:sat + 4], "big")
    derived = bcrypt.kdf(password=password.encode(), salt=salt,
                         desired_key_bytes=48, rounds=rounds)
    decryptor = Cipher(algorithms.AES(derived[:32]), modes.CTR(derived[32:])).decryptor()
    return decryptor.update(encrypted) + decryptor.finalize()


def main():
    for name, (password, comment) in KEYS.items():
        path = os.path.join(HERE, name)
        for old in (path, path + ".pub", path + ".bin", path + ".inner"):
            if os.path.exists(old):
                os.remove(old)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", password,
                        "-C", comment, "-f", path], check=True)
        os.remove(path + ".pub")
        container = payload(path)
        inner = decrypt(container, password)
        open(path + ".bin", "wb").write(container)
        open(path + ".inner", "wb").write(inner)
        print(f"{name}: container {len(container)} bytes, inner {len(inner)} bytes")


if __name__ == "__main__":
    sys.exit(main())
