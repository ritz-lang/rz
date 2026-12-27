"""Findings of tools/check_duplicates.py that are not copies to remove, and why.

The floor of `duplicate_pins.toml` is what is left after these. An entry is
`path:fn`, or a directory with a trailing `/`, under the kind it answers;
`--check` fails on one that no longer matches anything, so the table only
shrinks. A cross-project entry takes its fn out of the comparison: the other
copies are still compared with each other, so name one end of a pair.

Not for a copy that is merely work to remove: that stays in the pin.
Raw syscalls and `asm` have their own table, raw_allowlist.py.
"""

from __future__ import annotations

_KERNEL = "projects/harland/kernel/src/"
_RITZ0_TESTS = "projects/ritz/ritz0/test/"

_SERVES = "the kernel's own side: it does the work that the ritzlib fn of this name asks for by syscall"
_STAND_IN = "stands in for the kernel's fn of this name, which the module under test links against"
_LANGUAGE = "a compiler test: the fn is the code under test, so an import would test ritzlib's instead"
_FIXTURE = "shares only a word with dataset.dataset_ready: it makes the value under test"

# {kind: {entry: reason}}
EXEMPT = {
    "name-family": {
        f"{_KERNEL}drivers/acpi/tables.ritz:acpi_poweroff": _SERVES,
        f"{_KERNEL}fs/block_key.ritz:block_key_install": _SERVES,
        f"{_KERNEL}fs/block_key.ritz:block_key_wipe": _SERVES,
        f"{_KERNEL}fs/syscall.ritz:sys_close": _SERVES,
        f"{_KERNEL}fs/syscall.ritz:sys_dup": _SERVES,
        f"{_KERNEL}fs/syscall.ritz:sys_ftruncate": _SERVES,
        f"{_KERNEL}fs/syscall.ritz:sys_lseek": _SERVES,
        f"{_KERNEL}ipc/channel.ritz:channel_create": _SERVES,
        f"{_KERNEL}proc/sched.ritz:sched_yield": _SERVES,
        f"{_KERNEL}vm/svm.ritz:vcpu_exits": _SERVES,
        f"{_KERNEL}vm/svm.ritz:vcpu_set_rip": _SERVES,
        f"{_KERNEL}syscall/runtime/file.ritz:at_fdcwd":
            "the dirfd value the kernel accepts; ritzlib.sys, which has the caller's, is hosted",
        f"{_KERNEL}syscall/runtime/smp_user.ritz:cpu_time":
            "a boot self-test of per-CPU busy time that shares only its name with process.cpu_time",
        f"{_KERNEL}drivers/cmos_calc.ritz:days_from_civil":
            "ritzlib.datetime formats into Strings and is not in ritzlib's freestanding core",
        "projects/harland/test/test_callsite.ritz:sched_yield": _STAND_IN,
        "projects/harland/test/test_sysservice.ritz:sched_yield": _STAND_IN,
        "projects/harland/test/test_vm_vtimer.ritz:ready": _FIXTURE,
        "projects/harland/wifi/test/test_wifi_service.ritz:ready": _FIXTURE,
        "projects/prism/test/test_greeter.ritz:ready": _FIXTURE,
        _RITZ0_TESTS: _LANGUAGE,
    },
    "body-match": {
        _RITZ0_TESTS: _LANGUAGE,
        "projects/harland/boot_abi/src/cmdline.ritz:is_separator":
            "boot_abi imports only ritzlib's bare part, for the loader; ascii_is_json_space is in ascii, which is not bare",
    },
    "cross-project": {
        _RITZ0_TESTS: _LANGUAGE,
        "projects/lx/src/lxk.ritz:wrmsr":
            "a guest kernel's one-instruction wrapper; lxk cannot link harland's kernel",
        "projects/ritz/ritz1/src/ast_expr_syntax.ritz:match_arm_set_body":
            "alike by chance: it sets a match arm's two fields, zeus's sets a config's",
        "projects/http/lib/quic_packet.ritz:quic_is_long_header":
            "alike by chance: QUIC's header-form bit and mausoleum's response bit are both 0x80",
    },
}
