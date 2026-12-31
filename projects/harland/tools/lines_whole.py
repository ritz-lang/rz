#!/usr/bin/env python3
"""Put a serial log's lines back together, in place:

    lines_whole.py LOG

The kernel's log and a service's share COM1, and on a busy host a kernel line
can land in the middle of a service's. This moves it before the line it cut,
so a boot's checks read both whole.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from shell_session import kernel_lines_apart  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: lines_whole.py LOG")
    log = Path(sys.argv[1])
    log.write_bytes(kernel_lines_apart(log.read_bytes()))
