#!/usr/bin/env python3
"""Refresh the vendored CA bundle at projects/cryptosec/certs/.

AGAST #6082: the Indium image ships a CA bundle vendored in the repo, not
whatever happens to be at the build host's /etc/ssl, so a guest boots with a
reproducible, pinned set of trust roots. This script is how that pin moves:
it downloads curl's current redistribution of the Mozilla CA list and its
published sha256, refuses to write anything if they disagree, and then
updates `ca-certificates.crt` and `ca-certificates.crt.sha256` together.

Run with:
    python3 projects/cryptosec/tools/update_ca_bundle.py

After it exits 0, update the table in certs/README.md from the bundle's own
header line (`## Certificate data from Mozilla as of: ...`) and
`grep -c '-----BEGIN CERTIFICATE-----' ca-certificates.crt`.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

BUNDLE_URL = "https://curl.se/ca/cacert.pem"
HASH_URL = "https://curl.se/ca/cacert.pem.sha256"

CERTS_DIR = Path(__file__).resolve().parent.parent / "certs"
BUNDLE_PATH = CERTS_DIR / "ca-certificates.crt"
HASH_PATH = CERTS_DIR / "ca-certificates.crt.sha256"


def _fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as resp:
        return resp.read()


def main() -> int:
    bundle = _fetch(BUNDLE_URL)
    published = _fetch(HASH_URL).decode("ascii").split()[0].strip()
    computed = hashlib.sha256(bundle).hexdigest()
    if computed != published:
        print(
            f"update_ca_bundle: {BUNDLE_URL} does not match its own "
            f"published hash: got {computed}, curl.se says {published}. "
            "Refusing to write a bundle that may have been tampered with "
            "in transit.",
            file=sys.stderr,
        )
        return 1

    count = bundle.count(b"-----BEGIN CERTIFICATE-----")
    if count < 1:
        print("update_ca_bundle: the downloaded bundle holds no certificate",
              file=sys.stderr)
        return 1

    BUNDLE_PATH.write_bytes(bundle)
    BUNDLE_PATH.chmod(0o644)
    HASH_PATH.write_text(f"{computed}  ca-certificates.crt\n")
    print(f"wrote {BUNDLE_PATH} ({count} certificates, sha256 {computed})")
    print("update certs/README.md's table by hand from the bundle's header "
          "and the count above.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
