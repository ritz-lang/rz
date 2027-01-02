"""Harland's syscall handlers and their runtime live in syscall/runtime/* (AGAST #2751).

#1844 splits kernel/src/main.ritz by subsystem. This slice (#1844.5) moves every
`sys_*_impl` body, every per-syscall `sys_*_handler`, the dispatch-table fill
(syscall_table_init), the SYSCALL MSR setup (syscall_init) and the asm entry
target (syscall_handler) out of main.ritz into one module per area under
syscall/runtime/. It is a re-port of the #1844 branch's split onto main's
design, not a replay: #2121's fn-pointer table on `enum Syscall: u64` stays
(syscall/dispatch.ritz), as do #2123's Errno returns, #2132's whole-frame
parent resume and #2143's mb2 framebuffer.

The checks are structural, at source level:

* each moved fn, global and constant is defined in its area module, and
  main.ritz defines none of them;
* syscall_table_init still registers the same handlers, each imported from
  the module that defines it;
* the open handler lives in the process module (which owned
  g_child_pid/g_has_parent until AGAST #1882 moved process state into
  proc/table.ritz). Its old save/restore of them around sys_open is gone (#2761: the
  "corruption" was the syscall stack overrunning .data, not a compiler bug);
* symbols bound by name from outside Ritz (`call syscall_handler` in
  syscall_entry.s, `extern fn alloc_user_stack` in loader/elf.ritz) stay `pub`;
* main.ritz's SLOC (ritz-metrics) dropped by the size of the move.

Behaviour is unchanged by construction; the OVMF Tier-1 boot
(tools/test_tier1_boot.sh) is the runtime check.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RITZ0_DIR = Path(__file__).resolve().parents[1]
HARLAND = RITZ0_DIR.parents[1] / "harland"
KERNEL_SRC = HARLAND / "kernel" / "src"
MAIN = KERNEL_SRC / "main.ritz"
RUNTIME = KERNEL_SRC / "syscall" / "runtime"
METRICS = RITZ0_DIR.parents[1] / "larb" / "tools" / "ritz-metrics" / "ritz_metrics.py"

# area module -> the fns it now defines. (process.ritz's private prints_str
# is gone: it logs paths with klog.ritz's klog.)
AREAS = {
    "entry": ["syscall_init", "syscall_table_init", "syscall_handler"],
    "process": [
        "current_pid", "process_enter_init",
        "elf_status_errno", "sys_spawn_impl", "sys_spawn_args_impl", "sys_exit_impl", "sys_wait_impl",
        "sys_exit_handler", "sys_open_handler", "sys_spawn_handler", "sys_spawn_args_handler",
        "sys_spawn_bg_handler", "sys_spawn_io_handler", "sys_spawn_traced_handler", "sys_spawn_start_handler", "spawn_bg_from_user", "spawn_process", "wait_for_child",
        "spawn_child_begin", "process_spawn_image", "process_wait",
        "sys_wait_handler", "sys_wait_nohang_handler", "sys_wait_any_handler", "sys_kill_handler", "sys_getpid_handler", "sys_yield_handler", "sys_acpi_poweroff_handler",
        "sys_reboot_handler", "sys_panic_test_handler",
        "sys_boot_progress_handler",
    ],
    "file": [
        "directory_names",
        "sys_close_handler", "sys_fsync_handler", "sys_stat_handler", "sys_fstat_handler",
        "sys_lseek_handler", "sys_mkdir_handler", "sys_unlink_handler",
        "sys_rmdir_handler", "sys_write_handler", "sys_write_now_handler",
        "sys_read_handler", "sys_read_now_handler", "sys_readdir_handler", "tty_fd_ok",
        "sys_tty_getattr_handler", "sys_tty_setattr_handler", "sys_tty_setfg_handler",
        # TtyAttach (110): the session claims the console's input.
        "sys_tty_attach_handler",
        # TtyHold (0x608): one process reads the console alone.
        "sys_tty_hold_handler",
        # TtyGetwinsize (97), TtySetwinsize (98): a pty's window.
        "sys_tty_getwinsize_handler", "sys_tty_setwinsize_handler",
        "sys_sync_handler",
        "sys_getdents64_handler",  # Getdents64 (217)
        "sys_rename_handler",  # Rename (82)
        "sys_openat_handler", "sys_mkdirat_handler",  # Openat (257), Mkdirat (258)
        "at_base",
        # Ftruncate (77), Link (86), Utimensat (280) and Statfs (137): the
        # coreutils truncate/touch/ln/df syscalls.
        "sys_ftruncate_handler", "sys_link_handler", "sys_symlink_handler",
        "sys_readlink_handler", "sys_first_link_handler", "sys_lstat_handler",
        "sys_utimensat_handler", "sys_statfs_handler",
        "sys_chmod_handler", "sys_fchmod_handler",  # Chmod (0x11D), Fchmod (0x11E)
        # Unlinkat (0x11F), Symlinkat (0x120): ritzlib.confined's remove and link
        "readdir_to_user", "sys_unlinkat_handler", "sys_symlinkat_handler",
        "sys_fcntl_handler",  # Fcntl (0x121): an open file's status flags
    ],
    "ipc": [
        "sys_channel_create_handler", "sys_ipc_send_handler", "sys_ipc_recv_handler",
        "sys_ipc_close_handler", "sys_cap_grant_handler", "sys_cap_revoke_handler",
        "sys_cap_close_handler",  # CapClose (0x407): drop the caller's entry, not its copies
        "sys_cap_derive_handler", "sys_cap_info_handler", "sys_cap_check_handler",
        "sys_shm_map_handler",  # ShmMap (227)
        "sys_shm_create_handler",  # ShmCreate (235)
        "sys_ns_narrow_handler",  # NsNarrow (0x406): a NAMESPACE narrowed to a subtree
    ],
    # SysfsRegister (233): a service registers a /sys prefix.
    "sysfs": ["sys_sysfs_register_handler"],
    "memory": [
        "alloc_user_stack", "user_stack_reserve", "user_stack_overflow", "sys_mmap_impl", "sys_munmap_impl",
        "sys_mmap_handler", "sys_munmap_handler",
    ],
    "cwd": ["sys_getcwd_impl", "sys_chdir_impl", "sys_getcwd_handler", "sys_chdir_handler"],
    "input": ["sys_input_poll_impl", "sys_input_read_impl", "sys_input_poll_handler", "sys_input_read_handler",
              "sys_input_axis_handler"],
    "framebuffer": ["sys_fb_info_impl", "sys_fb_map_impl", "sys_fb_info_handler", "sys_fb_map_handler", "sys_fb_epoch_handler",
                    "sys_fb_present_handler"],
    # IvshmemMap (213): map a QEMU ivshmem-plain BAR into the caller.
    "ivshmem": ["sys_ivshmem_map_handler"],
    # GpuSubmit (0x705) and GpuMap (0x706): one virtio-gpu command, and the
    # host-visible window.
    "gpu": ["sys_gpu_submit_handler", "sys_gpu_map_handler"],
    # DeviceAssign (0x809): a DEVICE holder takes a NIC or a disk.
    "device": ["sys_device_assign_handler", "sys_device_freeze_handler", "sys_device_narrow_handler"],
    # QueueGrant (0x80B): the NIC's owner lends a queue pair to a QUEUE holder.
    "queue": ["sys_queue_grant_handler"],
    # VfGrant (0x80C): the NIC's owner gives an SR-IOV VF to a VF holder.
    "vf": ["sys_vf_grant_handler"],
    # TreeMake to TreeRemove (0xD07-0xD0A): a directory sealed, cloned and
    # removed whole.
    "tree": [
        "sys_tree_make_handler", "sys_tree_seal_handler", "sys_tree_clone_handler",
        "sys_tree_remove_handler",
    ],
    # DatasetClone to DatasetReady (0xD01-0xD06): an update of the system.
    "dataset": [
        "sys_dataset_clone_handler", "sys_dataset_open_handler", "sys_dataset_confirm_handler",
        "sys_dataset_rollback_handler", "sys_dataset_discard_handler", "sys_dataset_ready_handler",
    ],
    # TraceRead, TraceAttach and TraceDetach (0xB13, 0xB18, 0xB19): one
    # process's syscall events, behind TRACE on its job. trace_process_exited
    # is process.ritz's, for a traced or tracing process's exit.
    "trace": ["sys_trace_read_handler", "sys_trace_attach_handler", "sys_trace_detach_handler",
              "trace_process_exited"],
    # DrvIrqWait (220)
    "driver": ["drv_irq_wait_park_count", "sys_drv_irq_wait_handler",
               # DrvMmioMap (221), DrvDmaAlloc (222)
               "drv_mmio_map", "sys_drv_mmio_map_handler", "sys_drv_dma_alloc_handler",
               # DrvDmaFree (223)
               "sys_drv_dma_free_handler",
               # ShmWait (229), ShmNotify (230)
               "sys_shm_wait_handler", "sys_shm_notify_handler",
               # DrvNotifyWait (231)
               "sys_drv_notify_wait_handler"],
    # NetInfo (224), NetAddr (225), NetAttach (228): NoDev until a driver
    # and service exist; NetPublish (226) and the snapshot,
    # the exchange.
    "net": ["sys_net_info_handler", "sys_net_addr_handler", "sys_net_attach_handler",
            "sys_net_publish_handler", "net_attach_for", "net_publish_for",
            "ring_driver_published", "snapshot_invalidate",
            # the address snapshot NetAddr copies
            "net_addr_register", "net_addr_snapshot", "net_service_exited",
            # NetPublishAsync (236): NetPublish's fire-and-forget twin.
            "sys_net_publish_async_handler", "net_publish_for_async", "net_publish_serve"],
    # FileStart (0x124): a file call that does not wait for the disk.
    "filestart": ["sys_file_start_handler"],
    # Poll (7): the console's timed read.
    "poll": ["sys_poll_handler"],
    # SmpUser (253) and SmpUserLocal (252): the smp-user boot test.
    "smp_user": ["sys_smp_user_handler", "sys_smp_user_local_handler"],
    # Pipe (29) and the blocking pipe read/write.
    "pipe": ["sys_pipe_handler", "pipe_read_wait", "pipe_write_wait", "pipe_changed"],
    # PtyOpen (96) and the blocking pty read/write.
    "pty": ["sys_pty_open_handler", "pty_read_wait", "pty_write_wait", "pty_changed"],
    # ClockGettime (94) and Nanosleep (93): the monotonic clock and sleeping.
    "time": ["sys_clock_gettime_handler", "sys_clock_settime_handler", "sys_nanosleep_handler", "clock_is_monotonic", "timespec_from_ns", "timespec_sleep_us"],
    # GetRandom (232): the calling CPU's CSPRNG into the caller's buffer.
    "random": ["sys_getrandom_handler"],
    # PcmPlay (234) and the output stream's PcmOpen, PcmWrite, PcmStatus
    # and PcmClose: 48 kHz 16-bit stereo on the HD Audio output.
    "pcm": ["sys_pcm_play_handler", "sys_pcm_open_handler", "sys_pcm_write_handler",
            "sys_pcm_status_handler", "sys_pcm_close_handler"],
    # ResolverServe (237) and ResolverAttach (238): the resolver exchange.
    "resolver": ["sys_resolver_serve_handler", "sys_resolver_attach_handler",
                 "resolver_serve_for", "resolver_attach_for"],
    # The object ResolverAttach and WifiAttach hand a client and its service.
    "exchange": ["exchange_attach", "process_is_live"],
    # WifiServe, WifiAttach and RadioCheck (0x909-0x90B): the WiFi capability.
    "wifi": ["sys_wifi_serve_handler", "sys_wifi_attach_handler", "sys_radio_check_handler",
             "wifi_serve_for", "wifi_attach_for", "radio_check_for"],
    # ServiceServe, ServiceHandover, ServiceConnect (0x305-0x307),
    # ServiceNarrow (0x408), ServiceHold and ServiceRelease (0x308-0x309):
    # the service registry (ipc/service.ritz); ServiceMount (0x409): a
    # served name's path prefix (fs/served.ritz).
    "service": ["sys_service_serve_handler", "sys_service_handover_handler",
                "sys_service_connect_handler", "sys_service_narrow_handler",
                "sys_service_hold_handler", "sys_service_release_handler",
                "sys_service_mount_handler", "sys_service_limit_handler"],
    # ServiceFreeze to ServiceKeep (0x30B-0x30F): a name's server replaced
    # under load.
    "adopt": ["sys_service_freeze_handler", "sys_service_thaw_handler",
              "sys_service_adopt_handler", "sys_service_activate_handler",
              "sys_service_keep_handler"],
    # ResolverNarrow (239): a process narrows its own resolver capability.
    "resolver_narrow": ["sys_resolver_narrow_handler"],
    # BlockKeyInstall (240) and BlockKeyWipe (241): the cipher key into the
    # kernel's block-key store, gated on CAP_TYPE_BLOCK + WRITE;
    # BlockHeaderRead (0xB12): a header region out, gated on READ.
    "blockkey": ["sys_block_key_install_handler", "sys_block_key_wipe_handler",
                 "sys_block_header_read_handler",
                 # First-boot setup (0xB15-0xB17), gated on WRITE.
                 "sys_block_header_write_handler", "sys_block_setup_finish_handler",
                 "sys_setup_answers_handler",
                 # Unlock by TPM (0xB1A, 0xB1B), gated on WRITE.
                 "sys_tpm_transact_handler", "sys_pool_tpm_store_handler"],
    "prof": ["sys_prof_start_handler", "sys_prof_stop_handler", "sys_prof_drain_handler"],
    # JobCreate, JobKill and JobList (245-247) and JobSetLimits (0x211): the
    # JOB capability's calls;
    # ProcessAncestry (0x20F): a pid's parents within the caller's session;
    # HomeKeyLoad (0xB14): a home dataset's key, held while a job lives;
    # GroupKill (0x212): a spawn's group ended by its creator;
    # JobOpen (0x214): a handle on a live child job, by its id.
    "job": [
        "sys_job_create_handler", "sys_job_kill_handler", "sys_job_list_handler",
        "sys_process_ancestry_handler", "sys_home_key_load_handler",
        "sys_job_set_limits_handler", "sys_group_kill_handler", "sys_job_open_handler",
    ],
    # PagerServe to FaultRecover (0xE01 to 0xE0F): a pager's calls on its
    # memory objects, ObjectMap, and a process's recovery point.
    "object": [
        "sys_pager_serve_handler", "sys_pager_faults_handler", "sys_pager_grants_handler",
        "sys_object_make_handler", "sys_object_next_handler", "sys_object_supply_handler",
        "sys_object_reserve_handler", "sys_object_clean_handler", "sys_object_clean_done_handler",
        "sys_object_evict_handler", "sys_object_revoke_handler", "sys_object_refuse_handler",
        "sys_object_dirty_handler", "sys_object_map_handler", "sys_fault_recover_handler",
    ],
}

VARS = {
    # process.ritz's g_parent_ctx/g_parent_frame/g_has_parent/g_child_pid/
    # g_child_pml4/g_child_exit_code and cwd.ritz's g_cwd/g_cwd_len became
    # per-process Proc fields (proc/table.ritz).
    # memory.ritz's one global, g_next_mmap_addr, became a per-process cursor
    # (FsProc.mmap_next, fs/syscall.ritz).
    # framebuffer.ritz's g_user_fb_mapped/g_user_fb_addr cache was dropped in
    # sys_fb_map maps into each calling process.
}

CONSTS = {
    "entry": ["MSR_EFER", "MSR_STAR", "MSR_LSTAR", "MSR_SFMASK", "EFER_SCE"],
    "memory": ["PROT_READ", "PROT_WRITE", "PROT_EXEC", "MAP_PRIVATE", "MAP_ANONYMOUS", "MAP_FIXED",
               "USER_MMAP_START", "USER_MMAP_END", "USER_STACK_PAGES", "USER_STACK_GAP_PAGES",
               "USER_STACK_END", "USER_STACK_BASE", "USER_STACK_GAP_BASE"],
}

# What main.ritz still calls (kernel_main, run_init), by area.
MAIN_USES = {
    "entry": {"syscall_init", "syscall_register_smp_test"},
    "memory": {"alloc_user_stack"},
    "process": {"process_enter_init"},
}

# Called by name from outside Ritz's import system.
EXTERN_BOUND = {"entry": {"syscall_handler"}, "memory": {"alloc_user_stack"}}

# main.ritz SLOC (ritz-metrics) before this move, and the ceiling after it.
SLOC_BEFORE = 1336
SLOC_AFTER_MAX = 600


def _code(path):
    """Source with `#` comments stripped (no `#` occurs inside a string literal here)."""
    return "\n".join(line.split("#", 1)[0].rstrip() for line in path.read_text().splitlines())


def _fns(code):
    return {m.group(2): bool(m.group(1)) for m in re.finditer(r"^(pub\s+)?fn\s+(\w+)\s*\(", code, re.M)}


def _vars(code):
    return set(re.findall(r"^(?:pub\s+)?var\s+(\w+)\s*:", code, re.M))


def _consts(code):
    return set(re.findall(r"^(?:pub\s+)?const\s+(\w+)\s*:", code, re.M))


def _imports_from(code, module):
    m = re.search(rf"^import {re.escape(module)}\s*\{{([^}}]*)\}}", code, re.M)
    return set(re.findall(r"\w+", m.group(1))) if m else None


# Handlers whose area lives outside syscall/runtime, by the module entry.ritz
# imports them from.
OUTSIDE_RUNTIME = {
    "vm.call": [
        "sys_vm_create_handler", "sys_vcpu_create_handler", "sys_vm_map_handler",
        "sys_vm_destroy_handler", "sys_vcpu_run_handler", "sys_vcpu_regs_handler",
        "sys_vcpu_inject_handler", "sys_vcpu_irq_handler", "sys_vm_timer_handler", "sys_vcpu_start_handler",
        "sys_vcpu_wait_handler", "sys_vm_guest_only_handler",
    ],
}


def _area(name):
    return RUNTIME / f"{name}.ritz"


def _body(code, fn):
    m = re.search(rf"^(?:pub\s+)?fn {fn}\(.*?(?=^\S)", code + "\nEND", re.M | re.S)
    assert m, f"no fn {fn}"
    return m.group(0)


def _missing_from(area) -> list[str]:
    """What {area}.ritz should define and doesn't; its path when there is none."""
    path = _area(area)
    if not path.exists():
        return [f"{path.relative_to(KERNEL_SRC)} does not exist"]
    code = _code(path)
    wanted = [(AREAS, _fns), (VARS, _vars), (CONSTS, _consts)]
    return sorted(name for table, defined in wanted
                  for name in set(table.get(area, [])) - set(defined(code)))


def test_area_modules_define_their_code():
    bad = {area: missing for area in sorted(AREAS) if (missing := _missing_from(area))}
    assert not bad, f"not defined where the table says: {bad}"


def test_process_logs_paths_through_klog():
    """prints_str (serial only, so missing from the crash ring) became klog.ritz's
    klog_cstr (AGAST #1885), then klog of the path's StrView when klog_cstr
    went (#4686); process.ritz must not grow a private copy back."""
    code = _code(_area("process"))
    assert "klog" in (_imports_from(code, "klog") or set())
    assert "prints_str" not in _fns(code)


def test_each_fn_defined_once_across_the_kernel():
    """Kernel symbols are global (`extern fn` binds by bare name), so a moved fn
    must not survive as a second definition anywhere."""
    moved = {fn for fns in AREAS.values() for fn in fns}
    seen = {}
    for p in KERNEL_SRC.rglob("*.ritz"):
        for fn in _fns(_code(p)):
            if fn in moved:
                seen.setdefault(fn, []).append(str(p.relative_to(KERNEL_SRC)))
    dup = {fn: ps for fn, ps in seen.items() if len(ps) > 1}
    assert not dup, dup


def test_main_defines_none_of_it():
    code = _code(MAIN)
    fns = _fns(code)
    left = sorted(f for f in fns if re.fullmatch(r"sys_\w+_(impl|handler)", f)
                  or f in {fn for fns in AREAS.values() for fn in fns})
    assert not left, f"main.ritz still defines {left}"
    all_vars = {v for vs in VARS.values() for v in vs}
    assert not all_vars & _vars(code), sorted(all_vars & _vars(code))
    all_consts = {c for cs in CONSTS.values() for c in cs}
    assert not all_consts & _consts(code), sorted(all_consts & _consts(code))
    assert not re.search(r"^\s+syscall_register\(", code, re.M), "main.ritz still fills the table"
    assert "struct ParentContext" not in code


def test_main_imports_what_it_calls():
    code = _code(MAIN)
    for area, uses in MAIN_USES.items():
        imported = _imports_from(code, f"syscall.runtime.{area}")
        assert imported == uses, f"main.ritz imports {imported} from syscall.runtime.{area}, want {uses}"
        fns = _fns(_code(_area(area)))
        assert all(fns.get(n) for n in uses), f"not pub in {area}.ritz: {uses}"


def test_run_init_enters_pid1_through_process():
    """run_init no longer writes process.ritz's globals itself: it asks
    process_enter_init for PID 1, then jumps to /bin/init."""
    body = _body(_code(MAIN), "run_init")
    assert not re.search(r"\bg_(has_parent|child_\w+|parent_\w+)\b", body), body
    assert body.index("process_enter_init()") < body.index("jump_to_userspace("), body


def test_extern_bound_symbols_stay_pub():
    for area, names in EXTERN_BOUND.items():
        fns = _fns(_code(_area(area)))
        assert all(fns.get(n) for n in names), {n: fns.get(n) for n in names}
    assert re.search(r"^\s+call syscall_handler$", (HARLAND / "kernel" / "syscall_entry.s").read_text(), re.M)
    assert re.search(r"^extern fn alloc_user_stack\(\) -> u64$", _code(KERNEL_SRC / "loader" / "elf.ritz"), re.M)


def test_table_registers_handlers_imported_from_their_area():
    """syscall_table_init fills the #2121 table with the same handlers as before,
    each taken from the area module that defines it."""
    code = _code(_area("entry"))
    regs = re.findall(r"^\s+syscall_register\(Syscall\.(\w+),\s*(\w+)\)", _body(code, "syscall_table_init"), re.M)
    # 38 since ShmMap (227); 39 with DrvIrqWait (220);
    # 42 with NetInfo, NetAddr, NetAttach; 43 with Poll (7);
    # 45 with Stat and Fstat (4, 5); 47 with DrvMmioMap and
    # DrvDmaAlloc (221, 222); 49 with ShmWait and ShmNotify
    # (229, 230); 50 with NetPublish (226); 51 with DrvDmaFree
    # (223); 53 with the smp-user test's SmpUser and SmpUserLocal
    # (253, 252); 54 with Getdents64 (217); 56 with Rmdir and
    # Unlink (84, 87); 58 with Pipe and SpawnIo (29, 90); 59
    # with DrvNotifyWait (231); 64 with WaitNohang, Kill, Nanosleep,
    # ClockGettime (91-94) and Rename (82); 65 with GetRandom (232,
    # the kernel CSPRNG); 67 with Openat (257) and Mkdirat (258);
    # 68 with SysfsRegister (233, the /sys service mount); 69 with PcmPlay
    # (234, the HD Audio output); 70 with ClockSettime (95, the wall-clock
    # service); 73 with PtyOpen (96), TtyGetwinsize (97) and TtySetwinsize
    # (98); 74 with FbEpoch (212); 76 with ResolverServe and
    # ResolverAttach (237, 238); 77 with ResolverNarrow (239);
    # 78 with SpawnTraced (99); 79 with TtyAttach (110, the session's
    # input attachment); 80 with ShmCreate (235); 84 with Ftruncate,
    # Link, Utimensat and Statfs (77, 86, 280, 137); 86 with BlockKeyInstall
    # and BlockKeyWipe (240, 241); 89 with ProfStart, ProfStop and
    # ProfDrain (242-244); 90 with InputAxis (52); 91 with
    # Reboot (201); 94 with JobCreate, JobKill and JobList (245-247);
    # 95 with NetPublishAsync (236, NetPublish's fire-and-forget twin);
    # 96 with IvshmemMap (213, the panda demo's shared request); 104 with
    # lx's hypervisor calls, VmCreate, VcpuCreate, VmMap, VmDestroy,
    # VcpuRun, VcpuRegs, VcpuInject and VmTimer, from the vm area; 108 with
    # PcmOpen, PcmWrite, PcmStatus and PcmClose, the HDA output stream; 109
    # with ProcessAncestry (0x20F); 112 with Symlink, Readlink and Lstat; 113
    # with NsNarrow (0x406, a NAMESPACE narrowed to a subtree); 114 with
    # BootProgress (0xB11, init raising /sys/boot/progress); 115 with
    # CapClose (0x407, drop the caller's entry, not its copies); 116 with
    # Fsync (0x11C); 118 with GpuSubmit and GpuMap, the virtio-gpu command
    # and its host window; 120 with DeviceAssign and DeviceFreeze (0x809,
    # 0x80A); 124 with VcpuStart and VcpuWait (0xC09, 0xC0A, a vCPU on a
    # runner CPU of its own) and VmIpi and VmIdle (0xC0B, 0xC0C), which a
    # process is refused: only a guest makes them; 125 with FbPresent
    # (0x707); 127 with Chmod and Fchmod (0x11D, 0x11E); 128 with WaitAny
    # (0x210, a wait on a set of children); 130 with Unlinkat and Symlinkat
    # (0x11F, 0x120); 131 with BlockHeaderRead (0xB12, the unlock client's
    # header copies); 132 with QueueGrant (0x80B, a queue pair lent to a
    # QUEUE holder); 133 with TraceRead (0xB13, one process's syscall
    # events); 134 with PanicTest (0xF05, the boot-suite runner's crash
    # suite); 135 with HomeKeyLoad (0xB14, a home key held for a job);
    # 136 with VfGrant (0x80C, an SR-IOV VF given to a VF holder); 137 with
    # Fcntl (0x121, an open file's status flags); 138 with WriteNow (0x122,
    # a write that never waits for room); 139 with ReadNow (0x123, a read
    # that never waits for input); 142 with BlockHeaderWrite,
    # BlockSetupFinish and SetupAnswers (0xB15-0xB17, first-boot setup);
    # 145 with WifiServe, WifiAttach and RadioCheck (0x909-0x90B); 151 with
    # DatasetClone to DatasetReady (0xD01-0xD06, an update of the system);
    # 152 with DeviceNarrow (0x80D, a DEVICE capability on fewer devices);
    # 167 with the pager's and the memory objects' (0xE01 to 0xE0F); 169 with
    # TraceAttach and TraceDetach (0xB18, 0xB19); 170 with JobSetLimits
    # (0x211, a job's memory, CPU and process limits); 171 with GroupKill
    # (0x212, a spawn's group ended by its creator); 172 with FileStart
    # (0x124, a file call that does not wait for the disk); 173 with SpawnStart
    # (0x213, a held child started by its parent); 177 with ServiceServe,
    # ServiceHandover, ServiceConnect and ServiceNarrow (0x305-0x307, 0x408),
    # the service registry; 178 with VcpuIrq (0xC0D, a device interrupt that
    # goes into a vCPU); 179 with JobOpen (0x214, a handle on a live child
    # job); 183 with TreeMake, TreeSeal, TreeClone and TreeRemove
    # (0xD07-0xD0A, a directory sealed, cloned and removed whole); 184 with
    # FirstLink (0x125, the first symbolic link on a path); 186 with
    # ServiceHold and ServiceRelease (0x308-0x309), which park connects to a
    # name and let them go; 188 with
    # TpmTransact and PoolTpmStore (0xB1A, 0xB1B, a sealed pool opened by the
    # machine's TPM); 189 with TtyHold (0x608, the console read by one
    # process); 190 with ServiceMount (0x409, a served name's path prefix);
    # 191 with ServiceLimit (0x30A, how long a caller waits for a service);
    # 196 with ServiceFreeze to ServiceKeep (0x30B-0x30F).
    assert len(regs) == 196, regs
    for _, handler in regs:
        owner = [m for m, fns in OUTSIDE_RUNTIME.items() if handler in fns]
        if owner:
            path = KERNEL_SRC.joinpath(*owner[0].split(".")).with_suffix(".ritz")
            assert handler in (_imports_from(code, owner[0]) or set()), \
                f"entry.ritz doesn't import {handler} from {owner[0]}"
            assert _fns(_code(path))[handler], f"{handler} is not pub in {path.name}"
            continue
        owner = [a for a, fns in AREAS.items() if handler in fns]
        assert len(owner) == 1, f"{handler} is defined in no area module"
        imported = _imports_from(code, f"syscall.runtime.{owner[0]}") or set()
        assert handler in imported, f"entry.ritz doesn't import {handler} from syscall.runtime.{owner[0]}"
        assert _fns(_code(_area(owner[0])))[handler], f"{handler} is not pub in {owner[0]}.ritz"
    # The branch's 29-arm ladder is not what came across.
    assert not re.search(r"\brax == ", code), "an `if rax ==` ladder is back"
    assert "syscall_table_init()" in _body(code, "syscall_init")


def test_sys_open_handler_calls_sys_open_without_the_old_workaround():
    """The open handler, in the process module, checks the namespace
    capability; on the BSP, open_path validates the path and returns
    sys_open's result directly. An AP forwards to that same open_path.
    The save/restore of those globals that used to wrap the call is gone
    (#2761): what clobbered them was the 4 KiB syscall stack overrunning
    .data, fixed in syscall_entry.s. The flags have a name since #4472
    because the O_CREAT path needs a second capability check; r10 is the
    O_CREAT mode since #4832. The path is validated and opened in
    open_body: on the BSP the handler calls it directly, and on an AP an
    open of a served mount goes to its service while any other open is
    forwarded to the BSP, so the capability checks still come first."""
    code = _code(_area("process"))
    body = _body(code, "sys_open_handler")
    assert "cap_process_has(pid, CAP_TYPE_NAMESPACE, CAP_RIGHT_READ)" in body, body
    assert "return open_path(rdi, rsi, flags, r10 as u32)" in body, body
    assert "open_path(ptr, len, flags, mode)" in _body(code, "open_forward")
    made = _body(code, "open_path")
    assert "user_path_in(ptr, len, Follow.Parents)" in made, made
    assert "return sys_open(path_arg.view(), path_arg.room(), flags, mode)" in made, made
    here = _body(code, "open_here")
    steps = ["open_served_off_bsp(ptr, len, flags, mode)", "if not fs_open_only_reads(flags)",
             "open_image_here(pid, ptr, len, flags)"]
    at = [here.index(step) for step in steps]
    assert at == sorted(at), here
    assert "saved_child_pid" not in body and "saved_has_parent" not in body, body
    assert "WORKAROUND" not in _area("process").read_text()


def test_channel_create_handler_gates_on_channel_capability():
    """SYS_CHANNEL_CREATE mints endpoint handles, so a process whose CHANNEL
    capability was revoked must be refused before the endpoint table is
    touched (AGAST #4479). Either channel right qualifies, as for
    SYS_IPC_CLOSE (#4472). On success it writes the two packed handles
    through the caller's out pointer, so the pair keeps the packed-handle
    ABI."""
    body = _body(_code(_area("ipc")), "sys_channel_create_handler")
    assert "cap_process_has_any(pid, CAP_TYPE_CHANNEL, CAP_RIGHT_SEND | CAP_RIGHT_RECV)" in body, body
    assert "Errno.Perm as i64" in body, body
    assert "uptr_check_write(rdi as *u8, 16)" in body, body
    assert "sys_channel_create(pid)" in body, body
    assert "cap_handle_pack(handles.endpoint_a)" in body, body
    assert "cap_handle_pack(handles.endpoint_b)" in body, body



def test_service_registry_calls_run_on_the_bsp():
    """The registry's names table (ipc/service.ritz) has no lock: it is safe
    because every Service* call is forwarded to the BSP and runs there one at
    a time. A Service* call marked SYS_LOCAL would race it on an AP."""
    entry = _code(RUNTIME / "entry.ritz")
    locals_ = _body(entry, "syscall_mark_locals")
    marked = re.findall(r"syscall_mark_local\(Syscall\.(\w+)\)", locals_)
    assert marked, "syscall_mark_locals lists the SYS_LOCAL calls"
    service = [name for name in marked if name.startswith("Service")]
    assert not service, f"registry calls marked SYS_LOCAL: {service}"
    for call in ("ServiceServe", "ServiceHandover", "ServiceConnect", "ServiceNarrow",
                 "ServiceHold", "ServiceRelease"):
        assert re.search(rf"syscall_register\(Syscall\.{call},", entry), f"{call} is registered"

@pytest.mark.integration   # runs ritz-metrics in a subprocess
def test_main_sloc_dropped(tmp_path):
    out = tmp_path / "m.json"
    proc = subprocess.run([sys.executable, str(METRICS), "--json", str(out), str(MAIN)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    sloc = json.loads(out.read_text())["files"][0]["sloc"]
    assert sloc <= SLOC_AFTER_MAX, f"main.ritz SLOC {sloc} (was {SLOC_BEFORE})"
