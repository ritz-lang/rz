#!/usr/bin/env python3
"""Write the rootless runc bundle test_queue_boot.sh runs its rig in.

    queue_bundle.py BUNDLE OVMF_CODE -- COMMAND...

The container gets its own user, network, mount, PID, IPC and UTS
namespaces, is root in them (and so may make a multiqueue tap), and sees
the host's /usr, /etc, /home, /tmp, /var, /opt, /run and /dev bound in,
so QEMU, the OS image and the work directory are where the host has them.
COMMAND runs with OVMF_CODE in its environment.
"""

import json
import os
import subprocess
import sys

BOUND = ["/usr", "/etc", "/home", "/tmp", "/var", "/opt", "/run", "/dev"]
LINKED = ["bin", "sbin", "lib", "lib64"]


def main(argv):
    if len(argv) < 5 or argv[3] != "--":
        print(__doc__, file=sys.stderr)
        return 2
    bundle, ovmf, command = argv[1], argv[2], argv[4:]
    rootfs = os.path.join(bundle, "rootfs")
    os.makedirs(rootfs, exist_ok=True)
    for d in BOUND + ["/proc", "/sys"]:
        os.makedirs(rootfs + d, exist_ok=True)
    for name in LINKED:
        host = "/" + name
        if os.path.islink(host):
            os.symlink(os.readlink(host), os.path.join(rootfs, name))
    subprocess.run(["runc", "spec", "--rootless", "--bundle", bundle], check=True)
    path = os.path.join(bundle, "config.json")
    with open(path) as f:
        spec = json.load(f)
    spec["root"] = {"path": rootfs, "readonly": True}
    proc = spec["process"]
    proc["terminal"] = False
    proc["args"] = command
    proc["cwd"] = os.getcwd()
    proc["env"] = [
        "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "HOME=" + os.environ.get("HOME", "/tmp"),
        "OVMF_CODE=" + ovmf,
    ]
    for key in ("SKIP_BUILD", "COMPILER", "ACCEL", "TMPDIR",
                "RZ_QEMU_LOG", "RZ_QEMU_STEP"):
        if key in os.environ:
            proc["env"].append(f"{key}={os.environ[key]}")
    # Root in the namespaces already holds the capabilities; listing them
    # as ambient only draws a warning from a rootless runc.
    proc.pop("capabilities", None)
    proc["noNewPrivileges"] = False
    spec["mounts"] = [m for m in spec["mounts"] if not m["destination"].startswith("/dev")]
    for d in BOUND:
        spec["mounts"].append({"destination": d, "type": "bind", "source": d, "options": ["rbind", "rw"]})
    linux = spec["linux"]
    linux.pop("maskedPaths", None)
    linux.pop("readonlyPaths", None)
    if not any(ns["type"] == "network" for ns in linux["namespaces"]):
        linux["namespaces"].append({"type": "network"})
    with open(path, "w") as f:
        json.dump(spec, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
