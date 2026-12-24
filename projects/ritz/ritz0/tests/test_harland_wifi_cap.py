"""WifiServe, WifiAttach and RadioCheck (0x909-0x90B): who may be the WiFi
service, talk to it, and hold the radio (syscall/runtime/wifi.ritz,
docs/WIFI.md).

The test compiles the real wifi.ritz, cap/types.ritz, driver_abi's
wifi.ritz and errno.ritz into a host program, with doubles for the
capability table, the process table, held_object and the exchange, and
drives:

* serve: refused without ASSIGN, even holding READ and WRITE; taken once,
  Exist while the holder lives, and taken over once it is gone;
* attach: refused without READ, NoDev with no live service, Inval for the
  service itself; the grant word carries control only for a client that
  has WRITE;
* the radio check: the caller must own the IRQ it names, before the target
  is looked at; no such process and a zombie are Srch; a target needs
  ASSIGN.
"""

import subprocess

import pytest

import fast_link
from test_harland_vf_grant import HARLAND, KERNEL_SRC, _compile

pytestmark = pytest.mark.integration

REAL = {
    "syscall/runtime/wifi.ritz": KERNEL_SRC / "syscall" / "runtime" / "wifi.ritz",
    "syscall/errno.ritz": KERNEL_SRC / "syscall" / "errno.ritz",
    "cap/types.ritz": KERNEL_SRC / "cap" / "types.ritz",
    "driver_abi/wifi.ritz": HARLAND / "driver_abi" / "src" / "wifi.ritz",
}

CAP_TABLE = """\
import cap.types { CAP_TYPE_WIFI }

var rights_of: [64]u32
var irq_owner_pid: u32 = 0

pub fn double_wifi(pid: u32, rights: u32)
    rights_of[pid as i64] = rights

pub fn double_irq_owner(pid: u32)
    irq_owner_pid = pid

pub fn cap_irq_owner(object_id: u64) -> u32
    if object_id == 0x100 then irq_owner_pid else 0

pub fn cap_process_has(pid: u32, cap_type: u8, right: u32) -> bool
    cap_type == CAP_TYPE_WIFI and (rights_of[pid as i64] & right) == right
"""

PROC_TABLE = """\
import ritzlib.option

pub const PROC_ZOMBIE: i32 = 5
const RUNNING: i32 = 1

var states: [64]i32
var current: u64 = 0

pub fn double_proc(pid: u32, alive: bool)
    states[pid as i64] = if alive then RUNNING else PROC_ZOMBIE

pub fn double_gone(pid: u32)
    states[pid as i64] = 0

pub fn double_current(pid: u32)
    current = pid as u64

pub fn proc_current_pid() -> u64
    current

pub fn proc_slot_of(pid: u64) -> Option<i32>
    if pid < 64 and states[pid as i64] != 0
        return Some(pid as i32)
    None

pub fn proc_state(slot: i32) -> i32
    states[slot]
"""

DRIVER = """\
import ritzlib.option
import cap.types { CAP_TYPE_IRQ }

# Handle 1 is the NIC's IRQ, in every table.
pub fn held_object(pid: u32, packed: u64, cap_type: u8) -> Option<u64>
    if packed == 1 and cap_type == CAP_TYPE_IRQ
        return Some(0x100)
    None
"""

EXCHANGE = """\
import proc.table { proc_slot_of }

var last_service: u32 = 0
var last_grant: u32 = 0

pub fn double_service() -> u32
    last_service

pub fn double_grant() -> u32
    last_grant

pub fn process_is_live(pid: u32) -> bool
    proc_slot_of(pid as u64).is_some()

pub fn exchange_attach(client: u32, service: u32, grant: u32) -> i64
    last_service = service
    last_grant = grant
    1000 + client as i64
"""

DOUBLES = {
    "cap/table.ritz": CAP_TABLE,
    "proc/table.ritz": PROC_TABLE,
    "syscall/runtime/driver.ritz": DRIVER,
    "syscall/runtime/exchange.ritz": EXCHANGE,
}

CLAIMS = {
    1: "serve needs ASSIGN",
    2: "an attach before any service is NoDev",
    3: "ASSIGN takes the service, again by the same process, through the handler",
    4: "the service is Exist while its holder lives",
    5: "attach needs READ",
    6: "the service cannot attach to itself",
    7: "a reader attaches without control",
    8: "a writer attaches with control",
    9: "a dead service is NoDev, and another process takes its place",
    10: "the radio check is refused for an IRQ not held",
    11: "the radio check is refused for an IRQ held but not owned",
    12: "pid 0, a pid past u32, an unknown pid and a zombie are Srch",
    13: "a target without ASSIGN is refused",
    14: "a target with ASSIGN is entitled",
}

PROGRAM = """\
import cap.table { double_irq_owner, double_wifi }
import cap.types { CAP_RIGHT_ASSIGN, CAP_RIGHT_READ, CAP_RIGHT_WRITE }
import driver_abi.wifi { WIFI_GRANT_CONTROL }
import proc.table { double_current, double_gone, double_proc }
import syscall.errno { Errno }
import syscall.runtime.exchange { double_grant, double_service }
import syscall.runtime.wifi {
    radio_check_for, sys_radio_check_handler, sys_wifi_attach_handler, sys_wifi_serve_handler,
    wifi_attach_for, wifi_serve_for,
}

const NETD: u32 = 10
const WIFID: u32 = 20
const HEIR: u32 = 21
const READER: u32 = 30
const WRITER: u32 = 31
const NOBODY: u32 = 32
const ZOMBIE: u32 = 33
const MISSING: u64 = 40
const IRQ: u64 = 1

fn main() -> i32
    double_proc(NETD, true)
    double_proc(WIFID, true)
    double_proc(HEIR, true)
    double_proc(READER, true)
    double_proc(WRITER, true)
    double_proc(NOBODY, true)
    double_proc(ZOMBIE, false)
    double_wifi(WIFID, CAP_RIGHT_READ | CAP_RIGHT_WRITE | CAP_RIGHT_ASSIGN)
    double_wifi(HEIR, CAP_RIGHT_ASSIGN)
    double_wifi(ZOMBIE, CAP_RIGHT_ASSIGN)
    double_wifi(READER, CAP_RIGHT_READ)
    double_wifi(WRITER, CAP_RIGHT_READ | CAP_RIGHT_WRITE)
    double_irq_owner(NETD)
    let perm: i64 = Errno.Perm as i64
    if wifi_serve_for(NOBODY) != perm or wifi_serve_for(WRITER) != perm
        return 1
    if wifi_attach_for(READER) != Errno.NoDev as i64
        return 2
    double_current(WIFID)
    if sys_wifi_serve_handler(0, 0, 0, 0) != 0 or wifi_serve_for(WIFID) != 0
        return 3
    if wifi_serve_for(HEIR) != Errno.Exist as i64
        return 4
    if wifi_attach_for(NOBODY) != perm or wifi_attach_for(HEIR) != perm
        return 5
    if wifi_attach_for(WIFID) != Errno.Inval as i64
        return 6
    double_current(READER)
    if sys_wifi_attach_handler(0, 0, 0, 0) != 1030 or double_grant() != 0
        return 7
    if double_service() != WIFID
        return 7
    if wifi_attach_for(WRITER) != 1031 or double_grant() != WIFI_GRANT_CONTROL
        return 8
    double_gone(WIFID)
    if wifi_attach_for(READER) != Errno.NoDev as i64 or wifi_serve_for(HEIR) != 0
        return 9
    double_proc(WIFID, true)
    if radio_check_for(NETD, WIFID as u64, 9) != perm
        return 10
    if radio_check_for(READER, WIFID as u64, IRQ) != perm or radio_check_for(READER, MISSING, IRQ) != perm
        return 11
    let srch: i64 = Errno.Srch as i64
    if radio_check_for(NETD, 0, IRQ) != srch or radio_check_for(NETD, 0x1_0000_0000 + WIFID as u64, IRQ) != srch
        return 12
    if radio_check_for(NETD, MISSING, IRQ) != srch or radio_check_for(NETD, ZOMBIE as u64, IRQ) != srch
        return 12
    if radio_check_for(NETD, WRITER as u64, IRQ) != perm
        return 13
    double_current(NETD)
    if sys_radio_check_handler(WIFID as u64, IRQ, 0, 0) != 0
        return 14
    0
"""


def test_wifi_capability_gates_the_service_the_clients_and_the_radio(tmp_path):
    tree = tmp_path / "tree"
    sources = {**DOUBLES, **{rel: path.read_text() for rel, path in REAL.items()}}
    for rel, text in sources.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(text)
    (tmp_path / "t.ritz").write_text(PROGRAM)
    objs = [str(_compile(tmp_path, tmp_path / "t.ritz", "t"))]
    objs += [str(_compile(tmp_path, tree / rel, rel[:-5].replace("/", "_"), ("--no-runtime",)))
             for rel in sources]
    exe = tmp_path / "t"
    link = fast_link.clang(["clang", "--target=x86_64-unknown-linux-gnu", *objs, "-o", str(exe),
                            "-nostdlib", "-no-pie"], capture_output=True, text=True)
    assert link.returncode == 0, f"link failed:\n{link.stderr[-3000:]}"
    rc = subprocess.run([str(exe)], capture_output=True, timeout=60, check=False).returncode
    assert rc == 0, f"claim failed: {CLAIMS.get(rc, f'exit {rc}')}"
