import sys,re
t=sys.argv[1]; p=t+'/projects/lx/src/lxk.ritz'; s=open(p).read()
def sub(a,b,n=1):
    global s
    assert s.count(a)>=1,a
    s=s.replace(a,b,n)
sub("""var g_kernel_lock: TicketLock
""","""var g_kernel_lock: TicketLock
# Probe: why each vCPU is about to wait for the lock, and a logged wait's floor.
var g_wait_why: [VCPU_MAX]i64
const PROBE_CYCLES: u64 = 12000000

fn probe_num(n: u64)
    var raw: [20]u8 = [0; 20]
    var at: i64 = 20
    var left: u64 = n
    while at == 20 or left != 0
        at -= 1
        raw[at] = (0x30 + (left % 10)) as u8
        left = left / 10
    log_text(strview_from_ptr(@raw[at], 20 - at))

fn probe_wait(from: u64, to: u64, cpu: i64)
    log_text("LOCKWAIT cpu ")
    probe_num(cpu as u64)
    log_text(" why ")
    probe_num(g_wait_why[cpu] as u64)
    log_text(" from ")
    probe_num(from)
    log_text(" to ")
    probe_num(to)
    log_text("\\n")
""")
sub("""    g_kernel_lock.take()
    became_holder(page)
""","""    let probe_from: u64 = read_tsc()
    g_kernel_lock.take()
    let probe_to: u64 = read_tsc()
    became_holder(page)
    if probe_to > probe_from and probe_to - probe_from > PROBE_CYCLES
        probe_wait(probe_from, probe_to, g_cpu)
    g_wait_why[g_cpu] = 0
""")
W="g_wait_why[load_u64(cpu_page() + PC_CPU) as i64] = "
sub("        Waits => lock_kernel()\n        NotClock => lock_kernel()\n",
    f"        Waits =>\n            {W}1\n            lock_kernel()\n        NotClock =>\n            {W}2\n            lock_kernel()\n")
for fn,k in (("pub fn lxk_on_tick() -> i64\n",3),("pub fn lxk_on_ipi() -> i64\n",4),("    interrupt_window()\n",5)):
    i=s.index(fn); j=s.index("    lock_kernel()\n",i); assert j-i<300,fn
    s=s[:j]+f"    {W}{k}\n"+s[j:]
open(p,'w').write(s)
p=t+'/projects/lx/guest/l4test.c'; s=open(p).read()
i=s.index("static long longest_gap_us(void) {"); j=s.index("\n}\n",i)
f=s[i:j].replace("    long last = 0, gap = 0;","    long last = 0, gap = 0;\n    unsigned long long was = rdtsc();").replace(
"        if (now - last > gap) gap = now - last;","        unsigned long long tsc = rdtsc();\n        if (now - last > gap) { gap = now - last; probe_from = was; probe_to = tsc; }\n        was = tsc;")
s=s[:i]+"static unsigned long long probe_from, probe_to;\n"+f+s[j:]
sub('munmap up to %ld us\\n", i, rc, probe_unmap_us);','munmap up to %ld us gap from %llu to %llu per_us %llu\\n", i, rc, probe_unmap_us, probe_from, probe_to, tsc_per_us()); fflush(stdout);')
open(p,'w').write(s)
