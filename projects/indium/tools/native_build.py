#!/usr/bin/env python3
"""native_build.py - build the rest of Indium on Indium.

The builder image (docs/DISTRIBUTION.md section 5.5) is the base tier, built
on Linux. This job boots it, has the guest's own rz build every other package
of the workspace with /bin/ritz1, /bin/rllvm and /bin/rld, and takes the
programs back to the host as an OS layer the boot tests read (section 5.6):

  native_build.py plan
      what the guest builds, one `rz build` argument list a line
  native_build.py run --storage DISK --volume DIR --bin-dir DIR --boot-tar F
                      --pool F --kernel F --loader-dir DIR --goliath2 BIN
                      [--out DIR] [--fresh] [--timeout SECS] -- QEMU_ARGV...
      boot, build, export. `make native-build` fills in the arguments

A package is built when it has something for Harland, a `[[bin]]` with
`target_os = "harland"` or a `[[lib]]`, that the base tier does not hold. A
package with some base bins builds only its others, by name.

The guest runs one script, /boot/etc/native-build.rzsh in the boot volume's
initramfs: it copies the image's /src/rz to WORK_TREE on the storage pool,
builds each package there and appends each `rz build`'s exit status to
RESULTS. The storage disk is kept between runs, and with it the guest's object
cache, so a later run compiles only what changed; --fresh starts with a blank
one. The programs are read out of the disk's pool with goliath2 after the
guest has powered off.

--out (default out/ritz1/native) gets what tools/build_os.sh writes, the base
programs from --bin-dir and the rest from the guest, with a MANIFEST. Boot it
with `OS_PROFILE=native SKIP_BUILD=1`. It is written only when every package
built and every program of the image is there.

Exit: 0 every package built and the layer is written; 1 a package, the boot
or the export failed, each named; 2 usage; 3 a SETUP ERROR (no KVM: under TCG
the build would take hours).

Standard library only.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import indium_build  # noqa: E402
import root_pool  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
ESP_IMAGE = ROOT / "projects" / "harland" / "inventory" / "esp_image.py"
OS_BUILD = Path(__file__).resolve().parent / "os_build.py"

EXIT_FAIL = 1
EXIT_SETUP = 3

# On the guest. /var is on the storage pool, which outlives the boot.
STATE = "/var/native-build"
WORK_TREE = f"{STATE}/rz"
RESULTS = f"{STATE}/results"
SCRIPT = "/boot/etc/native-build.rzsh"
SHELL = "/bin/rzsh"
# The name of the copy step in RESULTS and on the console.
CHECKOUT = "checkout"

# The storage disk's size when it is made. It is sparse: a full build of the
# tree and its object cache take about 2 GB of it.
STORAGE_SIZE = "20G"
DEFAULT_TIMEOUT = 3600
# goliath2 reads one file a run, most of it opening the pool.
EXPORT_JOBS = 16

BEGIN = re.compile(r"\[native\] begin (\S+)")
END = re.compile(r"\[native\] end (\S+)")
CACHED = re.compile(r"♻ (\d+) of (\d+) module object")
USABLE = re.compile(r"Usable memory: (\d+) MB")
LOW_WATER = re.compile(r"free pages low water (\d+)")
PAGES_PER_MIB = 256
SLOWEST_SHOWN = 5
CRASHES = ("KERNEL PANIC", "!!! EXCEPTION !!!", "[fault]", "[oom]")


class BuildError(Exception):
    """Why there is no layer; one line per problem."""


@dataclass(frozen=True)
class Target:
    """One `rz build` on the guest."""
    package: str                    # its directory, workspace-relative
    bins: tuple[str, ...] = ()      # the [[bin]]s to build; () is all of it

    def argv(self) -> list[str]:
        return [self.package, *(["--bin", ",".join(self.bins)] if self.bins else [])]


def targets(root: Path, plan: indium_build.Plan) -> list[Target]:
    """Every package with something for Harland outside the base tier."""
    base = {u.package for u in plan.units if u.tier == indium_build.BASE_TIER}
    rest: dict[str, list[str]] = {}
    for u in plan.units:
        if u.tier != indium_build.BASE_TIER:
            rest.setdefault(u.package, []).append(u.bin)
    out = []
    for pkg_dir, config in indium_build.workspace_packages(root):
        name = indium_build.package_name(root, pkg_dir)
        where = pkg_dir.relative_to(root).as_posix()
        if name in base:
            if name in rest:
                out.append(Target(where, tuple(rest[name])))
        elif config.get("lib") or any(b.get("target_os") == indium_build.TARGET_OS
                                      for b in config.get("bin", [])):
            out.append(Target(where))
    return out


def guest_script(todo: list[Target]) -> str:
    """The rzsh script the guest runs. rzsh has no loops: it is one block of
    lines per package."""
    def step(name: str, command: str) -> list[str]:
        return [f"echo '[native] begin {name}'", command, "status=$?",
                f'echo "{name} $status" >> {RESULTS}', f'echo "[native] end {name} $status"']

    lines = [f"mkdir -p {STATE}", f"rm -rf {WORK_TREE} {RESULTS}",
             *step(CHECKOUT, f"cp -r /src/rz {WORK_TREE}"), f"cd {WORK_TREE}"]
    for t in todo:
        lines += step(t.package, f"/bin/rz build {' '.join(t.argv())}")
    return "\n".join(lines) + "\n"


def read_results(text: str) -> dict[str, int]:
    """Each step's exit status, from the guest's RESULTS."""
    out = {}
    for line in text.splitlines():
        name, _, status = line.rpartition(" ")
        if name and status.isdigit():
            out[name] = int(status)
    return out


@dataclass
class Console:
    """The guest's serial output as it arrives: the log, and what it says of
    each step."""
    log: object
    began: dict[str, float] = field(default_factory=dict)
    took: dict[str, float] = field(default_factory=dict)
    output: dict[str, list[str]] = field(default_factory=dict)
    crashes: list[str] = field(default_factory=list)
    cached: int = 0
    modules: int = 0
    usable_mib: int = 0
    low_pages: int = 0
    step: str = ""

    def line(self, text: str, at: float) -> str:
        """Take one line; returns what to show of it, "" for nothing."""
        self.log.write(f"{at:9.3f} {text}\n")
        if any(c in text for c in CRASHES):
            self.crashes.append(text)
        if m := BEGIN.search(text):
            self.step = m.group(1)
            self.began[self.step] = at
            return ""
        if m := END.search(text):
            name = m.group(1)
            self.took[name] = at - self.began.get(name, at)
            self.step = ""
            return f"{name}: {self.took[name]:.1f}s"
        if m := CACHED.search(text):
            self.cached += int(m.group(1))
            self.modules += int(m.group(2))
        if m := USABLE.search(text):
            self.usable_mib = int(m.group(1))
        if m := LOW_WATER.search(text):
            self.low_pages = int(m.group(1))
        if self.step:
            self.output.setdefault(self.step, []).append(text)
        return ""

    def peak_mib(self) -> int:
        """The most memory the guest had in use at once, 0 when unknown."""
        if not self.usable_mib or not self.low_pages:
            return 0
        return self.usable_mib - self.low_pages // PAGES_PER_MIB

    def first_error(self, step: str) -> str:
        lines = [l.strip() for l in self.output.get(step, [])]
        return next((l for l in lines if "error:" in l.lower()), lines[-1] if lines else "no output")


def boot_volume(work: Path, args: argparse.Namespace, script: str) -> None:
    """The builder's boot volume at args.volume, its initramfs carrying
    `script` and its command line running it."""
    esp = work / "esp"
    (esp / "EFI" / "BOOT").mkdir(parents=True)
    (esp / "harland").mkdir()
    shutil.copyfile(args.loader_dir / "BOOTX64.EFI", esp / "EFI" / "BOOT" / "BOOTX64.EFI")
    shutil.copyfile(args.kernel, esp / "harland" / "kernel.elf")
    initramfs = esp / "harland" / "initramfs.tar"
    shutil.copyfile(args.boot_tar, initramfs)
    with tarfile.open(initramfs, "a", format=tarfile.USTAR_FORMAT) as tar:
        info = tarfile.TarInfo(f".{SCRIPT}")
        info.size = len(script.encode())
        tar.addfile(info, BytesIO(script.encode()))
    (esp / "harland" / "cmdline").write_text(
        root_pool.cmdline(args.pool, f"-- run={SHELL} {SCRIPT}") + "\n")
    args.volume.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(ESP_IMAGE), "build", f"{args.volume}.img", "--no-readme",
                    "--label", "HARLAND", "--dir", str(esp)], check=True, stdout=subprocess.DEVNULL)
    pool = Path(f"{args.volume}.goliath")
    pool.unlink(missing_ok=True)
    pool.symlink_to(args.pool.resolve())


def boot(argv: list[str], console: Console, timeout: int) -> None:
    """Run the guest to its power-off, its console into `console`."""
    began = time.monotonic()
    qemu = subprocess.Popen([*argv, "-display", "none", "-no-reboot", "-monitor", "none",
                             "-serial", "stdio"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    timed_out = threading.Event()

    def stop() -> None:
        timed_out.set()
        qemu.kill()

    timer = threading.Timer(timeout, stop)
    timer.start()
    try:
        for raw in qemu.stdout:
            shown = console.line(raw.decode(errors="replace").rstrip("\r\n"),
                                 time.monotonic() - began)
            if shown:
                print(f"  {shown}", flush=True)
        rc = qemu.wait()
    finally:
        timer.cancel()
        if qemu.poll() is None:
            qemu.kill()
    if timed_out.is_set():
        raise BuildError(f"the guest did not power off within {timeout}s"
                         + (f", at {console.step}" if console.step else ""))
    if rc != 0:
        raise BuildError(f"QEMU exited {rc}")
    if console.crashes:
        raise BuildError(f"the guest crashed: {console.crashes[0]}")


def pool_read(goliath2: Path, disk: Path, path: str) -> bytes:
    cat = subprocess.run([str(goliath2), "cat", str(disk), path], capture_output=True)
    if cat.returncode != 0:
        raise BuildError(f"{path} is not in the storage pool: "
                         f"{cat.stderr.decode(errors='replace').strip()}")
    return cat.stdout


def pool_files(goliath2: Path, disk: Path) -> set[str]:
    ls = subprocess.run([str(goliath2), "ls", str(disk)], capture_output=True, text=True)
    if ls.returncode != 0:
        raise BuildError(f"the storage pool does not list: {ls.stderr.strip()}")
    return {line.strip() for line in ls.stdout.splitlines()}


def failures(todo: list[Target], results: dict[str, int], console: Console) -> list[str]:
    """A line for every step that did not exit 0, with its first error."""
    out = []
    for name in [CHECKOUT, *(t.package for t in todo)]:
        if name not in results:
            out.append(f"{name}: the guest never finished it")
        elif results[name] != 0:
            out.append(f"{name}: exit {results[name]}: {console.first_error(name)}")
    return out


def guest_program(unit: indium_build.Unit, files: set[str]) -> str | None:
    """Where the guest linked `unit`: a kernel-style bin, which has no
    runtime, gets an `.elf` suffix there and a program none."""
    stem = f"{WORK_TREE}/projects/{unit.package}/build/debug/{unit.bin}"
    return next((p for p in (stem, f"{stem}.elf") if p in files), None)


def export(plan: indium_build.Plan, args: argparse.Namespace, new: Path) -> int:
    """Write the layer to `new`: the base tier from args.bin_dir, every other
    program from the storage pool. Returns how many came from the guest."""
    dirs = {indium_build.BIN_DIR: new / "initramfs", indium_build.TEST_DIR: new / "initramfs-test"}
    for d in dirs.values():
        d.mkdir(parents=True)
    files = pool_files(args.goliath2, args.storage)
    problems: list[str] = []

    def copy(unit: indium_build.Unit) -> None:
        places = [(PurePosixPath(p), dirs[str(PurePosixPath(p).parent)]) for p in unit.paths()]
        if unit.tier == indium_build.BASE_TIER:
            for path, d in places:
                for name in (f"{path.name}.elf", f"{path.name}.elf.manifest.json"):
                    shutil.copy(args.bin_dir / name, d / name)
            return
        found = guest_program(unit, files)
        if found is None:
            problems.append(f"{unit.package} built no {unit.bin}")
            return
        elf = new / f"{unit.path.replace('/', '_')}.guest"
        elf.write_bytes(pool_read(args.goliath2, args.storage, found))
        record = Path(f"{elf}.manifest.json")
        record.write_bytes(pool_read(args.goliath2, args.storage, f"{found}.manifest.json"))
        for path, d in places:
            if not indium_build.stage_one(elf, d / f"{path.name}.elf", indium_build.PIN_COMPILER,
                                          strip=str(path.parent) in indium_build.STRIPPED_DIRS):
                problems.append(f"{unit.package}: {unit.bin} is damaged or not ritz1's")
        elf.unlink()
        record.unlink()

    with ThreadPoolExecutor(EXPORT_JOBS) as pool:
        list(pool.map(copy, plan.units))
    if problems:
        raise BuildError("\n".join(sorted(problems)))
    shutil.copyfile(args.kernel, new / "harland.elf")
    for name in ("BOOTX64.EFI", "HWINV.EFI"):
        shutil.copyfile(args.loader_dir / name, new / name)
    return sum(u.tier != indium_build.BASE_TIER for u in plan.units)


def write_manifest(new: Path, tree: str, compiler: Path) -> None:
    names = sorted(p.relative_to(new).as_posix() for p in new.rglob("*") if p.is_file())
    subprocess.run([sys.executable, str(OS_BUILD), "write", str(new), "--compiler",
                    indium_build.PIN_COMPILER, "--profile", "debug", "--tree", tree,
                    "--compiler-bin", str(compiler.resolve()), *names], check=True, cwd=new,
                   stdout=subprocess.DEVNULL)


def tree_key() -> str:
    return subprocess.run([sys.executable, str(OS_BUILD), "tree", str(ROOT)], check=True,
                          capture_output=True, text=True).stdout.strip()


def summary(todo: list[Target], console: Console, results: dict[str, int]) -> list[str]:
    built = [t.package for t in todo if results.get(t.package) == 0]
    seconds = sum(console.took.get(t.package, 0.0) for t in todo)
    slowest = sorted(todo, key=lambda t: -console.took.get(t.package, 0.0))[:SLOWEST_SHOWN]
    return [
        f"{len(built)} of {len(todo)} packages built on Indium in {seconds:.1f}s "
        f"(checkout {console.took.get(CHECKOUT, 0.0):.1f}s)",
        f"{console.cached} of {console.modules} module objects from the guest's cache; "
        f"peak memory {console.peak_mib()} MiB",
        "slowest: " + ", ".join(f"{t.package} {console.took.get(t.package, 0.0):.1f}s"
                                for t in slowest),
    ]


def run(args: argparse.Namespace) -> None:
    plan = indium_build.make_plan(ROOT)
    todo = targets(ROOT, plan)
    tree = tree_key()
    if args.fresh:
        args.storage.unlink(missing_ok=True)
    if not args.storage.exists():
        args.storage.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["qemu-img", "create", "-q", "-f", "raw", str(args.storage), STORAGE_SIZE],
                       check=True)
    # A layer an earlier run left is not this one's result.
    shutil.rmtree(args.out, ignore_errors=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="native-build-") as tmp:
        work = Path(tmp)
        boot_volume(work, args, guest_script(todo))
        log_path = Path(f"{args.volume}.log")
        print(f"building {len(todo)} packages on the guest; console: {log_path}", flush=True)
        with open(log_path, "w") as log:
            console = Console(log)
            boot(args.qemu, console, args.timeout)
        results = read_results(pool_read(args.goliath2, args.storage, RESULTS).decode())
        for line in summary(todo, console, results):
            print(line)
        failed = failures(todo, results, console)
        if failed:
            raise BuildError("\n".join(failed))
        if tree_key() != tree:
            raise BuildError("the source tree changed during the build: the layer has no key")
        new = Path(tempfile.mkdtemp(prefix=".native-", dir=args.out.parent))
        try:
            taken = export(plan, args, new)
            write_manifest(new, tree, args.bin_dir / "ritz1.elf")
            new.chmod(0o755)
            new.rename(args.out)
        finally:
            shutil.rmtree(new, ignore_errors=True)
    print(f"layer {args.out}: {taken} programs built on Indium, "
          f"{len(plan.units) - taken} of the base tier")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    p = sub.add_parser("run")
    for name in ("storage", "volume", "bin-dir", "boot-tar", "pool", "kernel", "loader-dir",
                 "goliath2"):
        p.add_argument(f"--{name}", type=Path, required=True)
    p.add_argument("--out", type=Path, default=ROOT / "out" / indium_build.PIN_COMPILER / "native")
    p.add_argument("--fresh", action="store_true")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    split = argv.index("--") if "--" in argv else len(argv)
    args = ap.parse_args(argv[:split])
    if args.cmd == "plan":
        for t in targets(ROOT, indium_build.make_plan(ROOT)):
            print(" ".join(t.argv()))
        return 0
    args.qemu = argv[split + 1:]
    if not args.qemu:
        ap.error("run takes `-- QEMU_ARGV...`")
    if "kvm" not in args.qemu:
        print("SETUP ERROR: no KVM: the guest would build under TCG for hours", file=sys.stderr)
        return EXIT_SETUP
    try:
        run(args)
    except (BuildError, indium_build.PlanError, root_pool.RootPoolError, OSError,
            subprocess.CalledProcessError) as e:
        for line in str(e).splitlines():
            print(f"FAIL: {line}")
        return EXIT_FAIL
    print("PASS: the rest of Indium builds on Indium")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
