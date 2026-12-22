#!/usr/bin/env python3
"""venus_gaps.py: the Venus device against DXVK and VKD3D-Proton.

Reads, per host driver, two `vulkaninfo --json` profiles: venus-<host>.json
(the Venus device, seen by Mesa's Venus ICD in a Linux guest) and
host-<host>.json (the host driver behind it). `MODE=features
tools/venus_linux_smoke.sh DIR` writes both. It also reads the extension table
of the Venus renderer (virglrenderer) from the host's library, and the
requirement lists in venus/d3d_requirements.toml.

A requirement the Venus device lacks is blamed on the first layer that drops
it:

  host   the host driver does not expose it
  venus  the host has it; the Venus renderer and protocol do not forward it
  guest  the renderer forwards it; Mesa's guest driver does not expose it.
         Harland's own Venus driver talks to the renderer, so it can

It then sorts the Vulkan functions each layer loads (venus/*_functions.txt)
by what a Ritz driver owes them: WSI over Prism, encoded by venus_cs today
(gen_venus.py's COMMANDS), still to encode, or optional.

The result is the generated section of harland/docs/VENUS_FEATURES.md.

Usage: venus_gaps.py [DIR] [--renderer LIB] [--requirements TOML]
                     [--registry VK_XML] [--write DOC]
       DIR          the profiles (default: out/venus-features)
       --write DOC  replace the generated section of DOC (between the
                    venus-gaps markers) instead of printing it
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ENCODER_TOOLS = ROOT / "projects" / "venus" / "tools"
DEFAULT_DIR = ROOT / "out" / "venus-features"
DEFAULT_RENDERER = Path("/usr/lib/x86_64-linux-gnu/libvirglrenderer.so.1")
DEFAULT_REQUIREMENTS = HERE / "venus" / "d3d_requirements.toml"
# The newest registry on the host names the commands of the newest
# extensions; the protocol's pinned copy is the fallback.
SYSTEM_REGISTRY = Path("/usr/share/vulkan/registry/vk.xml")
PINNED_REGISTRY = ENCODER_TOOLS / "registry" / "vk.xml"
GENERATOR = ENCODER_TOOLS / "gen_venus.py"

# Commands the guest driver answers itself: it unpacks a descriptor update
# template into vkUpdateDescriptorSets, so none reaches the host.
_GUEST_ONLY = re.compile(r"DescriptorUpdateTemplate$|WithTemplate")

BEGIN = "<!-- venus-gaps:begin (tools/venus_gaps.py writes this section) -->"
END = "<!-- venus-gaps:end -->"

OK = "ok"
HOST = "host"
VENUS = "venus"
GUEST = "guest"

_VENDORS = (
    "KHR|EXT|AMD|AMDX|NV|NVX|ARM|MESA|VALVE|GOOGLE|INTEL|IMG|QCOM|HUAWEI|SEC|MVK|"
    "ANDROID|FUCHSIA|QNX|LUNARG|GGP|MSFT|NN|OHOS"
)
_SUFFIX = re.compile(rf"({_VENDORS})$")
# An extension name the way a binary's string table holds it: NUL on each side.
_EXT_STRING = re.compile(
    rb"(?<=\x00)VK_(?:" + _VENDORS.encode() + rb")_[A-Za-z0-9_]+(?=\x00)"
)
_CORE_FEATURES = re.compile(r"^Vulkan1\d$")
# Window-system commands: Venus does not carry them; the guest driver
# implements them over its own display (Prism for wx).
# A core version: VK_VERSION_1_3, or the newer registry's split
# VK_BASE_VERSION_1_0 / VK_COMPUTE_VERSION_1_0 / VK_GRAPHICS_VERSION_1_0.
_CORE = re.compile(r"^VK_(?:[A-Z]+_)?VERSION_\d")
_WSI = re.compile(
    r"Surface|Swapchain|Present|AcquireNextImage|FullScreen|HdrMetadata|Latency|OutOfBand"
)


def _struct_key(name: str) -> str:
    """VkPhysicalDeviceRobustness2FeaturesEXT -> Robustness2; the core
    VkPhysicalDeviceFeatures -> Core."""
    key = _SUFFIX.sub("", name.removeprefix("VkPhysicalDevice"))
    key = key.removesuffix("Features").removesuffix("Properties")
    return key or "Core"


def _version(api: int) -> tuple[int, int, int]:
    return (api >> 22) & 0x7F, (api >> 12) & 0x3FF, api & 0xFFF


@dataclass
class Profile:
    """One device's `vulkaninfo --json` capabilities."""

    name: str
    api: tuple[int, int, int]
    extensions: set[str]
    features: dict[str, list[dict]]
    properties: dict[str, object] = field(default_factory=dict)
    driver: str = "?"

    def has_extension(self, ext: str) -> bool:
        return ext in self.extensions

    def has_any(self, alternatives: str) -> bool:
        return any(self.has_extension(e) for e in alternatives.split("|"))

    def feature(self, ref: str) -> bool:
        """`<Struct>.<member>` is on. A promoted struct's members also count
        when only the VulkanNN struct carries them."""
        key, member = ref.split(".", 1)
        for struct in self.features.get(key, []):
            if struct.get(member) is True:
                return True
        if key == "Core":
            return False
        for k, structs in self.features.items():
            if _CORE_FEATURES.match(k) and any(s.get(member) is True for s in structs):
                return True
        return False

    def limit(self, name: str) -> int | None:
        """A limit or property, wherever the profile reports it; a boolean
        is 0 or 1. None when the profile does not report it."""
        value = self.properties.get(name)
        if value is None:
            return None
        if isinstance(value, bool):
            return int(value)
        return value if isinstance(value, int) else None


def load_profile(path: Path) -> Profile:
    doc = json.loads(Path(path).read_text())
    caps = next(iter(doc["capabilities"].values()))
    core = caps["properties"]["VkPhysicalDeviceProperties"]
    features: dict[str, list[dict]] = {}
    for name, members in caps.get("features", {}).items():
        features.setdefault(_struct_key(name), []).append(members)
    properties: dict[str, object] = {}
    for name, members in caps.get("properties", {}).items():
        if not isinstance(members, dict):
            continue
        for member, value in members.items():
            if isinstance(value, (bool, int)):
                properties.setdefault(member, value)
    driver = "?"
    for struct in (
        "VkPhysicalDeviceDriverProperties",
        "VkPhysicalDeviceVulkan12Properties",
    ):
        driver_id = caps.get("properties", {}).get(struct, {}).get("driverID")
        if isinstance(driver_id, str):
            driver = driver_id.removeprefix("VK_DRIVER_ID_")
            break
    for nested in ("limits", "sparseProperties"):
        for member, value in core.get(nested, {}).items():
            if isinstance(value, (bool, int)):
                properties.setdefault(member, value)
    return Profile(
        name=core["deviceName"],
        api=_version(core["apiVersion"]),
        extensions=set(caps.get("extensions", {})),
        features=features,
        properties=properties,
        driver=driver,
    )


@dataclass
class Requirements:
    """What one translation layer needs, from d3d_requirements.toml."""

    key: str
    title: str
    source: str
    api: tuple[int, ...]
    extensions: list[str]
    features: list[str]
    limits: dict[str, int]
    optional: dict[str, str]
    functions: str = ""


def parse_requirements(text: str) -> list[Requirements]:
    doc = tomllib.loads(text)
    out = []
    for key, table in doc.items():
        out.append(
            Requirements(
                key=key,
                title=table["title"],
                source=table["source"],
                api=tuple(int(x) for x in table["api"].split(".")),
                extensions=list(table["extensions"]),
                features=list(table["features"]),
                limits=dict(table.get("limits", {})),
                optional=dict(table.get("optional", {})),
                functions=table.get("functions", ""),
            )
        )
    return out


def renderer_extensions(lib: Path) -> set[str]:
    """The extension names in the Venus renderer's string table: the ones
    the renderer can forward."""
    return {m.decode() for m in _EXT_STRING.findall(Path(lib).read_bytes())}


def blame_extension(ext: str, venus: Profile, host: Profile, renderer: set[str]) -> str:
    """`ext` may be "A|B": the first layer that drops every alternative."""
    if venus.has_any(ext):
        return OK
    if not host.has_any(ext):
        return HOST
    if not any(e in renderer for e in ext.split("|")):
        return VENUS
    return GUEST


def blame_feature(ref: str, venus: Profile, host: Profile) -> str:
    if venus.feature(ref):
        return OK
    return VENUS if host.feature(ref) else HOST


def blame_api(need: tuple[int, ...], venus: Profile, host: Profile) -> str:
    if venus.api[: len(need)] >= need:
        return OK
    return VENUS if host.api[: len(need)] >= need else HOST


def blame_limit(name: str, least: int, venus: Profile, host: Profile) -> str:
    if (venus.limit(name) or 0) >= least:
        return OK
    return VENUS if (host.limit(name) or 0) >= least else HOST


def _ver(v: tuple[int, ...]) -> str:
    return ".".join(str(x) for x in v)


def _table(
    rows: list[tuple[str, list[str], str | None]], hosts: list[str], extra: str | None
) -> list[str]:
    head = ["Requirement", *hosts] + ([extra] if extra else [])
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for name, blames, note in rows:
        cells = [f"`{name}`", *blames] + ([note or ""] if extra else [])
        out.append("| " + " | ".join(cells) + " |")
    return out


def report(
    reqs: list[Requirements],
    devices: dict[str, tuple[Profile, Profile]],
    renderer: set[str],
) -> str:
    """The generated section: the measured devices, then per layer its
    counts, the required items Venus lacks and the optional ones it lacks."""
    hosts = sorted(devices)
    lines = [
        "| Host | Venus device | Venus API | Host API | Driver ID (Venus / host) | Extensions (Venus / host) |",
        "|---|---|---|---|---|---|",
    ]
    for h in hosts:
        venus, host = devices[h]
        lines.append(
            f"| {h} | {venus.name} | {_ver(venus.api)} | {_ver(host.api)} | {venus.driver} / {host.driver} | "
            f"{len(venus.extensions)} / {len(host.extensions)} |"
        )
    for r in reqs:
        lines += ["", f"### {r.title}", "", f"Source: {r.source}.", ""]
        required: list[tuple[str, list[str], str | None]] = []
        for h in hosts:
            venus, host = devices[h]
            ext_ok = sum(venus.has_any(e) for e in r.extensions)
            feat_ok = sum(venus.feature(f) for f in r.features)
            lim_ok = sum((venus.limit(n) or 0) >= v for n, v in r.limits.items())
            api = "meets" if blame_api(r.api, venus, host) == OK else "is below"
            lines.append(
                f"- {h}: Vulkan {_ver(venus.api)} {api} {_ver(r.api)}; "
                f"{ext_ok}/{len(r.extensions)} extensions, {feat_ok}/{len(r.features)} features, "
                f"{lim_ok}/{len(r.limits)} limits"
            )
        api_blames = [blame_api(r.api, *devices[h]) for h in hosts]
        if any(b != OK for b in api_blames):
            required.append((f"Vulkan {_ver(r.api)}", api_blames, None))
        for e in r.extensions:
            blames = [blame_extension(e, *devices[h], renderer) for h in hosts]
            if any(b != OK for b in blames):
                required.append((e, blames, None))
        for f in r.features:
            blames = [blame_feature(f, *devices[h]) for h in hosts]
            if any(b != OK for b in blames):
                required.append((f, blames, None))
        for n, least in r.limits.items():
            blames = [blame_limit(n, least, *devices[h]) for h in hosts]
            if any(b != OK for b in blames):
                values = ", ".join(f"{h} {devices[h][0].limit(n)}" for h in hosts)
                required.append((f"{n} >= {least}", blames, values))
        lines.append("")
        if required:
            lines.append("Required, missing through Venus:")
            lines.append("")
            lines += _table(
                required,
                hosts,
                "Venus value" if any(n for _, _, n in required) else None,
            )
        else:
            lines.append("Required: every required extension and feature is exposed.")
        optional = []
        present = 0
        for e, gates in r.optional.items():
            blames = [blame_extension(e, *devices[h], renderer) for h in hosts]
            if all(b == OK for b in blames):
                present += 1
            else:
                optional.append((e, blames, gates))
        lines += ["", f"Optional: {present}/{len(r.optional)} exposed on every host."]
        if optional:
            lines += ["", *_table(optional, hosts, "Gates")]
    return "\n".join(lines) + "\n"


def load_functions(path: Path) -> list[str]:
    """A pinned function list: one name a line, `#` comments."""
    lines = (ln.split("#", 1)[0].strip() for ln in Path(path).read_text().splitlines())
    return [ln for ln in lines if ln]


def command_owners(registry: Path) -> dict[str, set[str]]:
    """Each command, and the core versions and extensions that define it."""
    root = ET.parse(registry).getroot()
    owners: dict[str, set[str]] = {}
    for owner in [*root.iter("feature"), *root.iter("extension")]:
        for cmd in owner.iterfind("require/command"):
            owners.setdefault(cmd.get("name"), set()).add(owner.get("name"))
    return owners


def encoded_commands(generator: Path) -> set[str]:
    """The commands gen_venus.py writes encoders for: its COMMANDS literal,
    read without running the generator."""
    for node in ast.parse(Path(generator).read_text()).body:
        if isinstance(node, ast.Assign) and any(
            getattr(t, "id", None) == "COMMANDS" for t in node.targets
        ):
            return set(ast.literal_eval(node.value))
    raise ValueError(f"{generator}: no COMMANDS list")


@dataclass
class Functions:
    """A layer's Vulkan functions, sorted by what a Ritz driver owes them."""

    wsi: list[str]  # the driver's own, over Prism (G2c)
    guest: list[str]  # the driver's own: they never reach the host
    encoded: list[str]  # venus_cs encodes them today
    to_encode: list[str]  # core or a required extension: the first frame needs them
    optional: list[str]  # an optional extension Venus forwards
    unforwardable: list[str]  # an extension the Venus renderer cannot forward
    unknown: list[str]  # newer than the registry

    @property
    def total(self) -> int:
        return sum(
            len(x)
            for x in (
                self.wsi,
                self.guest,
                self.encoded,
                self.to_encode,
                self.optional,
                self.unforwardable,
                self.unknown,
            )
        )


def sort_functions(
    fns: list[str],
    req: Requirements,
    owners: dict[str, set[str]],
    encoded: set[str],
    renderer: set[str],
) -> Functions:
    required = {alt for e in req.extensions for alt in e.split("|")}
    out = Functions([], [], [], [], [], [], [])
    for f in sorted(set(fns)):
        own = owners.get(f, set())
        if _WSI.search(f):
            out.wsi.append(f)
        elif _GUEST_ONLY.search(f):
            out.guest.append(f)
        elif f in encoded:
            out.encoded.append(f)
        elif not own:
            out.unknown.append(f)
        elif any(_CORE.match(o) or o in required for o in own):
            out.to_encode.append(f)
        elif any(o in renderer for o in own):
            out.optional.append(f)
        else:
            out.unforwardable.append(f)
    return out


def encoder_report(layers: list[tuple[Requirements, Functions]]) -> str:
    """How far venus_cs is from each layer's function list, and what the
    first frame still needs encoded."""
    lines = [
        "| Layer | Loaded | WSI (ours, over Prism) | Guest-only | Encoded today | To encode | Optional | Not forwardable "
        "| Newer than the registry |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r, s in layers:
        lines.append(
            f"| {r.title} | {s.total} | {len(s.wsi)} | {len(s.guest)} | {len(s.encoded)} | {len(s.to_encode)} | "
            f"{len(s.optional)} | {len(s.unforwardable)} | {len(s.unknown)} |"
        )
    for r, s in layers:
        for label, names in (
            ("to encode", s.to_encode),
            ("newer than the registry", s.unknown),
        ):
            if names:
                lines += [
                    "",
                    f"<details><summary>{r.title}: {len(names)} functions {label}</summary>",
                    "",
                    ", ".join(f"`{f}`" for f in names),
                    "",
                    "</details>",
                ]
    return "\n".join(lines) + "\n"


def write_section(doc: Path, body: str) -> None:
    """Replace the text between BEGIN and END in `doc` with `body`."""
    text = Path(doc).read_text()
    start = text.find(BEGIN)
    stop = text.find(END)
    if start < 0 or stop < start:
        raise ValueError(f"{doc}: no {BEGIN!r} ... {END!r} section")
    head = text[: start + len(BEGIN)]
    Path(doc).write_text(f"{head}\n{body}{text[stop:]}")


def _devices(directory: Path) -> dict[str, tuple[Profile, Profile]]:
    devices = {}
    for venus in sorted(directory.glob("venus-*.json")):
        tag = venus.stem.removeprefix("venus-")
        host = directory / f"host-{tag}.json"
        if not host.exists():
            raise SystemExit(
                f"{host} missing: MODE=features tools/venus_linux_smoke.sh writes both"
            )
        devices[tag] = (load_profile(venus), load_profile(host))
    if not devices:
        raise SystemExit(
            f"no venus-*.json in {directory}: run MODE=features tools/venus_linux_smoke.sh {directory}"
        )
    return devices


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dir", nargs="?", type=Path, default=DEFAULT_DIR)
    ap.add_argument("--renderer", type=Path, default=DEFAULT_RENDERER)
    ap.add_argument("--requirements", type=Path, default=DEFAULT_REQUIREMENTS)
    ap.add_argument(
        "--registry",
        type=Path,
        default=SYSTEM_REGISTRY if SYSTEM_REGISTRY.exists() else PINNED_REGISTRY,
    )
    ap.add_argument("--write", type=Path)
    args = ap.parse_args(argv)
    reqs = parse_requirements(args.requirements.read_text())
    renderer = renderer_extensions(args.renderer)
    body = report(reqs, _devices(args.dir), renderer)
    owners = command_owners(args.registry)
    encoded = encoded_commands(GENERATOR)
    layers = [
        (
            r,
            sort_functions(
                load_functions(args.requirements.parent / r.functions),
                r,
                owners,
                encoded,
                renderer,
            ),
        )
        for r in reqs
        if r.functions
    ]
    body += "\n### Encoders\n\n" + encoder_report(layers)
    if args.write:
        write_section(args.write, body)
    else:
        sys.stdout.write(body)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
