# The smp-user boot test's CPL-3 stub (AGAST #4881, kernel/src/syscall/runtime/smp_user.ritz)
#
# Position-independent: process_spawn_image_on copies it to USER_IMAGE_BASE
# of its own page table. RDI is the mode, RSI the bump count (MODE_COUNT).
# It asks where its local call and its forwarded call ran (OP_WHERE on
# SmpUserLocal and SmpUser), and in MODE_COUNT checks in (OP_ARRIVE), waits
# for the other process (OP_GO), then makes RSI forwarded and RSI local
# bumps, alternating. It exits with local_cpu | forwarded_cpu << 8.
#
# MODE_WAKE (test (b)): RSI is the role, WAITS_FIRST or NOTIFIES_FIRST. It
# polls OP_HANDLE until the kernel has granted its shm handle, then, in its
# role's order, ShmWaits once for DATA on it and, once OP_PEER_PARKED says
# the other process is parked on an idle CPU, ShmNotifies DATA. Its wait
# done, it says so (OP_DONE), and it exits only once the other's wait is
# done too (OP_PEER_DONE): an exit retires its handle, which posts
# PEER_CLOSE to the other from the BSP and would wake it there. It exits
# with the wait's return | the CPU it resumed on << 8 | the CPU it notified
# from << 16 | the records << 24 | the DATA bit << 28.
#
# MODE_SPIN (test (d)): it calls OP_SPIN until the kernel answers 1, keeping
# its CPU busy, and exits with 0.
#
# MODE_JITTER (the isolated-core test): RSI is a TSC deadline. It asks how
# many TSC cycles make a long gap (OP_JITTER_LONG), then reads the TSC back
# to back, with no syscall, until the deadline: every gap between two
# readings is time the CPU spent elsewhere. It reports the longest gap and
# the number of long ones (OP_JITTER_REPORT, RSI and RDX) and exits with 0.
#
# MODE_CLOCK: RSI 0 reads CLOCK_MONOTONIC twice and reports each sample
# (OP_CLOCK, RSI seconds, RDX nanoseconds), exiting 0 when both reads
# succeed. RSI 1 reads CLOCK_REALTIME once and reports it the same way.
#
# MODE_FS: Lstats /tmp/smp-fs four times, opens it and Reads it four times,
# Closes it, then asks for the file's refcount on the BSP (OP_FS_HOLDS on
# SmpUser). A read of zero (EOF) is success. Exits 0 when open, every
# lstat, every read, the close and the forwarded call succeeded.
#
# syscall_entry.s restores the callee-saved registers, so rbx, rbp and
# r12-r15 survive every syscall.

.equ SYS_READ,            0x101
.equ SYS_OPEN,            0x103
.equ SYS_CLOSE,           0x104
.equ SYS_EXIT,            0x201
.equ SYS_LSTAT,           0x11B
.equ SYS_CLOCK_GETTIME,   0x502
.equ SYS_SHM_WAIT,        0xA02
.equ SYS_SHM_NOTIFY,      0xA03
.equ SYS_SMP_USER,        0xF03
.equ SYS_SMP_USER_LOCAL,  0xF04
.equ CLOCK_REALTIME,      0
.equ CLOCK_MONOTONIC,     1
.equ OP_ARRIVE,           1
.equ OP_GO,               2
.equ OP_BUMP,             3
.equ OP_WHERE,            4
.equ OP_HANDLE,           5
.equ OP_PEER_PARKED,      6
.equ OP_DONE,             7
.equ OP_PEER_DONE,        8
.equ OP_SPIN,             9
.equ OP_JITTER_LONG,      10
.equ OP_JITTER_REPORT,    11
.equ OP_CLOCK,            12
.equ OP_FS_HOLDS,         13
.equ MODE_COUNT,          1
.equ MODE_WAKE,           3
.equ MODE_SPIN,           4
.equ MODE_JITTER,         5
.equ MODE_CLOCK,          6
.equ MODE_FS,             7
.equ FS_N,                4
.equ WAITS_FIRST,         0
.equ EVENT_DATA,          1
.equ WAKE_DEADLINE_MS,    5000

.section .text
.global smp_user_stub_start
.type smp_user_stub_start, @function
smp_user_stub_start:
    movq %rdi, %r12              # mode
    movq %rsi, %r13              # bumps of each kind, or the role
    cmpq $MODE_WAKE, %r12
    je .Lsmp_wake
    cmpq $MODE_SPIN, %r12
    je .Lsmp_spin
    cmpq $MODE_JITTER, %r12
    je .Lsmp_jitter
    cmpq $MODE_CLOCK, %r12
    je .Lsmp_clock
    cmpq $MODE_FS, %r12
    je .Lsmp_fs
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_WHERE, %edi
    syscall
    movq %rax, %r14              # the CPU the local call ran on
    movl $SYS_SMP_USER, %eax
    movl $OP_WHERE, %edi
    syscall
    shlq $8, %rax
    orq %rax, %r14               # | the forwarded call's CPU << 8
    cmpq $MODE_COUNT, %r12
    jne .Lsmp_user_exit
    testq %r13, %r13
    jz .Lsmp_user_exit
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_ARRIVE, %edi
    syscall
.Lsmp_user_wait:
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_GO, %edi
    syscall
    testq %rax, %rax
    jz .Lsmp_user_wait
.Lsmp_user_bump:
    movl $SYS_SMP_USER, %eax
    movl $OP_BUMP, %edi
    syscall
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_BUMP, %edi
    syscall
    decq %r13
    jnz .Lsmp_user_bump
.Lsmp_user_exit:
    movq %r14, %rdi
    movl $SYS_EXIT, %eax
    syscall
    ud2                          # exit does not return

.Lsmp_spin:
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_SPIN, %edi
    syscall
    testq %rax, %rax
    jz .Lsmp_spin
    xorl %r14d, %r14d
    jmp .Lsmp_user_exit

.Lsmp_jitter:
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_JITTER_LONG, %edi
    syscall
    movq %rax, %r15              # a gap this many cycles long is long
    xorl %r14d, %r14d            # the longest gap
    xorl %ebp, %ebp              # the long gaps
    rdtsc
    shlq $32, %rdx
    orq %rdx, %rax
    movq %rax, %rbx              # the previous reading
.Lsmp_jitter_read:
    rdtsc
    shlq $32, %rdx
    orq %rdx, %rax
    movq %rax, %rcx
    subq %rbx, %rcx              # the gap since the previous reading
    movq %rax, %rbx
    cmpq %r14, %rcx
    jbe .Lsmp_jitter_not_longest
    movq %rcx, %r14
.Lsmp_jitter_not_longest:
    cmpq %r15, %rcx
    jb .Lsmp_jitter_short
    incq %rbp
.Lsmp_jitter_short:
    cmpq %r13, %rbx
    jb .Lsmp_jitter_read
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_JITTER_REPORT, %edi
    movq %r14, %rsi
    movq %rbp, %rdx
    syscall
    xorl %r14d, %r14d
    jmp .Lsmp_user_exit

.Lsmp_wake:
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_HANDLE, %edi
    movq %r13, %rsi
    syscall
    testq %rax, %rax
    jz .Lsmp_wake                # not granted yet
    movq %rax, %r15              # the shm handle
    xorl %r14d, %r14d            # the exit status
    cmpq $WAITS_FIRST, %r13
    jne .Lsmp_wake_notify_first
    call .Lsmp_wait_once
    call .Lsmp_notify_parked_peer
    jmp .Lsmp_wake_exit
.Lsmp_wake_notify_first:
    call .Lsmp_notify_parked_peer
    call .Lsmp_wait_once
.Lsmp_wake_exit:
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_PEER_DONE, %edi
    movq %r13, %rsi
    syscall
    testq %rax, %rax
    jz .Lsmp_wake_exit
    jmp .Lsmp_user_exit

# One ShmWait for DATA on r15, its request on the stack: the source at 0,
# the record at 16, the WaitRequest at 32 (sources, source_count, out_cap,
# out, deadline, out_count, _pad). ORs its fields into r14.
.Lsmp_wait_once:
    subq $80, %rsp
    movq %r15, 0(%rsp)
    movl $EVENT_DATA, 8(%rsp)
    movl $0, 12(%rsp)
    movq $0, 16(%rsp)
    movq $0, 24(%rsp)
    leaq 0(%rsp), %rax
    movq %rax, 32(%rsp)
    movl $1, 40(%rsp)
    movl $1, 44(%rsp)
    leaq 16(%rsp), %rax
    movq %rax, 48(%rsp)
    movq $WAKE_DEADLINE_MS, 56(%rsp)
    movq $0, 64(%rsp)
    leaq 32(%rsp), %rdi
    movl $SYS_SHM_WAIT, %eax
    syscall
    movzbl %al, %eax
    orq %rax, %r14               # the wait's return
    movl 64(%rsp), %eax
    andl $15, %eax
    shlq $24, %rax
    orq %rax, %r14               # the records
    movl 24(%rsp), %eax
    andl $EVENT_DATA, %eax
    shlq $28, %rax
    orq %rax, %r14               # the DATA bit
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_WHERE, %edi
    syscall
    movzbl %al, %eax
    shlq $8, %rax
    orq %rax, %r14               # the CPU it resumed on
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_DONE, %edi
    movq %r13, %rsi
    syscall
    addq $80, %rsp
    ret

# Wait until the other process is parked on an idle CPU, then ShmNotify DATA
# on r15. ORs the CPU it notified from into r14.
.Lsmp_notify_parked_peer:
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_PEER_PARKED, %edi
    movq %r13, %rsi
    syscall
    testq %rax, %rax
    jz .Lsmp_notify_parked_peer
    movl $SYS_SHM_NOTIFY, %eax
    movq %r15, %rdi
    movl $EVENT_DATA, %esi
    syscall
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_WHERE, %edi
    syscall
    movzbl %al, %eax
    shlq $16, %rax
    orq %rax, %r14
    ret

# Two CLOCK_MONOTONIC reads (RSI 0), or one CLOCK_REALTIME (RSI 1), each
# reported. The timespec is the 16 bytes at rbx. Each read calls
# .Lsmp_clock_read, and that call pushes its return address under the
# buffer: a write through %rsp would store tv_sec over the return address
# and ret would fetch it.
.Lsmp_clock:
    subq $16, %rsp
    movq %rsp, %rbx
    testq %r13, %r13
    jnz .Lsmp_clock_real
    movl $CLOCK_MONOTONIC, %edi
    call .Lsmp_clock_read
    testq %rax, %rax
    jnz .Lsmp_clock_bad
    movl $CLOCK_MONOTONIC, %edi
    call .Lsmp_clock_read
    testq %rax, %rax
    jnz .Lsmp_clock_bad
    jmp .Lsmp_clock_ok
.Lsmp_clock_real:
    movl $CLOCK_REALTIME, %edi
    call .Lsmp_clock_read
    testq %rax, %rax
    jnz .Lsmp_clock_bad
.Lsmp_clock_ok:
    addq $16, %rsp
    xorl %r14d, %r14d
    jmp .Lsmp_user_exit
.Lsmp_clock_bad:
    addq $16, %rsp
    movl $1, %r14d
    jmp .Lsmp_user_exit

# One read of clock %edi into the timespec at %rbx, reported with
# OP_CLOCK. Returns 0, or the clock_gettime error. rbx is callee-saved
# across syscall, so the buffer pointer survives the read.
.Lsmp_clock_read:
    movl $SYS_CLOCK_GETTIME, %eax
    movq %rbx, %rsi
    syscall
    testq %rax, %rax
    jnz .Lsmp_clock_read_ret
    movq 0(%rbx), %rsi
    movq 8(%rbx), %rdx
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_CLOCK, %edi
    syscall
    xorl %eax, %eax
.Lsmp_clock_read_ret:
    ret

# Four Lstats of /tmp/smp-fs, then four Reads of it opened, its Close, then
# OP_FS_HOLDS on the BSP. The Lstats come first: the forwarded Open's walk
# on the BSP may index /tmp, and the Lstats must walk it unindexed.
# The path lives in this image: call/pop, so the copy stays position-independent.
.Lsmp_fs:
    call .Lsmp_fs_path
    .ascii "/tmp/smp-fs"
    .byte 0
.Lsmp_fs_path:
    popq %r15
    movl $FS_N, %r13d
.Lsmp_fs_lstat:
    subq $128, %rsp
    movl $SYS_LSTAT, %eax
    movq %r15, %rdi
    movl $11, %esi
    movq %rsp, %rdx
    syscall
    addq $128, %rsp
    testq %rax, %rax
    js .Lsmp_fs_bad
    decq %r13
    jnz .Lsmp_fs_lstat
    movl $SYS_OPEN, %eax
    movq %r15, %rdi
    movl $11, %esi
    xorl %edx, %edx
    xorl %r10d, %r10d
    syscall
    testq %rax, %rax
    js .Lsmp_fs_bad
    movq %rax, %r12
    movl $FS_N, %r13d
.Lsmp_fs_read:
    subq $16, %rsp
    movl $SYS_READ, %eax
    movl %r12d, %edi
    movq %rsp, %rsi
    movl $16, %edx
    syscall
    addq $16, %rsp
    testq %rax, %rax
    js .Lsmp_fs_bad
    decq %r13
    jnz .Lsmp_fs_read
    movl $SYS_CLOSE, %eax
    movl %r12d, %edi
    syscall
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    movl $SYS_SMP_USER, %eax
    movl $OP_FS_HOLDS, %edi
    syscall
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    xorl %r14d, %r14d
    jmp .Lsmp_user_exit
.Lsmp_fs_bad:
    movl $1, %r14d
    jmp .Lsmp_user_exit

.global smp_user_stub_end
smp_user_stub_end:
