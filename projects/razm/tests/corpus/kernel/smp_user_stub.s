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
# SmpUser). A read of zero (EOF) is success. Then it opens /dev/null
# read-only, Reads it four times, Fstats it and Writes 16 bytes to it, and
# opens it write-only and Writes 16 bytes again; exit closes both. Exits 0
# when every call succeeded, every read of /dev/null returned 0 and both
# writes returned 16: a null fd drops a write whatever its open flags.
# Between the two it opens the shipped file /etc/smp-fs, seeks to its end and
# back to its start, reads its flags with fcntl, Reads it, Closes it, and
# asks for its working directory; each must succeed.
#
# MODE_POOL_READ: Lstats /home/smp-fs and then /home/smp-no, which is not
# there, four times each, opens the first, and Reads four bytes of it and
# Fstats it four times. It FirstLinks the missing /home/smp-ln and
# /home/smp-mv four times each, for no link, and opens, Reads and Closes the
# first file four times more. Then it is done (OP_DONE as role 0) and waits
# for the writer. Its next Read must return 9 bytes, what the writer
# appended, and its next Fstat a size of 25. It opens, Reads and Closes the
# file twice more, and FirstLink must find a link of two bytes at each of the
# two names. It Closes the first fd and exits 0, or 1 at the first call that
# did otherwise.
#
# MODE_POOL_WRITE: waits for the reader, appends 9 bytes to /home/smp-fs,
# closes it, makes a link at /home/smp-ln and renames another to
# /home/smp-mv, and is done (role 1). Exits 0 when the calls succeeded.
#
# MODE_DISPLAY: the display session's pointer path once each: FbEpoch,
# InputPoll, InputRead into a buffer on the stack and FbPresent of one
# pixel. The stub holds no DISPLAY or INPUT capability, so the last three
# answer Perm: only where each ran is under test. Exits 0.
#
# The four modes of the two-AP test (smp_user.ritz queues_local). RSI is
# the role, 0 or 1, and the two roles run on different APs. Each exits 0, or
# 1 at the first call or byte that was not as it should be.
#
# MODE_ECHO: role 0 writes a byte to fd 1 and reads it back from fd 0,
# ECHO_ROUNDS times. Role 1 reads fd 0 and writes each byte to fd 1. Each
# waits for the other every round.
#
# MODE_STREAM: role 0 writes STREAM_BYTES to fd 1 in chunks no power of two
# long, each byte a function of its offset. Role 1 reads fd 0, checks every
# byte, and must then read end of file.
#
# MODE_CHANNEL: FIRST_HANDLE is one endpoint of a channel. Role 0 sends a
# numbered message and polls for its reply, ROUNDS times; role 1 answers.
#
# MODE_SHM: makes an shm object of its own, maps it and writes to it. Then
# it maps FIRST_HANDLE, a page both roles hold, and they take turns to
# raise its first word, ROUNDS times each.
#
# syscall_entry.s restores the callee-saved registers, so rbx, rbp and
# r12-r15 survive every syscall.

.equ SYS_READ,            0x101
.equ SYS_WRITE,           0x102
.equ SYS_OPEN,            0x103
.equ SYS_CLOSE,           0x104
.equ SYS_EXIT,            0x201
.equ SYS_FSTAT,           0x106
.equ SYS_LSEEK,           0x107
.equ SYS_GETCWD,          0x117
.equ SYS_FCNTL,           0x121
.equ SYS_RENAME,          0x10C
.equ SYS_SYMLINK,         0x119
.equ SYS_LSTAT,           0x11B
.equ SYS_FIRST_LINK,      0x125
.equ SYS_CLOCK_GETTIME,   0x502
.equ SYS_IPC_SEND,        0x301
.equ SYS_IPC_RECV,        0x302
.equ SYS_FB_EPOCH,        0x703
.equ SYS_FB_PRESENT,      0x707
.equ SYS_INPUT_POLL,      0x806
.equ SYS_INPUT_READ,      0x807
.equ SYS_SHM_MAP,         0xA01
.equ SYS_SHM_CREATE,      0xA04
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
.equ MODE_POOL_READ,      8
.equ MODE_POOL_WRITE,     9
.equ MODE_DISPLAY,        10
.equ MODE_ECHO,           11
.equ MODE_STREAM,         12
.equ MODE_CHANNEL,        13
.equ MODE_SHM,            14
.equ ECHO_ROUNDS,         2000
.equ ROUNDS,              2000
.equ STREAM_CHUNK,        3001
.equ STREAM_BYTES,        STREAM_CHUNK * 350
.equ PAGE,                4096
.equ FIRST_HANDLE,        1 << 32     # index 0, generation 1: a fresh table's first
.equ MSG_LEN,             12          # a Message's header.payload_len
.equ MSG_PAYLOAD,         16
.equ NUMBER_LEN,          4
.equ E_AGAIN,             -11
.equ FS_N,                4
.equ FS_PATH_LEN,         11
.equ NULL_PATH_LEN,       9
.equ NULL_WRITE,          16
.equ O_WRONLY,            1
.equ SEEK_SET,            0
.equ SEEK_END,            2
.equ F_GETFL,             3
.equ POOL_PATH_LEN,       12
.equ POOL_READ,           4
.equ POOL_APPEND,         9
.equ POOL_SIZE_AFTER,     25
.equ POOL_LINK_TARGET,    2
.equ STAT_BYTES,          128
.equ STAT_SIZE,           8
.equ E_NOENT,             -2
.equ O_APPEND_WRITE,      0x401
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
    cmpq $MODE_POOL_READ, %r12
    je .Lsmp_pool_read
    cmpq $MODE_POOL_WRITE, %r12
    je .Lsmp_pool_write
    cmpq $MODE_DISPLAY, %r12
    je .Lsmp_display
    cmpq $MODE_ECHO, %r12
    je .Lsmp_echo
    cmpq $MODE_STREAM, %r12
    je .Lsmp_stream
    cmpq $MODE_CHANNEL, %r12
    je .Lsmp_channel
    cmpq $MODE_SHM, %r12
    je .Lsmp_shm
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

# FbEpoch, InputPoll, InputRead into the 16 bytes at rsp, and FbPresent of
# the pixel at (0, 0). Their answers are not looked at.
.Lsmp_display:
    subq $16, %rsp
    movl $SYS_FB_EPOCH, %eax
    syscall
    movl $SYS_INPUT_POLL, %eax
    syscall
    movl $SYS_INPUT_READ, %eax
    movq %rsp, %rdi
    syscall
    movl $SYS_FB_PRESENT, %eax
    xorl %edi, %edi
    xorl %esi, %esi
    movl $1, %edx
    movl $1, %r10d
    syscall
    addq $16, %rsp
    xorl %r14d, %r14d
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
    call .Lsmp_image_path
    .ascii "/etc/smp-fs"
.Lsmp_image_path:
    popq %rdi
    movl $SYS_OPEN, %eax
    movl $FS_PATH_LEN, %esi
    xorl %edx, %edx
    xorl %r10d, %r10d
    syscall
    testq %rax, %rax
    js .Lsmp_fs_bad
    movq %rax, %r12
    movl $SYS_LSEEK, %eax
    movl %r12d, %edi
    xorl %esi, %esi
    movl $SEEK_END, %edx
    syscall
    testq %rax, %rax
    jle .Lsmp_fs_bad
    movl $SYS_LSEEK, %eax
    movl %r12d, %edi
    xorl %esi, %esi
    movl $SEEK_SET, %edx
    syscall
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    movl $SYS_FCNTL, %eax
    movl %r12d, %edi
    movl $F_GETFL, %esi
    syscall
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    subq $16, %rsp
    movl $SYS_READ, %eax
    movl %r12d, %edi
    movq %rsp, %rsi
    movl $16, %edx
    syscall
    addq $16, %rsp
    testq %rax, %rax
    jle .Lsmp_fs_bad
    movl $SYS_CLOSE, %eax
    movl %r12d, %edi
    syscall
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    subq $16, %rsp
    movl $SYS_GETCWD, %eax
    movq %rsp, %rdi
    movl $16, %esi
    syscall
    addq $16, %rsp
    testq %rax, %rax
    jle .Lsmp_fs_bad
    call .Lsmp_null_path
    .ascii "/dev/null"
    .byte 0
.Lsmp_null_path:
    popq %r15
    movl $SYS_OPEN, %eax
    movq %r15, %rdi
    movl $NULL_PATH_LEN, %esi
    xorl %edx, %edx
    xorl %r10d, %r10d
    syscall
    testq %rax, %rax
    js .Lsmp_fs_bad
    movq %rax, %r12
    movl $FS_N, %r13d
.Lsmp_null_read:
    subq $16, %rsp
    movl $SYS_READ, %eax
    movl %r12d, %edi
    movq %rsp, %rsi
    movl $16, %edx
    syscall
    addq $16, %rsp
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    decq %r13
    jnz .Lsmp_null_read
    subq $STAT_BYTES, %rsp
    movl $SYS_FSTAT, %eax
    movl %r12d, %edi
    movq %rsp, %rsi
    syscall
    addq $STAT_BYTES, %rsp
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    movl %r12d, %edi
    call .Lsmp_null_write
    movl $SYS_OPEN, %eax
    movq %r15, %rdi
    movl $NULL_PATH_LEN, %esi
    movl $O_WRONLY, %edx
    xorl %r10d, %r10d
    syscall
    testq %rax, %rax
    js .Lsmp_fs_bad
    movl %eax, %edi
    call .Lsmp_null_write
    xorl %r14d, %r14d
    jmp .Lsmp_user_exit
# Write NULL_WRITE bytes to fd EDI; to .Lsmp_fs_bad unless all are taken.
.Lsmp_null_write:
    subq $NULL_WRITE, %rsp
    movl $SYS_WRITE, %eax
    movq %rsp, %rsi
    movl $NULL_WRITE, %edx
    syscall
    addq $NULL_WRITE, %rsp
    cmpq $NULL_WRITE, %rax
    jne .Lsmp_null_write_bad
    ret
.Lsmp_null_write_bad:
    addq $8, %rsp
    jmp .Lsmp_fs_bad
.Lsmp_fs_bad:
    movl $1, %r14d
    jmp .Lsmp_user_exit

# The reader of the pool test: r15 the path, r12 the fd, rbp a Stat's room.
.Lsmp_pool_read:
    subq $STAT_BYTES, %rsp
    movq %rsp, %rbp
    call .Lsmp_pool_missing
    .ascii "/home/smp-no"
.Lsmp_pool_missing:
    popq %r15
    movl $FS_N, %r13d
.Lsmp_pool_probe:
    call .Lsmp_pool_lstat
    cmpq $E_NOENT, %rax
    jne .Lsmp_fs_bad
    decq %r13
    jnz .Lsmp_pool_probe
    call .Lsmp_pool_path
    movl $FS_N, %r13d
.Lsmp_pool_stat:
    call .Lsmp_pool_lstat
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    decq %r13
    jnz .Lsmp_pool_stat
    xorl %edx, %edx
    call .Lsmp_pool_open
    testq %rax, %rax
    js .Lsmp_fs_bad
    movq %rax, %r12
    movl $FS_N, %r13d
.Lsmp_pool_four:
    movl $POOL_READ, %edx
    call .Lsmp_pool_read_fd
    cmpq $POOL_READ, %rax
    jne .Lsmp_fs_bad
    call .Lsmp_pool_fstat
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    decq %r13
    jnz .Lsmp_pool_four
    movl $FS_N, %r13d
.Lsmp_pool_again:
    call .Lsmp_pool_reopen
    decq %r13
    jnz .Lsmp_pool_again
    movl $FS_N, %r13d
.Lsmp_pool_no_link:
    xorl %ebx, %ebx              # what each FirstLink must answer
    call .Lsmp_pool_first_links
    decq %r13
    jnz .Lsmp_pool_no_link
    xorl %r13d, %r13d            # role 0
    call .Lsmp_pool_done
    call .Lsmp_pool_wait_peer
    movl $STAT_BYTES, %edx
    call .Lsmp_pool_read_fd
    cmpq $POOL_APPEND, %rax
    jne .Lsmp_fs_bad
    call .Lsmp_pool_fstat
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    cmpq $POOL_SIZE_AFTER, STAT_SIZE(%rbp)
    jne .Lsmp_fs_bad
    call .Lsmp_pool_reopen
    call .Lsmp_pool_reopen
    movabsq $((POOL_PATH_LEN << 32) | POOL_LINK_TARGET), %rbx
    call .Lsmp_pool_first_links
    call .Lsmp_pool_close
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    xorl %r14d, %r14d
    jmp .Lsmp_user_exit

# The writer. Its turn ends whatever its calls did, or the reader would wait
# for good.
.Lsmp_pool_write:
    movl $1, %r13d               # role 1
    movl $1, %r14d               # the exit status until the append is made
    call .Lsmp_pool_wait_peer
    call .Lsmp_pool_path
    movl $O_APPEND_WRITE, %edx
    call .Lsmp_pool_open
    testq %rax, %rax
    js .Lsmp_pool_written
    movq %rax, %r12
    movl $SYS_WRITE, %eax
    movl %r12d, %edi
    movq %r15, %rsi              # any bytes: the path's own
    movl $POOL_APPEND, %edx
    syscall
    cmpq $POOL_APPEND, %rax
    jne .Lsmp_pool_written
    call .Lsmp_pool_close
    testq %rax, %rax
    jnz .Lsmp_pool_written
    call .Lsmp_pool_ln
    call .Lsmp_pool_symlink
    testq %rax, %rax
    jnz .Lsmp_pool_written
    call .Lsmp_pool_tm
    call .Lsmp_pool_symlink
    testq %rax, %rax
    jnz .Lsmp_pool_written
    movq %r15, %rdi
    movl $POOL_PATH_LEN, %esi
    call .Lsmp_pool_mv
    movl $SYS_RENAME, %eax
    movq %r15, %rdx
    movl $POOL_PATH_LEN, %r10d
    syscall
    testq %rax, %rax
    jnz .Lsmp_pool_written
    xorl %r14d, %r14d
.Lsmp_pool_written:
    call .Lsmp_pool_done
    jmp .Lsmp_user_exit

.Lsmp_pool_reopen:               # open, read and close the file; r12 is kept
    pushq %r12
    call .Lsmp_pool_path
    xorl %edx, %edx
    call .Lsmp_pool_open
    testq %rax, %rax
    js .Lsmp_fs_bad
    movq %rax, %r12
    movl $POOL_READ, %edx
    call .Lsmp_pool_read_fd
    cmpq $POOL_READ, %rax
    jne .Lsmp_fs_bad
    call .Lsmp_pool_close
    testq %rax, %rax
    jnz .Lsmp_fs_bad
    popq %r12
    ret

.Lsmp_pool_path:                 # r15: the file's path
    call .Lsmp_pool_path_after
    .ascii "/home/smp-fs"
.Lsmp_pool_path_after:
    popq %r15
    ret

.Lsmp_pool_ln:                   # r15: the name a link is made at
    call .Lsmp_pool_ln_after
    .ascii "/home/smp-ln"
.Lsmp_pool_ln_after:
    popq %r15
    ret

.Lsmp_pool_mv:                   # r15: the name a link is renamed to
    call .Lsmp_pool_mv_after
    .ascii "/home/smp-mv"
.Lsmp_pool_mv_after:
    popq %r15
    ret

.Lsmp_pool_tm:                   # r15: the name that link is made at
    call .Lsmp_pool_tm_after
    .ascii "/home/smp-tm"
.Lsmp_pool_tm_after:
    popq %r15
    ret

.Lsmp_pool_first_links:          # FirstLink of both names must answer rbx
    call .Lsmp_pool_ln
    call .Lsmp_pool_first_link
    call .Lsmp_pool_mv
.Lsmp_pool_first_link:           # FirstLink of r15 must; its target at rbp
    movl $SYS_FIRST_LINK, %eax
    movq %r15, %rdi
    movl $POOL_PATH_LEN, %esi
    movq %rbp, %rdx
    movl $STAT_BYTES, %r10d
    syscall
    cmpq %rbx, %rax
    jne .Lsmp_fs_bad
    ret

.Lsmp_pool_symlink:              # a link at r15 to the first two bytes of it
    movl $SYS_SYMLINK, %eax
    movq %r15, %rdi
    movl $POOL_LINK_TARGET, %esi
    movq %r15, %rdx
    movl $POOL_PATH_LEN, %r10d
    syscall
    ret

.Lsmp_pool_lstat:                # the path at r15, into rbp
    movl $SYS_LSTAT, %eax
    movq %r15, %rdi
    movl $POOL_PATH_LEN, %esi
    movq %rbp, %rdx
    syscall
    ret

.Lsmp_pool_open:                 # the path at r15, flags in edx
    movl $SYS_OPEN, %eax
    movq %r15, %rdi
    movl $POOL_PATH_LEN, %esi
    xorl %r10d, %r10d
    syscall
    ret

.Lsmp_pool_read_fd:              # edx bytes of fd r12, into rbp
    movl $SYS_READ, %eax
    movl %r12d, %edi
    movq %rbp, %rsi
    syscall
    ret

.Lsmp_pool_fstat:                # fd r12, into rbp
    movl $SYS_FSTAT, %eax
    movl %r12d, %edi
    movq %rbp, %rsi
    syscall
    ret

.Lsmp_pool_close:                # fd r12
    movl $SYS_CLOSE, %eax
    movl %r12d, %edi
    syscall
    ret

.Lsmp_pool_done:                 # role r13 has had its turn
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_DONE, %edi
    movq %r13, %rsi
    syscall
    ret

.Lsmp_pool_wait_peer:            # until the other role has had its turn
    movl $SYS_SMP_USER_LOCAL, %eax
    movl $OP_PEER_DONE, %edi
    movq %r13, %rsi
    syscall
    testq %rax, %rax
    jz .Lsmp_pool_wait_peer
    ret

# The two-AP modes: rbp is a page of buffer on the stack, r14 the exit
# status, ebx the round.
.Lsmp_echo:
    call .Lsmp_queue_begin
    movl $ECHO_ROUNDS, %ebx
    testq %r13, %r13
    jnz .Lsmp_echo_back
.Lsmp_echo_ask:
    movb %bl, (%rbp)
    movl $1, %edx
    call .Lsmp_put
    cmpq $1, %rax
    jne .Lsmp_user_exit
    movb $0, (%rbp)
    movl $1, %edx
    call .Lsmp_get
    cmpq $1, %rax
    jne .Lsmp_user_exit
    cmpb %bl, (%rbp)
    jne .Lsmp_user_exit
    decl %ebx
    jnz .Lsmp_echo_ask
    jmp .Lsmp_queue_good
.Lsmp_echo_back:
    movl $1, %edx
    call .Lsmp_get
    cmpq $1, %rax
    jne .Lsmp_user_exit
    movl $1, %edx
    call .Lsmp_put
    cmpq $1, %rax
    jne .Lsmp_user_exit
    decl %ebx
    jnz .Lsmp_echo_back
    jmp .Lsmp_queue_good

.Lsmp_stream:                    # r15: the offset of the next byte
    call .Lsmp_queue_begin
    xorl %r15d, %r15d
    testq %r13, %r13
    jnz .Lsmp_stream_read
.Lsmp_stream_write:
    xorl %ebx, %ebx
.Lsmp_stream_fill:
    leaq (%r15, %rbx), %rdx
    call .Lsmp_stream_byte
    movb %al, (%rbp, %rbx)
    incq %rbx
    cmpq $STREAM_CHUNK, %rbx
    jb .Lsmp_stream_fill
    movl $STREAM_CHUNK, %edx
    call .Lsmp_put
    cmpq $STREAM_CHUNK, %rax
    jne .Lsmp_user_exit
    addq %rax, %r15
    cmpq $STREAM_BYTES, %r15
    jb .Lsmp_stream_write
    jmp .Lsmp_queue_good
.Lsmp_stream_read:
    movl $PAGE, %edx
    call .Lsmp_get
    testq %rax, %rax
    js .Lsmp_user_exit
    jz .Lsmp_stream_end
    movq %rax, %r12
    xorl %ebx, %ebx
.Lsmp_stream_check:
    leaq (%r15, %rbx), %rdx
    call .Lsmp_stream_byte
    cmpb %al, (%rbp, %rbx)
    jne .Lsmp_user_exit
    incq %rbx
    cmpq %r12, %rbx
    jb .Lsmp_stream_check
    addq %r12, %r15
    jmp .Lsmp_stream_read
.Lsmp_stream_end:
    cmpq $STREAM_BYTES, %r15
    jne .Lsmp_user_exit
    jmp .Lsmp_queue_good

.Lsmp_stream_byte:               # al: the byte at offset rdx
    movq %rdx, %rax
    shrq $8, %rdx
    xorq %rdx, %rax
    shrq $8, %rdx
    xorq %rdx, %rax
    ret

.Lsmp_channel:
    call .Lsmp_queue_begin
    movl $ROUNDS, %ebx
    testq %r13, %r13
    jnz .Lsmp_channel_answer
.Lsmp_channel_ask:
    movl %ebx, MSG_PAYLOAD(%rbp)
    movl $NUMBER_LEN, MSG_LEN(%rbp)
    call .Lsmp_channel_send
    testq %rax, %rax
    jnz .Lsmp_user_exit
    movl $0, MSG_PAYLOAD(%rbp)
    call .Lsmp_channel_recv
    cmpq $NUMBER_LEN, %rax
    jne .Lsmp_user_exit
    cmpl %ebx, MSG_PAYLOAD(%rbp)
    jne .Lsmp_user_exit
    decl %ebx
    jnz .Lsmp_channel_ask
    jmp .Lsmp_queue_good
.Lsmp_channel_answer:
    call .Lsmp_channel_recv
    cmpq $NUMBER_LEN, %rax
    jne .Lsmp_user_exit
    call .Lsmp_channel_send
    testq %rax, %rax
    jnz .Lsmp_user_exit
    decl %ebx
    jnz .Lsmp_channel_answer
    jmp .Lsmp_queue_good

.Lsmp_channel_send:
    movl $SYS_IPC_SEND, %eax
    movabsq $FIRST_HANDLE, %rdi
    movq %rbp, %rsi
    syscall
    ret

.Lsmp_channel_recv:              # the payload's length, or an error
    movl $SYS_IPC_RECV, %eax
    movabsq $FIRST_HANDLE, %rdi
    movq %rbp, %rsi
    xorl %edx, %edx
    syscall
    cmpq $E_AGAIN, %rax
    je .Lsmp_channel_recv
    ret

.Lsmp_shm:
    call .Lsmp_queue_begin
    movl $SYS_SHM_CREATE, %eax
    movl $PAGE, %edi
    syscall
    testq %rax, %rax
    jle .Lsmp_user_exit
    movq %rax, %rdi
    call .Lsmp_shm_map
    testq %rax, %rax
    jle .Lsmp_user_exit
    movl $PAGE, (%rax)
    cmpl $PAGE, (%rax)
    jne .Lsmp_user_exit
    movabsq $FIRST_HANDLE, %rdi
    call .Lsmp_shm_map
    testq %rax, %rax
    jle .Lsmp_user_exit
    movl %r13d, %ebx             # role 0 raises even words, role 1 odd ones
.Lsmp_shm_wait:
    pause
    cmpl %ebx, (%rax)
    jne .Lsmp_shm_wait
    incl (%rax)
    addl $2, %ebx
    cmpl $2 * ROUNDS, %ebx
    jb .Lsmp_shm_wait
    jmp .Lsmp_queue_good

.Lsmp_shm_map:                   # handle rdi, a page of it
    movl $SYS_SHM_MAP, %eax
    movl $PAGE, %esi
    syscall
    ret

.Lsmp_queue_begin:               # the buffer, and exit status 1 until all is well
    popq %rax
    subq $PAGE, %rsp
    movq %rsp, %rbp
    movl $1, %r14d
    pushq %rax
    ret

.Lsmp_queue_good:
    xorl %r14d, %r14d
    jmp .Lsmp_user_exit

.Lsmp_put:                       # edx bytes of the buffer to fd 1
    movl $SYS_WRITE, %eax
    movl $1, %edi
    movq %rbp, %rsi
    syscall
    ret

.Lsmp_get:                       # up to edx bytes of fd 0 into the buffer
    movl $SYS_READ, %eax
    xorl %edi, %edi
    movq %rbp, %rsi
    syscall
    ret

.global smp_user_stub_end
smp_user_stub_end:
