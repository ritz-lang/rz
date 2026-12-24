"""Harland's pre-init network self-tests are a boot option (AGAST #4335).

Before: `postinit_diagnostics` ran `network_dhcp_ping` (DHCP, a gateway ping
and a 300-frame TX burst) before `/bin/init` was loaded. Under QEMU's
virtio-net that finishes in seconds; on EC2 Nitro the ENA path panicked the
kernel there, so `/bin/init` and `rzsh` never started and the serial
console filled its latest-64-KiB window with ICMP replies.

After: the UEFI loader turns the tests on only when the boot volume holds the
zero-byte marker `\\harland\\net-selftest`, and BootInfo version 3 carries the
flag. Without it the kernel leaves the NIC alone until init is up, so a
misbehaving driver cannot keep the shell from starting. QEMU's NIC gate
(`tools/test_msix_boot.sh`) writes the marker, so the NIC coverage stays
where it lives; every other boot script does not, and `test_nvme_boot.sh`
asserts the runtime skip line.

These are source-level contract checks: the runtime proof is the QEMU boots
in the gate. The loader and kernel share one HarlandBootInfo declaration,
harland/boot_abi/src/handoff.ritz (AGAST #4578); boot_abi's own
test/test_layout.ritz pins its offsets, and here both sides are held to
importing it rather than declaring a copy.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ0_DIR = Path(__file__).resolve().parents[1]
HARLAND = RITZ0_DIR.parents[1] / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
PMM = KERNEL_SRC / "mm" / "pmm.ritz"
MAIN = KERNEL_SRC / "main.ritz"
BOOT_LINE = KERNEL_SRC / "boot_line.ritz"
BOOT_MAIN = HARLAND / "boot" / "src" / "main.ritz"
HANDOFF = HARLAND / "boot_abi" / "src" / "handoff.ritz"
TOOLS = HARLAND / "tools"

# Boot scripts that boot the kernel. Only the NIC gates ask for the network
# self-tests; the rest must boot with the NIC untouched. The crash-export gate
# is the second: it raises its panic once the self-test has the stack up, and
# the export it receives is the proof the NIC ran.
BOOT_SCRIPTS = [
    "test_tier1_boot.sh",
    "test_nvme_boot.sh",
    "test_nvme_ap_boot.sh",
    "test_esp_initramfs_boot.sh",
    "test_shell_boot.sh",
    "test_irq_dest_boot.sh",
    "test_msix_boot.sh",
    "test_crash_export_boot.sh",
]
NIC_GATE_SCRIPTS = {"test_msix_boot.sh", "test_crash_export_boot.sh"}


def _code(path):
    """Source with `#` comments stripped (no `#` occurs inside a string here)."""
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


def _const(code, name):
    m = re.search(rf"^(?:pub\s+)?const {re.escape(name)}: u32 = (\w+)$", code, re.M)
    assert m, f"no const {name}"
    return int(m.group(1), 0)


def _fn_body(code, fn):
    m = re.search(rf"^(?:pub\s+)?fn {fn}\(.*?(?=^\S)", code + "\nEND", re.M | re.S)
    assert m, f"no fn {fn}"
    return m.group(0)


def _struct_fields(code, header):
    """The field names of a packed struct, in order (comment lines inside it
    were stripped to blanks by _code, so scan to the next top-level line)."""
    m = re.search(rf"^{re.escape(header)}\n(.*?)(?=^\S)", code + "\nEND", re.M | re.S)
    assert m, f"no struct {header}"
    return [re.match(r"    (\w+)\s*:", line).group(1)
            for line in m.group(1).splitlines() if re.match(r"    (\w+)\s*:", line)]


def _imports_from(code, module):
    m = re.search(rf"^import {re.escape(module)}\s*\{{([^}}]*)\}}", code, re.M)
    return set(re.findall(r"\w+", m.group(1))) if m else None


def test_boot_info_v3_appends_the_network_self_test_flag():
    code = _code(HANDOFF)
    assert _const(code, "HARLAND_BOOT_VERSION_FLAGS") == 3
    assert _const(code, "HARLAND_BOOT_FLAG_NET_SELFTEST") == 1
    # A second boot option, so the EC2 acceptance image can ask
    # the kernel to keep polling until a peer instance's ping is answered
    # without making every other net-selftest boot wait for a peer.
    assert _const(code, "HARLAND_BOOT_FLAG_NET_RESPONDER") == 2
    fields = _struct_fields(code, "pub struct HarlandBootInfo")
    # Appended after version 2's initramfs fields: an older loader's offset
    # for every field it knows must not move.
    at = fields.index("flags")
    assert fields[at:at + 2] == ["flags", "_pad3"]
    assert fields.index("initramfs_size") < at


def test_boot_info_v4_appends_the_command_line():
    """Version 4 carries \\harland\\cmdline, the boot command line
    (projects/indium/docs/DISTRIBUTION.md section 7.3), after version 3's
    flags, at most one page."""
    code = _code(HANDOFF)
    assert _const(code, "HARLAND_BOOT_VERSION_CMDLINE") == 4
    fields = _struct_fields(code, "pub struct HarlandBootInfo")
    at = fields.index("_pad3") + 1
    assert fields[at:at + 2] == ["cmdline_phys", "cmdline_size"]


def test_boot_info_v6_appends_the_boot_stack():
    """Version 6 reports the stack the loader gave kernel_main, after version
    4's command line, for the kernel's boot-stack self-test."""
    code = _code(HANDOFF)
    assert _const(code, "HARLAND_BOOT_VERSION_STACK") == 6
    fields = _struct_fields(code, "pub struct HarlandBootInfo")
    at = fields.index("cmdline_size") + 1
    assert fields[at:at + 2] == ["stack_phys", "stack_size"]


def test_boot_info_v7_appends_the_setup_answers():
    """Version 7 carries \\harland\\setup, first-boot setup's answer file,
    and whether the loader erased it (projects/indium/docs/FIRST_BOOT.md)."""
    code = _code(HANDOFF)
    assert _const(code, "HARLAND_BOOT_VERSION_SETUP") == 7
    fields = _struct_fields(code, "pub struct HarlandBootInfo")
    assert fields[-3:] == ["setup_phys", "setup_size", "setup_erased"]
    assert fields.index("stack_size") + 1 == fields.index("setup_phys")


def test_loader_hands_over_the_stack_it_allocated():
    build = _fn_body(_code(BOOT_MAIN), "build_boot_info")
    assert "boot_info.stack_phys = kernel_stack_base" in build
    assert "boot_info.stack_size = HARLAND_BOOT_STACK_BYTES" in build


def test_loader_reads_the_command_line_and_hands_it_over():
    code = _code(BOOT_MAIN)
    load = _fn_body(code, "load_cmdline_from_fs")
    assert 'read_volume_file(root_file, "\\\\harland\\\\cmdline", HARLAND_CMDLINE_MAX)' in load
    assert "load_cmdline_from_fs(root_file)" in _fn_body(code, "load_kernel_from_volume")
    build = _fn_body(code, "build_boot_info")
    assert "boot_info.cmdline_phys = cmdline_addr" in build
    assert "boot_info.cmdline_size = cmdline_size" in build


def test_loader_and_kernel_share_one_boot_info_declaration():
    """AGAST #4578: one HarlandBootInfo, in boot_abi; neither side keeps a
    copy that could drift from the other."""
    # Mb2BootInfo is multiboot2's, a different ABI.
    struct = re.compile(r"^(?:pub\s+)?struct (?:Harland)?BootInfo$", re.M)
    for path in (BOOT_MAIN, PMM):
        assert not struct.search(_code(path)), f"{path.name} declares its own BootInfo"
    assert struct.findall(_code(HANDOFF)) == ["pub struct HarlandBootInfo"]
    loader = _imports_from(_code(BOOT_MAIN), "boot_abi.handoff")
    assert loader and {"HarlandBootInfo", "HarlandMemEntry"} <= loader
    assert {"HarlandBootInfo", "HarlandMemEntry"} <= _imports_from(_code(PMM), "boot_abi.handoff")


def test_loader_writes_the_flags_version_and_both_options():
    loader = _imports_from(_code(BOOT_MAIN), "boot_abi.handoff")
    assert {"HARLAND_BOOT_VERSION", "HARLAND_BOOT_FLAG_NET_SELFTEST",
            "HARLAND_BOOT_FLAG_NET_RESPONDER"} <= loader
    assert _const(_code(HANDOFF), "HARLAND_BOOT_VERSION") == 7
    assert "boot_info.version = HARLAND_BOOT_VERSION" in _fn_body(_code(BOOT_MAIN), "build_boot_info")


def test_loader_reads_the_marker_from_the_boot_volume():
    code = _code(BOOT_MAIN)
    probe = _fn_body(code, "load_boot_options_from_fs")
    assert 'ascii_to_ucs2("\\\\harland\\\\net-selftest"' in probe
    assert "boot_flags = boot_flags | HARLAND_BOOT_FLAG_NET_SELFTEST" in probe


def test_loader_reads_the_net_responder_marker():
    """AGAST #1851: the EC2 acceptance image adds \\harland\\net-responder;
    the kernel then waits a bounded window for an inbound ICMP echo request."""
    code = _code(BOOT_MAIN)
    probe = _fn_body(code, "load_boot_options_from_fs")
    assert 'ascii_to_ucs2("\\\\harland\\\\net-responder"' in probe
    assert "boot_flags = boot_flags | HARLAND_BOOT_FLAG_NET_RESPONDER" in probe
    # Called while that volume's root is open, as the initramfs probe is (the
    # kernel, initramfs and options all come from the volume that has them).
    assert "load_boot_options_from_fs(root_file)" in _fn_body(code, "load_kernel_from_volume")
    # ...and handed to the kernel in BootInfo.
    assert "boot_info.flags = boot_flags" in _fn_body(code, "build_boot_info")


def test_kernel_hands_the_responder_option_to_postinit():
    # kernel_tail: the boot after the ring-1 cutover's steps
    body = _fn_body(_code(MAIN), "kernel_tail")
    assert "let run_net_responder: bool = boot_option(HARLAND_BOOT_FLAG_NET_RESPONDER)" in body
    # The crash-export boot raises its panic inside the network self-test.
    assert "let run_crash_export: bool = boot_option(HARLAND_BOOT_FLAG_CRASH_EXPORT)" in body
    assert "postinit_diagnostics(run_net_selftests, run_net_responder, run_crash_export)" in body


def test_postinit_waits_for_a_peer_ping_only_when_asked():
    """The responder window must be bounded, must poll the NIC (so ARP and
    ICMP are answered), and must log the counters that are the acceptance
    evidence in the serial log."""
    code = _code(KERNEL_SRC / "postinit.ritz")
    diagnostics = _fn_body(code, "postinit_diagnostics")
    assert "network_dhcp_ping(net_responder, crash_export)" in diagnostics
    net = _fn_body(code, "network_dhcp_ping")
    assert "network_wait_for_peer_ping()" in net
    wait = _fn_body(code, "network_wait_for_peer_ping")
    assert "net_poll()" in wait
    assert "deadline_after_us" in wait and "deadline_passed" in wait
    assert "icmp_echo_request_count()" in wait
    assert "icmp_echo_reply_sent_count()" in wait
    assert "[net] peer ping" in wait


def test_kernel_reads_flags_only_from_a_v3_boot_info():
    """An older loader leaves the flag 0 rather than undefined bytes. Since
    #1887 detect_boot_protocol reads the flags and kernel_main asks
    boot_option for each. Both protocols take the command line's flag words
    through one parser (boot_line.ritz), and a UEFI boot ORs in the loader's
    marker flags."""
    code = _code(MAIN)
    detect = _fn_body(code, "detect_boot_protocol")
    assert "boot_flags = adopt_mb2_cmdline(boot_info_addr)" in detect
    assert "boot_flags = adopt_bootinfo_cmdline(@*harland_boot_info)" in detect
    assert re.search(r"^var boot_flags: u32 = 0$", code, re.M)
    line = _code(BOOT_LINE)
    bootinfo = _fn_body(line, "adopt_bootinfo_cmdline")
    assert re.search(
        r"if info\.version >= HARLAND_BOOT_VERSION_FLAGS\n"
        r"\s+markers = info\.flags\n",
        bootinfo), bootinfo
    assert re.search(
        r"if info\.version >= HARLAND_BOOT_VERSION_CMDLINE\n"
        r"\s+line = bootinfo_cmdline\(info\.cmdline_phys, info\.cmdline_size\)\n",
        bootinfo), bootinfo
    assert "adopt(mb2_cmdline(mb_info_addr), 0)" in _fn_body(line, "adopt_mb2_cmdline")
    adopt = _fn_body(line, "adopt")
    assert "boot_cmdline_keep(line)" in adopt
    assert "let flags: u32 = cmdline_flags(boot_cmdline()) | markers" in adopt
    body = _fn_body(code, "kernel_tail")
    assert "let run_net_selftests: bool = boot_option(HARLAND_BOOT_FLAG_NET_SELFTEST)" in body
    assert "postinit_diagnostics(run_net_selftests, run_net_responder, run_crash_export)" in body


def test_kernel_imports_the_flag_constants():
    assert {"HARLAND_BOOT_FLAG_NET_SELFTEST", "HARLAND_BOOT_FLAG_NET_RESPONDER"} <= \
        _imports_from(_code(MAIN), "boot_abi.handoff")
    assert {"HARLAND_BOOT_VERSION_FLAGS", "HARLAND_BOOT_VERSION_CMDLINE"} <= \
        _imports_from(_code(BOOT_LINE), "boot_abi.handoff")


def test_only_the_qemu_nic_gates_ask_for_the_network_self_tests():
    """Only the NIC gates write the marker into their ESP; the other boots may
    mention it (to assert its absence) but must not create it."""
    for name in BOOT_SCRIPTS:
        assert (TOOLS / name).is_file(), f"missing boot script {name}"
        text = (TOOLS / name).read_text()
        if name in NIC_GATE_SCRIPTS:
            assert "esp/harland/net-selftest" in text, \
                f"the NIC gate {name} must create the boot option"
        else:
            assert "esp/harland/net-selftest" not in text, \
                f"{name} must not ask for the NIC tests"
    # The crash-export gate asks for its own option too.
    assert "esp/harland/crash-export" in (TOOLS / "test_crash_export_boot.sh").read_text()


def test_a_boot_without_the_option_asserts_the_skip_and_no_nic_init():
    """The runtime half of the gate: an ESP without the marker must log the
    skip and must not initialize the network stack (which would probe ENA)."""
    nvme = (TOOLS / "test_nvme_boot.sh").read_text()
    assert "[net] Network self-tests skipped" in nvme
    assert "network without the boot option" in nvme
