def sub(p,a,b,n=1):
    s=open(p).read(); assert s.count(a)==n,(p,a,s.count(a)); open(p,'w').write(s.replace(a,b))
G='kernel/src/vm/guest.ritz'
sub(G,'''# The probe guest: load eax, ecx and edx,''','''# The clock guest: read CLOCK_MONOTONIC into GUEST_CLOCK_TIME_AT, count that
# at GUEST_CLOCK_COUNT_AT, then read CLOCK_THREAD_CPUTIME_ID the same way and
# halt with its result in eax. The first is a clock any CPU reads; the
# second is its owner's own time.
pub const GUEST_SYS_CLOCK_READ: u32 = 0x502
pub const GUEST_CLOCK_COUNT_AT: i64 = GUEST_TEXT_AT
pub const GUEST_CLOCK_TIME_AT: i64 = GUEST_TEXT_AT + 8
const GUEST_CLOCKS: [2]u32 = [1, 3]

# Fill `page` with the clock guest. False when `page` is short or `gpa`
# cannot hold it.
pub fn guest_write_clock_page(page: [u8], gpa: u64, op: u8) -> bool
    if page.len < PAGE or not fits(gpa)
        return false
    page.zero()
    var at: i64 = 0
    for clock in GUEST_CLOCKS
        at = put_mov(page, at, REG_EAX, GUEST_SYS_CLOCK_READ)
        at = put_mov(page, at, REG_EDI, clock)
        at = put_mov(page, at, REG_ESI, (gpa + (GUEST_CLOCK_TIME_AT as u64)) as u32)
        at = put_hyper(page, at, op)
        put(page, at, OP_INC_MEM[0])
        put(page, at + 1, OP_INC_MEM[1])
        put_u32(page, at + 2, (gpa + (GUEST_CLOCK_COUNT_AT as u64)) as u32)
        at += 6
    at = put_hlt(page, at)
    put_tables(page, gpa)
    at <= GUEST_TEXT_AT

# The probe guest: load eax, ecx and edx,''')
S='kernel/src/vm/smp_guest.ritz'
sub(S,'guest_write_probe_page, GuestProbe,','guest_write_probe_page, GuestProbe,\n    guest_write_clock_page,')
sub(S,'    Probe(GuestProbe)\n    Loop','    Clock\n    Probe(GuestProbe)\n    Loop')
sub(S,'        GuestKind.Probe(probe) =>','        GuestKind.Clock => guest_write_clock_page(image, GUEST_GPA, guest_hyper_op(false))\n        GuestKind.Probe(probe) =>')
sub(S,'''

# Which guest a page holds.''','''
    ClockParked             # a clock any CPU reads waited for the vCPU's owner
    ClockOff                # the guest's reading is outside the owner's two around it
    ClockAlone              # the owner's own CPU time was read without its owner

# Which guest a page holds.''')
sub(S,'''                klog(", none of its markers")
''','''                klog(", none of its markers")
            ClockParked => klog("a started vCPU's monotonic clock read waited for its owner")
            ClockOff => klog("a started vCPU read a time outside its owner's two around it")
            ClockAlone => klog("a started vCPU read its owner's CPU time without the owner")
''')
M='kernel/src/vm/smp.ritz'
sub(M,'import arch.x86_64.tsc { deadline_after_us, deadline_passed }','import arch.x86_64.tsc { deadline_after_us, deadline_passed, time_ns }')
sub(M,'    GUEST_RDTSCP_FAULTED,\n','    GUEST_RDTSCP_FAULTED, GUEST_CLOCK_COUNT_AT, GUEST_CLOCK_TIME_AT,\n')
sub(M,'''# Wait until the ping count reaches `turns`, or KICK_WAIT_US go by.
fn count_reaches(guest: @SmpGuest, turns: u32) -> bool
    let deadline: u64 = deadline_after_us(KICK_WAIT_US)
    while atomic_load(guest.word(GUEST_PING_COUNT_AT)) < turns
''','''const NS_PER_S: u64 = 1000000000

# The time the clock guest last stored, in nanoseconds.
fn guest_time_ns(guest: @SmpGuest) -> u64
    let stored: *u64 = guest.word(GUEST_CLOCK_TIME_AT) as *u64
    *stored * NS_PER_S + *(stored + 1)

# The clock guest, started, with an owner that serves it nothing until its
# first read is counted: a monotonic read needs no owner. Its CPU-time read
# then parks it for the owner, who serves it on the way to the halt.
fn read_clocks(guest: @SmpGuest) -> Result<(), SmpError>
    let before: u64 = time_ns()
    match runner_start(guest.vcpu)
        Ok(_) => pass
        Err(e) => return Err(SmpError.Run("start", e as i64))
    if not word_reaches(guest, GUEST_CLOCK_COUNT_AT, 1)
        return Err(SmpError.ClockParked)
    let deadline: u64 = deadline_after_us(KICK_WAIT_US)
    while not runner_has_news(guest.vm) and not deadline_passed(deadline)
        cpu_pause()
    if atomic_load(guest.word(GUEST_CLOCK_COUNT_AT)) != 1
        return Err(SmpError.ClockAlone)
    if not (before <= guest_time_ns(guest) <= time_ns())
        return Err(SmpError.ClockOff)
    match look_for_halt(guest.vm)
        Ok(_) => pass
        Err(e) => return Err(SmpError.Run("no halt after the clock reads", e as i64))
    match vcpu_rax(guest.vcpu).unwrap_or(-1)
        0 => Ok(())
        code => Err(SmpError.Run("a CPU-time read", code))

fn clock_test() -> Result<(), SmpError>
    match first_ap()
        Some(_) => pass
        None => return Err(SmpError.NoAp)
    let guest: SmpGuest = make_guest(USER_AP, GuestKind.Clock)?
    let done: Result<(), SmpError> = read_clocks(@guest)
    guest.end()
    done

# A started vCPU reads the monotonic clock on its own CPU, whatever its
# owner is doing, and its owner's CPU time only through the owner. Needs SVM
# and a started AP.
pub fn vm_runner_clock_boot_test() -> bool
    match clock_test()
        Ok(_) =>
            klog("[vm-runner] a started vCPU read the clock without its owner\\n")
            true
        Err(e) =>
            e.report()
            false

# Wait until the guest's word at `at` reaches `count`, or KICK_WAIT_US go by.
fn word_reaches(guest: @SmpGuest, at: i64, count: u32) -> bool
    let deadline: u64 = deadline_after_us(KICK_WAIT_US)
    while atomic_load(guest.word(at)) < count
''')
sub(M,'if not count_reaches(guest, STOP_TURNS)','if not word_reaches(guest, GUEST_PING_COUNT_AT, STOP_TURNS)')
P='kernel/src/postinit.ritz'
sub(P,'vm_runner_wake_boot_test, vm_masked_boot_test,','vm_runner_wake_boot_test, vm_masked_boot_test,\n    vm_runner_clock_boot_test,')
sub(P,'        boot_test_result("vm-runner", vm_runner_boot_test())\n','        boot_test_result("vm-runner", vm_runner_boot_test())\n        boot_test_result("vm-runner-clock", vm_runner_clock_boot_test())\n')
sub('tools/suite_checks.py','"vm-runner-wake", "vm-runner")','"vm-runner-wake", "vm-runner", "vm-runner-clock")')
T='test/test_vm_map.ritz'
s=open(T).read()
i=s.index('[[test]]\nfn test_leaf_bits_keeps_write_only')
s=s[:i]+'''[[test]]
fn test_the_host_writes_a_guest_page_only_where_the_guest_could() -> i32
    let tables: NptPages = reset_tables()
    assert tables.writable_at(GUEST_GPA).is_none(), "no leaf"
    let host: u64 = 0x7654000
    map_or_fail(@tables, GUEST_GPA, host, NPT_LEAF)
    assert tables.writable_at(GUEST_GPA + 0x18).unwrap_or(0) == host + 0x18, "the host address of that byte"
    map_or_fail(@tables, GUEST_GPA, host, leaf_bits(NPT_LEAF, false))
    assert tables.writable_at(GUEST_GPA).is_none(), "a page the guest cannot write"
    map_or_fail(@tables, GUEST_GPA, host, npt_device_leaf(NPT_LEAF))
    assert tables.writable_at(GUEST_GPA).is_none(), "device registers are no memory"
    0

'''+s[i:]
open(T,'w').write(s)
