# Profile-only counters for lx under VMX (#7559). Never committed to a car.
import sys
root=sys.argv[1]
def patch(path, edits, tail=''):
    p=root+'/projects/'+path; s=open(p).read()
    for a,b in edits:
        assert s.count(a)==1,(path,s.count(a),a[:90]); s=s.replace(a,b)
    open(p,'w').write(s+tail)

# --- Harland: TSC around every VM entry, exits by reason, hypercalls by number
patch('harland/kernel/src/vm/svm.ritz',[
('fn vmx_run_loop(vi: i64) -> i64\n','''fn vmx_run_loop(vi: i64) -> i64
    let from: u64 = rdtsc()
    if g_kx_last != 0
        g_kx_out_n += 1
        g_kx_out_c += from -% g_kx_last
    let ended: i64 = vmx_run_inner(vi)
    g_kx_last = rdtsc()
    g_kx_runs += 1
    g_kx_run_c += g_kx_last -% from
    ended

fn vmx_run_inner(vi: i64) -> i64
'''),
('        let step: VmxStep = vmx_launch(@g_vcpu[vi].gpr[0], g_vcpu[vi].launched)\n','''        let kx_in: u64 = rdtsc()
        let step: VmxStep = vmx_launch(@g_vcpu[vi].gpr[0], g_vcpu[vi].launched)
        let kx_out: u64 = rdtsc()
        g_kx_guest_n += 1
        g_kx_guest_c += kx_out -% kx_in
'''),
('        match vmx_exit(vi, vm, step)\n','''        let kx_step: ExitStep = vmx_exit(vi, vm, step)
        let kx_why: i64 = (step.reason & 127) as i64
        g_kx_exit_n[kx_why] += 1
        g_kx_exit_c[kx_why] += rdtsc() -% kx_out
        match kx_step
'''),
('    match guest_call(vi, vmx_ss_cpl(vmx_guest_ss_ar()))\n','''    let kx_nr: i64 = (g_vcpu[vi].gpr[GPR_RAX] & 1023) as i64
    let kx_from: u64 = rdtsc()
    let kx_call: CallStep = guest_call(vi, vmx_ss_cpl(vmx_guest_ss_ar()))
    g_kx_hyper_n[kx_nr] += 1
    g_kx_hyper_c[kx_nr] += rdtsc() -% kx_from
    match kx_call
'''),
('fn free_vm(vm: i64, id: i64)\n','fn free_vm(vm: i64, id: i64)\n    kx_dump()\n'),
('fn vmx_arm_inject(vi: i64) -> bool\n','''fn vmx_arm_inject(vi: i64) -> bool
    kx_start()
'''),
],'''
# Profile counters: cleared when a VM of more than a probe's entries ends.
var g_kx_first: u64
var g_kx_last: u64
var g_kx_runs: u64
var g_kx_run_c: u64
var g_kx_out_n: u64
var g_kx_out_c: u64
var g_kx_guest_n: u64
var g_kx_guest_c: u64
var g_kx_exit_n: [128]u64
var g_kx_exit_c: [128]u64
var g_kx_hyper_n: [1024]u64
var g_kx_hyper_c: [1024]u64

fn kx_start()
    if g_kx_first == 0
        g_kx_first = rdtsc()

fn kx_line(what: StrView, which: i64, n: u64, c: u64)
    klog("[kx] ")
    klog(what)
    klog(" ")
    klog_dec(which)
    klog(" n=")
    klog_dec(n as i64)
    klog(" c=")
    klog_dec(c as i64)
    klog("\\n")

fn kx_dump()
    if g_kx_guest_n > 1000
        kx_line("wall", 0, 1, rdtsc() -% g_kx_first)
        kx_line("run", 0, g_kx_runs, g_kx_run_c)
        kx_line("outside", 0, g_kx_out_n, g_kx_out_c)
        kx_line("guest", 0, g_kx_guest_n, g_kx_guest_c)
        for i in 0..128
            if g_kx_exit_n[i] != 0
                kx_line("exit", i, g_kx_exit_n[i], g_kx_exit_c[i])
        for i in 0..1024
            if g_kx_hyper_n[i] != 0
                kx_line("hyper", i, g_kx_hyper_n[i], g_kx_hyper_c[i])
        kx_line("end", 0, 0, 0)
    g_kx_first = 0
    g_kx_last = 0
    g_kx_runs = 0
    g_kx_run_c = 0
    g_kx_out_n = 0
    g_kx_out_c = 0
    g_kx_guest_n = 0
    g_kx_guest_c = 0
    for i in 0..128
        g_kx_exit_n[i] = 0
        g_kx_exit_c[i] = 0
    for i in 0..1024
        g_kx_hyper_n[i] = 0
        g_kx_hyper_c[i] = 0
''')

# --- lxk: whose time it is, from one stamp to the next (the vCPUs take turns)
def wrap(sig,name,state,after):
    return (f'pub fn {name}({sig}) -> i64\n' if name!='user_fault' else 'pub fn user_fault(sig: i64)\n')
patch('lx/src/lxk.ritz',[
('pub fn lxk_on_syscall() -> i64\n','''pub fn lxk_on_syscall() -> i64
    px(PX_CALL + ((load_u64(save_slot(SAVE_NR)) & 511) as i64))
    let back: i64 = px_on_syscall()
    px(PX_RING3)
    back

fn px_on_syscall() -> i64
'''),
('pub fn lxk_on_tick() -> i64\n','''pub fn lxk_on_tick() -> i64
    px(PX_TICK)
    let back: i64 = px_on_tick()
    px(PX_RING3)
    back

fn px_on_tick() -> i64
'''),
('pub fn lxk_on_ipi() -> i64\n','''pub fn lxk_on_ipi() -> i64
    px(PX_IPI)
    let back: i64 = px_on_ipi()
    px(PX_RING3)
    back

fn px_on_ipi() -> i64
'''),
('pub fn lxk_on_resume() -> i64\n','''pub fn lxk_on_resume() -> i64
    px(PX_RESUME)
    let back: i64 = px_on_resume()
    px(PX_RING3)
    back

fn px_on_resume() -> i64
'''),
('pub fn pf_handle() -> i64\n','''pub fn pf_handle() -> i64
    px(PX_FAULT)
    let back: i64 = px_pf_handle()
    if back == 0
        px(PX_RING3)
    back

fn px_pf_handle() -> i64
'''),
('pub fn user_fault(sig: i64)\n','''pub fn user_fault(sig: i64)
    px(PX_FAULT_LEAVES)
    px_user_fault(sig)
    px(PX_RING3)

fn px_user_fault(sig: i64)
'''),
('fn park_halt(why: u64) -> i64\n','''fn park_halt(why: u64) -> i64
    px(if why == PARK_READY then PX_PARK_READY else PX_PARK_IDLE)
'''),
('fn zero_page(gpa: u64)\n','fn zero_page(gpa: u64)\n    g_px_zeroed += 1\n'),
('fn copy_page(dst: u64, src: u64)\n','fn copy_page(dst: u64, src: u64)\n    g_px_copied += 1\n'),
('    match filled\n        Touch.Backed => restrict_leaf(cr3, page, prot)\n','''    match filled
        Touch.Backed =>
            g_px_filled += 1
            restrict_leaf(cr3, page, prot)
'''),
('fn image_touch(page: u64, wait: DiskWait) -> Touch\n','fn image_touch(page: u64, wait: DiskWait) -> Touch\n    g_px_image += 1\n'),
('fn fix_fault(va: u64) -> WriteFix\n','fn fix_fault(va: u64) -> WriteFix\n    g_px_write += 1\n'),
('            TaskRoot.Boot | TaskRoot.Table => write_cr3(cr3)\n            TaskRoot.Forged =>\n                end_forged_root(slot, cr3)\n','''            TaskRoot.Boot | TaskRoot.Table =>
                g_px_roots += 1
                write_cr3(cr3)
            TaskRoot.Forged =>
                end_forged_root(slot, cr3)
'''),
('    store_u64(EXIT_GPA, EXIT_MAGIC)\n    store_u64(EXIT_GPA + 8, code)\n','    px_dump()\n    store_u64(EXIT_GPA, EXIT_MAGIC)\n    store_u64(EXIT_GPA + 8, code)\n'),
],'''
# Profile: cycles by what this guest was doing. One set for all vCPUs, which
# take turns on VMX.
const PX_RING3: i64 = 0
const PX_TICK: i64 = 1
const PX_IPI: i64 = 2
const PX_RESUME: i64 = 3
const PX_FAULT: i64 = 4
const PX_FAULT_LEAVES: i64 = 5
const PX_PARK_IDLE: i64 = 6
const PX_PARK_READY: i64 = 7
const PX_CALL: i64 = 16
const PX_STATES: i64 = 528
const PX_PIDS: i64 = 256
var g_px_now: i64
var g_px_at: u64
var g_px_n: [528]u64
var g_px_c: [528]u64
var g_px_pid_c: [256]u64
var g_px_pid_n: [256]u64
var g_px_zeroed: u64
var g_px_copied: u64
var g_px_filled: u64
var g_px_image: u64
var g_px_write: u64
var g_px_roots: u64

fn px(state: i64)
    let at: u64 = read_tsc()
    if g_px_at != 0
        let spent: u64 = at -% g_px_at
        g_px_c[g_px_now] += spent
        if g_px_now == PX_RING3 and task_ok(g_cur)
            let pid: i64 = (g_tasks[g_cur].tgid as i64) & (PX_PIDS - 1)
            g_px_pid_c[pid] += spent
            g_px_pid_n[pid] += 1
    g_px_n[state] += 1
    g_px_now = state
    g_px_at = at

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
        if g_px_n[i] != 0 or g_px_c[i] != 0
            px_line("state", i, g_px_n[i], g_px_c[i])
    for i in 0..PX_PIDS
        if g_px_pid_n[i] != 0
            px_line("pid", i, g_px_pid_n[i], g_px_pid_c[i])
    px_line("zeroed", 0, g_px_zeroed, 0)
    px_line("copied", 0, g_px_copied, 0)
    px_line("filled", 0, g_px_filled, 0)
    px_line("imagefaults", 0, g_px_image, 0)
    px_line("writefaults", 0, g_px_write, 0)
    px_line("roots", 0, g_px_roots, 0)
''')
print('profile patch applied')
