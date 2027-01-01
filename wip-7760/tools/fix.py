def sub(p,a,b,n=1):
    s=open(p).read(); assert s.count(a)==n,(p,a,s.count(a)); open(p,'w').write(s.replace(a,b))
M='kernel/src/vm/map.ritz'
sub(M,'''const NPT_PRESENT: u64 = 1
''','''const NPT_PRESENT: u64 = 1
''')
s=open(M).read(); a='''        NptPages.word(reached.base, npt_slot(gpa, NPT_LEAF_SHIFT))
'''; assert s.count(a)==1
i=s.index(a)+len(a)
s=s[:i]+'''
    # The host physical address of guest byte `gpa`, in memory an SVM guest
    # can write. None for a page with no leaf yet, a read-only one, or a
    # device's registers.
    pub fn writable_at(self: @NptPages, gpa: u64) -> Option<u64>
        let leaf: u64 = self.leaf(gpa)
        if (leaf & (NPT_PRESENT | LEAF_WRITE | NPT_UNCACHED)) != (NPT_PRESENT | LEAF_WRITE)
            return None
        Some((leaf & NPT_ADDR) | (gpa & (VM_PAGE - 1)))
'''+s[i:]
open(M,'w').write(s)
T='kernel/src/syscall/runtime/time.ritz'
s=open(T).read()
i=s.index("# What the caller's clock `clock_id` reads now"); j=s.index('# clock_settime(clock_id, *Timespec): the')
s=s[:i]+'''# What `clock_id` reads now on any CPU and for any caller, in nanoseconds:
# the TSC, and for CLOCK_REALTIME the wall clock's atomic offset word
# (drivers/rtc.ritz). None for a CPU-time clock, a clock this kernel does not
# keep, and a wall clock not set yet.
pub fn shared_clock_ns(clock_id: u64) -> Option<u64>
    if clock_id == ClockId.Realtime as u64
        return realtime_ns_now()
    if clock_is_monotonic(clock_id)
        return Some(time_ns())
    None

# clock_gettime(clock_id, *Timespec): the caller's page table is loaded.
# Runs on the calling CPU for every id.
pub fn sys_clock_gettime_handler(rdi: u64, rsi: u64, rdx: u64, r10: u64) -> i64
    let read: Option<u64> = if clock_is_cpu_time(rdi)
        then Some(proc_own_cpu_ns_now(proc_current_slot())) else shared_clock_ns(rdi)
    let ns: u64 = match read
        Some(n) => n
        None => return Errno.Inval as i64
    if uptr_check_write(rsi as *u8, sizeof(Timespec) as u64) != 0
        return Errno.Fault as i64
    user_store(rsi as *Timespec, timespec_from_ns(ns))
    0

'''+s[j:]
open(T,'w').write(s)
S='kernel/src/vm/svm.ritz'
sub(S,'import syscall.numbers { Syscall }\n','import syscall.numbers { Syscall }\nimport syscall.runtime.time { shared_clock_ns, timespec_from_ns }\n')
sub(S,'''# The hypercall the guest made at privilege `cpl`, if the gate lets it run.
# The vCPU-local calls are served here, on the vCPU's CPU; a runner's vCPU
# parks for any other, since only its owner's context can run it.
''','''# The time a runner's `vi` asked for, stored in its own page: 0, its
# ClockGettime's result. A guest kernel reads the clock with its locks held,
# and its owner may be serving a sibling's call. None leaves the call to the
# owner: another call, a clock that is the owner's own, or a buffer its own
# tables have to back or refuse.
fn runner_clock(vi: i64, vm: i64) -> Option<i64>
    if g_vcpu[vi].gpr[GPR_RAX] != (Syscall.ClockGettime as u64)
        return None
    let gpa: u64 = g_vcpu[vi].gpr[GPR_RSI]
    let bytes: u64 = sizeof(Timespec) as u64
    let _lent: u64 = user_buf(vm, gpa, bytes)?
    if (gpa & (VM_PAGE - 1)) > VM_PAGE - bytes
        return None
    let at: u64 = pages_of(vm).writable_at(gpa)?
    let ns: u64 = shared_clock_ns(g_vcpu[vi].gpr[GPR_RDI])?
    *(phys_to_virt(at) as *Timespec) = timespec_from_ns(ns)
    Some(0)

# The hypercall the guest made at privilege `cpl`, if the gate lets it run.
# The vCPU-local calls and a runner's clock reads are served here, on the
# vCPU's CPU; a runner's vCPU parks for any other, since only its owner's
# context can run it.
''')
sub(S,'''            if in_runner(vi)
                return CallStep.Park
''','''            if in_runner(vi)
                return match runner_clock(vi, vm_index(g_vcpu[vi].vm))
                    Some(result) => CallStep.Done(result)
                    None => CallStep.Park
''')
D='docs/SYSTEM.md'
sub(D,'''own CPU (`vm-runner` boot test: two siblings on two APs take turns by IPI).
''','''own CPU (`vm-runner` boot test: two siblings on two APs take turns by IPI). So is a
`ClockGettime` of the wall or a monotonic clock: a guest kernel reads it with its locks
held, and the owner may be busy with a sibling's call (`vm-runner-clock`).
''')
sub('docs/SMP_USER.md','''A hypercall the vCPU parked on runs as a hypercall does: forwarded unless `SYS_LOCAL` |''','''A hypercall the vCPU parked on runs as a hypercall does: forwarded unless `SYS_LOCAL`. A clock any CPU reads is no such call: the runner answers it in place (`vm/svm.ritz runner_clock`) |''')
