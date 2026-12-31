#!/usr/bin/env python3
"""The files of /etc an installed Prism app's package leaves: its registry
lines and the installed record (projects/indium/docs/PACKAGES.md section 2.4).

    installed_app.py RITZ_TOML OUT_ETC
"""
import sys
import tomllib
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    config = tomllib.loads(Path(argv[0]).read_text())
    name = config["package"]["name"]
    etc = Path(argv[1])
    apps = etc / "prism/apps" / f"{name}.conf"
    record = etc / "packages/installed.toml"
    for made in (apps, record):
        made.parent.mkdir(parents=True, exist_ok=True)
    apps.write_text("".join(f"{line}\n" for line in config["indium"]["apps"]))
    record.write_text(
        f'[[package]]\nname = "{name}"\nversion = "{config["package"]["version"]}"\nsequence = 1\n'
        f'files = ["/bin/{name}", "/etc/prism/apps/{name}.conf"]\n')
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
