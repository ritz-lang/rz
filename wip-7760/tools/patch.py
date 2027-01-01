import sys,re
t=sys.argv[1]; p=t+'/projects/lx/src/lxk.ritz'; s=open(p).read()
def sub(a,b,n=1):
    global s
    assert s.count(a)==n,(a,s.count(a)); s=s.replace(a,b)
sub('''    let wrote: i64 = log_enosys(nr)
''','''    if nr == PROBE_SYSCALL
        probe_dump()
        return 0
    let wrote: i64 = log_enosys(nr)
''')
sub('''var g_kernel_lock: TicketLock
''','''var g_kernel_lock: TicketLock

# Probe #7760, never committed: waits for the kernel lock and holds of it of
# PROBE_CYCLES or more, kept in memory and written at PROBE_SYSCALL.
struct ProbeEvent
    from: u64
    to: u64
    cpu: i64
    hold: bool
    nr: i64                 # a hold's longest host call; a wait's entry reason
    out: u64                # a hold's cycles in host calls; a wait's takers ahead
    longest: u64

const PROBE_CYCLES: u64 = 3000000
const PROBE_SYSCALL: u64 = 7760
const PROBE_EVENTS: i64 = 600
var g_probe: [PROBE_EVENTS]ProbeEvent
var g_probe_used: i64
var g_probe_lost: i64
var g_probe_why: [VCPU_MAX]i64
var g_probe_taken: u64
var g_probe_nr: i64
var g_probe_out: u64
var g_probe_longest: u64

fn probe_note(event: ProbeEvent)
    if g_probe_used >= PROBE_EVENTS
        g_probe_lost += 1
        return
    g_probe[g_probe_used] = event
    g_probe_used += 1

# The lock is this vCPU's from `taken`, after a wait from `from`.
fn probe_took(from: u64, taken: u64, ahead: u64)
    if taken > from and taken - from > PROBE_CYCLES
        probe_note(ProbeEvent { from: from, to: taken, cpu: g_cpu, hold: false, nr: g_probe_why[g_cpu], out: ahead, longest: 0 })
    g_probe_why[g_cpu] = 0
    g_probe_taken = taken
    g_probe_nr = 0
    g_probe_out = 0
    g_probe_longest = 0

fn probe_gives()
    let now: u64 = read_tsc()
    if g_probe_taken != 0 and now > g_probe_taken and now - g_probe_taken > PROBE_CYCLES
        probe_note(ProbeEvent { from: g_probe_taken, to: now, cpu: g_cpu, hold: true, nr: g_probe_nr, out: g_probe_out, longest: g_probe_longest })

# A host call made with the lock held.
fn probe_called(nr: i64, from: u64)
    let took: u64 = read_tsc() -% from
    g_probe_out = g_probe_out +% took
    if took > g_probe_longest
        g_probe_longest = took
        g_probe_nr = nr

fn probe_num(n: u64)
    var raw: [20]u8 = [0; 20]
    var at: i64 = 20
    var left: u64 = n
    while at == 20 or left != 0
        at -= 1
        raw[at] = (0x30 + (left % 10)) as u8
        left = left / 10
    let digits: [u8] = @raw
    log_text(" ")
    log_text(strview_from_bytes(digits[at..20]))

fn probe_dump()
    for i in 0..g_probe_used
        let e: ProbeEvent = g_probe[i]
        log_text(if e.hold then "PHOLD" else "PWAIT")
        probe_num(e.cpu as u64)
        probe_num(e.from)
        probe_num(e.to)
        probe_num(e.nr as u64)
        probe_num(e.out)
        probe_num(e.longest)
        log_text("\\n")
    log_text("PEND")
    probe_num(g_probe_used as u64)
    probe_num(g_probe_lost as u64)
    log_text("\\n")
    g_probe_used = 0
    g_probe_lost = 0
''')
sub('''    atomic_store((page + PC_TABLES) as *u64, 0)
    g_kernel_lock.take()
    became_holder(page)
''','''    atomic_store((page + PC_TABLES) as *u64, 0)
    let from: u64 = read_tsc()
    let ahead: u64 = atomic_load(@g_kernel_lock.next as *u64) -% atomic_load(@g_kernel_lock.serving as *u64)
    g_kernel_lock.take()
    let taken: u64 = read_tsc()
    became_holder(page)
    probe_took(from, taken, ahead)
''')
sub('''    atomic_store((page + PC_TABLES) as *u64, 0)
    became_holder(page)
    true
''','''    atomic_store((page + PC_TABLES) as *u64, 0)
    became_holder(page)
    let taken: u64 = read_tsc()
    probe_took(taken, taken, 0)
    true
''')
i=s.index('fn release_kernel(tables: u64)'); j=s.index('    g_kernel_lock.give()\n',i)
s=s[:j]+'    probe_gives()\n'+s[j:]
open(p,'w').write(s)
print(s.count('g_kernel_lock.give()'),[l for l in s.split('\n') if 'kernel_lock.give' in l])
for m in re.finditer(r'LockHold.Held => return hypercall',s): print('held site')
