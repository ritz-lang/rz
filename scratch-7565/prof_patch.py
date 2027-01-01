# Profile-only counters for lxk, a set per vCPU (after #7559's, which has one
# set because VMX vCPUs take turns). Never for a train.
import sys
p=sys.argv[1]+'/projects/lx/src/lxk.ritz'; s=open(p).read()
def rep(a,b):
    global s
    assert s.count(a)==1,(s.count(a),a[:90]); s=s.replace(a,b)
def wrap(name,state):
    rep(f'pub fn {name}() -> i64\n',f'''pub fn {name}() -> i64
    px({state})
    let back: i64 = px_{name}()
    px(PX_RING3)
    back

fn px_{name}() -> i64
''')
wrap('lxk_on_syscall','px_call(load_u64(save_slot(SAVE_NR)))')
wrap('lxk_on_tick','PX_TICK'); wrap('lxk_on_ipi','PX_IPI'); wrap('lxk_on_resume','PX_RESUME')
rep('pub fn pf_handle() -> i64\n','''pub fn pf_handle() -> i64
    px(PX_FAULT)
    let back: i64 = px_pf_handle()
    if back == 0
        px(PX_RING3)
    back

fn px_pf_handle() -> i64
''')
rep('pub fn user_fault(sig: i64)\n','''pub fn user_fault(sig: i64)
    px(PX_FAULT_LEAVES)
    px_user_fault(sig)
    px(PX_RING3)

fn px_user_fault(sig: i64)
''')
rep('fn park_halt(why: u64) -> i64\n','''fn park_halt(why: u64) -> i64
    px(if why == PARK_READY then PX_PARK_READY else PX_PARK_IDLE)
''')
rep('fn zero_page(gpa: u64)\n','fn zero_page(gpa: u64)\n    g_px_zeroed += 1\n')
rep('fn copy_page(dst: u64, src: u64)\n','fn copy_page(dst: u64, src: u64)\n    g_px_copied += 1\n')
rep('    g_kernel_lock.take()\n    became_holder(page)\n','''    let px_from: u64 = px_tsc()
    g_kernel_lock.take()
    px_lock(px_tsc() -% px_from)
    became_holder(page)
''')
rep('fn hypercall(nr: i64, a1: i64, a2: i64, a3: i64, a4: i64) -> i64\n','''fn hypercall(nr: i64, a1: i64, a2: i64, a3: i64, a4: i64) -> i64
    let px_from: u64 = px_tsc()
    let back: i64 = px_hypercall(nr, a1, a2, a3, a4)
    px_host(nr, px_tsc() -% px_from)
    back

fn px_hypercall(nr: i64, a1: i64, a2: i64, a3: i64, a4: i64) -> i64
''')
rep('    store_u64(EXIT_GPA, EXIT_MAGIC)\n','    px_dump()\n    store_u64(EXIT_GPA, EXIT_MAGIC)\n')
s+='''
const PX_RING3: i64 = 0
const PX_TICK: i64 = 1
const PX_IPI: i64 = 2
const PX_RESUME: i64 = 3
const PX_FAULT: i64 = 4
const PX_FAULT_LEAVES: i64 = 5
const PX_PARK_IDLE: i64 = 6
const PX_PARK_READY: i64 = 7
const PX_CALL: i64 = 16
const PX_OTHER: i64 = 15        # calls past the table
const PX_STATES: i64 = 304
const PX_HOSTS: i64 = 256

# One vCPU's profile, which only it writes.
struct PxCpu
    state: i64
    at: u64
    n: [304]u32
    c: [304]u64
    lock_n: u64
    lock_c: u64

var g_px: [4]PxCpu
var g_px_host_n: [256]u32
var g_px_host_c: [256]u64
var g_px_zeroed: u64
var g_px_copied: u64

fn px_tsc() -> u64
    var low: u64 = 0
    var high: u64 = 0
    asm x86_64 (out low: rax, out high: rdx):
        rdtsc
    (high << 32) | (low & 0xFFFFFFFF)

fn px_cpu() -> i64
    load_u64(cpu_page() + PC_CPU) as i64

fn px_call(nr: u64) -> i64
    if nr < (PX_STATES - PX_CALL) as u64 then PX_CALL + (nr as i64) else PX_OTHER

fn px(state: i64)
    let k: i64 = px_cpu()
    let at: u64 = px_tsc()
    if g_px[k].at != 0
        g_px[k].c[g_px[k].state] += at -% g_px[k].at
    g_px[k].n[state] += 1
    g_px[k].state = state
    g_px[k].at = at

fn px_lock(spent: u64)
    let k: i64 = px_cpu()
    g_px[k].lock_n += 1
    g_px[k].lock_c += spent

fn px_host(nr: i64, spent: u64)
    let slot: i64 = (nr & 63) + ((nr >> 8) & 3) * 64
    g_px_host_n[slot] += 1
    g_px_host_c[slot] += spent

fn px_digits(buf: @&[96]u8, from: i64, value: u64) -> i64
    var tmp: [20]u8 = [0; 20]
    var x: u64 = value
    var n: i64 = 0
    loop
        tmp[n] = ((x % 10) + ('0' as u64)) as u8
        n += 1
        x = x / 10
        if x == 0
            break
    for i in 0..n
        buf[from + i] = tmp[n - 1 - i]
    from + n

fn px_line(what: StrView, which: i64, n: u64, c: u64)
    var buf: [96]u8 = [0; 96]
    var at: i64 = 0
    for b in "[px] "
        buf[at] = b
        at += 1
    for b in what
        buf[at] = b
        at += 1
    buf[at] = ' '
    at = px_digits(@&buf, at + 1, which as u64)
    buf[at] = ' '
    at = px_digits(@&buf, at + 1, n)
    buf[at] = ' '
    at = px_digits(@&buf, at + 1, c)
    buf[at] = '\\n'
    at += 1
    for i in 0..at
        put_byte(LOG_GPA + (i as u64), buf[i])
    let _wrote: i64 = write_host_now(2, LOG_GPA, at)

fn px_dump()
    for i in 0..PX_STATES
        var n: u64 = 0
        var c: u64 = 0
        for k in 0..4
            n += g_px[k].n[i] as u64
            c += g_px[k].c[i]
        if n != 0 or c != 0
            px_line("state", i, n, c)
    for i in 0..PX_HOSTS
        if g_px_host_n[i] != 0
            px_line("host", ((i / 64) << 8) + (i % 64), g_px_host_n[i] as u64, g_px_host_c[i])
    for k in 0..4
        px_line("lock", k, g_px[k].lock_n, g_px[k].lock_c)
    px_line("zeroed", 0, g_px_zeroed, 0)
    px_line("copied", 0, g_px_copied, 0)
'''
open(p,'w').write(s); print('patched')
