/* gdbtest: the ptrace calls gdb makes, one check per line, the traps a
 * debugger relies on (int3 and the trap flag, traced and untraced) and the
 * /proc/PID files gdb reads: mem, auxv, stat, maps and task.
 *
 * No libc: every call is a raw syscall, so the requests, statuses and
 * structs are exactly the kernel's. Each check prints "gt: <name> ok" or
 * "gt: <name> FAIL <detail>"; the last line is "gt: done <passed>/<checks>"
 * and the exit status is 0 only when all pass. Every check passes on Linux
 * first (run it there as root, as lx does, since a check drops to a user):
 * lx must give the same answers.
 *
 * gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 \
 *     -fno-stack-protector -ffreestanding -Wall -Wextra -s -o gdbtest gdbtest.c
 */

typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;
typedef unsigned char u8;

#define SYS_read 0
#define SYS_write 1
#define SYS_open 2
#define SYS_close 3
#define SYS_mmap 9
#define SYS_mprotect 10
#define SYS_pread64 17
#define SYS_pwrite64 18
#define SYS_getpid 39
#define SYS_fork 57
#define SYS_wait4 61
#define SYS_kill 62
#define SYS_ptrace 101
#define SYS_getuid 102
#define SYS_getppid 110
#define SYS_setresuid 117
#define SYS_setresgid 119
#define SYS_getdents64 217
#define SYS_exit_group 231

#define PTRACE_TRACEME 0
#define PTRACE_PEEKTEXT 1
#define PTRACE_PEEKDATA 2
#define PTRACE_PEEKUSER 3
#define PTRACE_POKETEXT 4
#define PTRACE_POKEDATA 5
#define PTRACE_POKEUSER 6
#define PTRACE_CONT 7
#define PTRACE_SINGLESTEP 9
#define PTRACE_GETREGS 12
#define PTRACE_SETREGS 13
#define PTRACE_GETFPREGS 14
#define PTRACE_SETFPREGS 15
#define PTRACE_SYSCALL 24
#define PTRACE_SETOPTIONS 0x4200
#define PTRACE_GETSIGINFO 0x4202
#define PTRACE_GETREGSET 0x4204
#define PTRACE_SETREGSET 0x4205

#define O_TRACESYSGOOD 0x1
#define NT_PRSTATUS 1
#define NT_PRFPREG 2
#define NT_X86_XSTATE 0x202

#define SIGTRAP 5
#define SIGKILL 9
#define SIGSEGV 11
#define SIGSTOP 19
#define SI_KERNEL 0x80
#define TRAP_BRKPT 1
#define TRAP_TRACE 2
#define SEGV_MAPERR 1
#define EIO 5
#define EACCES 13
#define EINVAL 22
#define TF 0x100

#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_PRIVATE 2
#define MAP_ANONYMOUS 0x20

#define O_RDONLY 0
#define O_RDWR 2
#define O_DIRECTORY 0x10000
#define DT_DIR 4

#define AT_NULL 0
#define AT_PAGESZ 6
#define AT_ENTRY 9

static i64 sys6(i64 n, i64 a, i64 b, i64 c, i64 d, i64 e, i64 f) {
    i64 ret;
    register i64 r10 __asm__("r10") = d;
    register i64 r8 __asm__("r8") = e;
    register i64 r9 __asm__("r9") = f;
    __asm__ __volatile__("syscall"
                         : "=a"(ret)
                         : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
                         : "rcx", "r11", "memory");
    return ret;
}
#define sys0(n) sys6(n, 0, 0, 0, 0, 0, 0)
#define sys1(n, a) sys6(n, (i64)(a), 0, 0, 0, 0, 0)
#define sys2(n, a, b) sys6(n, (i64)(a), (i64)(b), 0, 0, 0, 0)
#define sys3(n, a, b, c) sys6(n, (i64)(a), (i64)(b), (i64)(c), 0, 0, 0)
#define sys4(n, a, b, c, d) sys6(n, (i64)(a), (i64)(b), (i64)(c), (i64)(d), 0, 0)

static i64 ptrace(i64 req, i64 pid, u64 addr, u64 data) {
    return sys4(SYS_ptrace, req, pid, addr, data);
}

static i64 len_of(const char *s) {
    i64 n = 0;
    while (s[n]) n++;
    return n;
}

static void say(const char *s) { sys3(SYS_write, 1, s, len_of(s)); }

static void say_num(i64 v) {
    char buf[24];
    int i = 23;
    int neg = v < 0;
    u64 u = neg ? (u64)(-v) : (u64)v;
    buf[i] = 0;
    do {
        buf[--i] = (char)('0' + u % 10);
        u /= 10;
    } while (u);
    if (neg) buf[--i] = '-';
    say(buf + i);
}

static void say_hex(u64 v) {
    char buf[20];
    int i = 19;
    buf[i] = 0;
    do {
        buf[--i] = "0123456789abcdef"[v & 15];
        v >>= 4;
    } while (v);
    buf[--i] = 'x';
    buf[--i] = '0';
    say(buf + i);
}

static int checks;
static int passed;

/* A check: "ok", or "FAIL" with the value it saw. */
static void check(const char *name, int good, const char *what, i64 got) {
    checks++;
    say("gt: ");
    say(name);
    if (good) {
        passed++;
        say(" ok\n");
        return;
    }
    say(" FAIL ");
    say(what);
    say(" ");
    say_hex((u64)got);
    say("\n");
}

static __attribute__((noreturn)) void die(int code) {
    for (;;) sys1(SYS_exit_group, code);
}

static i64 wait_for(i64 pid, int *status) {
    *status = 0;
    return sys4(SYS_wait4, pid, status, 0, 0);
}

static int stopped_with(int status) { return (status & 0xff) == 0x7f ? (status >> 8) & 0xffff : -1; }
static int killed_by(int status) { return (status & 0x7f) != 0 && (status & 0xff) != 0x7f ? status & 0x7f : -1; }

struct user_regs {
    u64 r15, r14, r13, r12, rbp, rbx, r11, r10, r9, r8, rax, rcx, rdx, rsi, rdi, orig_rax, rip, cs,
        eflags, rsp, ss, fs_base, gs_base, ds, es, fs, gs;
};

/* struct user's offsets PEEKUSER and POKEUSER take. */
#define USER_ORIG_RAX (15 * 8)
#define USER_FS_BASE (21 * 8)

struct siginfo {
    int signo, errno_, code, pad;
    u64 addr;
    u8 rest[96];
};

struct iov {
    void *base;
    u64 len;
};

/* fxsave's image, which GETFPREGS gives: the control word at 0, MXCSR at
 * 24, xmm0 at 160. */
#define FX_BYTES 512
#define FX_MXCSR 24
#define FX_XMM0 160
/* The xsave header after it, and where Linux puts XCR0 in the image's
 * software-reserved bytes. */
#define XSAVE_BV 512
#define XSAVE_XCR0 464
#define XSAVE_MIN 576

static u32 u32_at(const u8 *p, int at) { return *(const u32 *)(p + at); }
static u64 u64_at(const u8 *p, int at) { return *(const u64 *)(p + at); }

/* A child that runs `body` once its parent traces it and has seen it
 * stop: the pid, or a failed check. */
static i64 traced_child(void (*body)(void)) {
    i64 pid = sys0(SYS_fork);
    if (pid == 0) {
        if (ptrace(PTRACE_TRACEME, 0, 0, 0) != 0) die(90);
        sys2(SYS_kill, sys0(SYS_getpid), SIGSTOP);
        body();
        die(91);
    }
    int status;
    if (pid < 0 || wait_for(pid, &status) != pid || stopped_with(status) != SIGSTOP) {
        check("child stops", 0, "status", status);
        return -1;
    }
    return pid;
}

static void reap_killed(i64 pid) {
    int status;
    sys2(SYS_kill, pid, SIGKILL);
    wait_for(pid, &status);
}

/* An untraced int3 ends the task with SIGTRAP, as does a step it sets
 * itself; its parent goes on. */
static void untraced_int3(void) { __asm__ __volatile__("int3"); }

static void untraced_trap_flag(void) {
    __asm__ __volatile__("pushf\n orq $0x100, (%rsp)\n popf\n nop\n nop");
}

static void test_untraced(void) {
    int status;
    i64 pid = sys0(SYS_fork);
    if (pid == 0) {
        untraced_int3();
        die(1);
    }
    wait_for(pid, &status);
    check("untraced int3 is SIGTRAP", killed_by(status) == SIGTRAP, "status", status);
    pid = sys0(SYS_fork);
    if (pid == 0) {
        untraced_trap_flag();
        die(1);
    }
    wait_for(pid, &status);
    check("untraced trap flag is SIGTRAP", killed_by(status) == SIGTRAP, "status", status);
}

/* gdb's breakpoint: an int3 written over the first byte of a function. */
static volatile u64 poke_me;

__attribute__((noinline)) static int bp_target(void) {
    __asm__ __volatile__("");
    return 21;
}

static void bp_body(void) { die(bp_target() + (int)poke_me); }

static void test_breakpoint(void) {
    i64 pid = traced_child(bp_body);
    if (pid < 0) return;
    u64 at = (u64)bp_target;
    u64 word = 0;
    i64 rc = ptrace(PTRACE_PEEKTEXT, pid, at, (u64)&word);
    check("peektext", rc == 0 && word == *(const u64 *)at, "word", (i64)word);
    u64 trap = (word & ~0xffUL) | 0xcc;
    check("poketext", ptrace(PTRACE_POKETEXT, pid, at, trap) == 0, "rc", 0);
    u64 now = 0;
    ptrace(PTRACE_PEEKTEXT, pid, at, (u64)&now);
    check("poketext reads back", now == trap, "word", (i64)now);
    check("the tracer's text is its own", *(const u8 *)at != 0xcc, "byte", *(const u8 *)at);
    check("pokedata", ptrace(PTRACE_POKEDATA, pid, (u64)&poke_me, 20) == 0, "rc", 0);
    check("poke nowhere", ptrace(PTRACE_POKEDATA, pid, 8, 1) == -EIO, "rc", 0);
    check("peek nowhere", ptrace(PTRACE_PEEKTEXT, pid, 8, (u64)&now) == -EIO, "rc", 0);
    int status;
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    check("breakpoint stops", stopped_with(status) == SIGTRAP, "status", status);
    struct siginfo si;
    ptrace(PTRACE_GETSIGINFO, pid, 0, (u64)&si);
    check("breakpoint si_code", si.signo == SIGTRAP && si.code == SI_KERNEL, "code", si.code);
    struct user_regs regs;
    ptrace(PTRACE_GETREGS, pid, 0, (u64)&regs);
    check("breakpoint rip", regs.rip == at + 1, "rip", (i64)regs.rip);
    ptrace(PTRACE_POKETEXT, pid, at, word);
    regs.rip = at;
    check("setregs", ptrace(PTRACE_SETREGS, pid, 0, (u64)&regs) == 0, "rc", 0);
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    check("runs on after the breakpoint", status == (41 << 8), "status", status);
}

/* Stepped one instruction at a time: two nops, a mov, getpid's syscall,
 * then exit_group with getpid's answer. */
extern char step_code[], step_2[], step_3[], step_4[], step_5[];
__asm__(".text\n"
        "step_code: nop\n"
        "step_2: nop\n"
        "step_3: mov $39, %eax\n"
        "step_4: syscall\n"
        "step_5: mov %rax, %rdi\n"
        "  mov $231, %eax\n"
        "  syscall\n");

static void stop_body(void) { die(92); }

static int step(i64 pid, struct user_regs *regs, struct siginfo *si) {
    int status;
    if (ptrace(PTRACE_SINGLESTEP, pid, 0, 0) != 0) return -1;
    wait_for(pid, &status);
    ptrace(PTRACE_GETREGS, pid, 0, (u64)regs);
    ptrace(PTRACE_GETSIGINFO, pid, 0, (u64)si);
    return stopped_with(status);
}

static void test_singlestep(void) {
    i64 pid = traced_child(stop_body);
    if (pid < 0) return;
    struct user_regs regs;
    struct siginfo si;
    ptrace(PTRACE_GETREGS, pid, 0, (u64)&regs);
    regs.rip = (u64)step_code;
    ptrace(PTRACE_SETREGS, pid, 0, (u64)&regs);
    int stop = step(pid, &regs, &si);
    check("singlestep", stop == SIGTRAP && regs.rip == (u64)step_2, "rip", (i64)regs.rip);
    check("step si_code", si.code == TRAP_TRACE && si.addr == (u64)step_2, "code", si.code);
    check("step hides the trap flag", (regs.eflags & TF) == 0, "eflags", (i64)regs.eflags);
    step(pid, &regs, &si);
    check("step again", regs.rip == (u64)step_3, "rip", (i64)regs.rip);
    step(pid, &regs, &si);
    check("step a mov", regs.rip == (u64)step_4 && regs.rax == 39, "rip", (i64)regs.rip);
    stop = step(pid, &regs, &si);
    check("step a syscall", stop == SIGTRAP && regs.rip == (u64)step_5 && regs.rax == (u64)pid, "rip",
          (i64)regs.rip);
    check("syscall step si_code", si.signo == SIGTRAP && si.code == TRAP_BRKPT, "code", si.code);
    int status;
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    check("runs on after steps", status == (int)((pid & 0xff) << 8), "status", status);
}

/* The calls a tracer changes at their entry: getppid made getpid, then
 * getpid skipped with 4242 as its answer. Exits 3 when it saw both. */
static void regs_body(void) {
    i64 me = sys0(SYS_getpid);
    i64 parent = sys0(SYS_getppid);
    i64 skipped = sys0(SYS_getpid);
    die((parent == me) | ((skipped == 4242) << 1));
}

static int next_stop(i64 pid, struct user_regs *regs) {
    int status;
    ptrace(PTRACE_SYSCALL, pid, 0, 0);
    wait_for(pid, &status);
    ptrace(PTRACE_GETREGS, pid, 0, (u64)regs);
    return stopped_with(status);
}

static void test_regs(void) {
    i64 pid = traced_child(regs_body);
    if (pid < 0) return;
    ptrace(PTRACE_SETOPTIONS, pid, 0, O_TRACESYSGOOD);
    struct user_regs regs;
    next_stop(pid, &regs);
    next_stop(pid, &regs);
    int stop = next_stop(pid, &regs);
    check("getppid entry", stop == (SIGTRAP | 0x80) && regs.orig_rax == SYS_getppid, "orig_rax",
          (i64)regs.orig_rax);
    check("pokeuser orig_rax", ptrace(PTRACE_POKEUSER, pid, USER_ORIG_RAX, SYS_getpid) == 0, "rc", 0);
    u64 word = 0;
    ptrace(PTRACE_PEEKUSER, pid, USER_ORIG_RAX, (u64)&word);
    check("pokeuser reads back", word == SYS_getpid, "word", (i64)word);
    check("pokeuser unaligned", ptrace(PTRACE_POKEUSER, pid, 3, 0) == -EIO, "rc", 0);
    check("pokeuser kernel fs_base", ptrace(PTRACE_POKEUSER, pid, USER_FS_BASE, 1UL << 63) == -EIO, "rc", 0);
    next_stop(pid, &regs);
    check("changed call's answer", regs.rax == (u64)pid, "rax", (i64)regs.rax);
    stop = next_stop(pid, &regs);
    check("getpid entry", stop == (SIGTRAP | 0x80) && regs.orig_rax == SYS_getpid, "orig_rax",
          (i64)regs.orig_rax);
    regs.orig_rax = (u64)-1;
    regs.rax = 4242;
    check("setregs at entry", ptrace(PTRACE_SETREGS, pid, 0, (u64)&regs) == 0, "rc", 0);
    stop = next_stop(pid, &regs);
    check("skipped call's exit", stop == (SIGTRAP | 0x80) && regs.rax == 4242, "rax", (i64)regs.rax);
    struct iov io = {&regs, sizeof(regs)};
    regs.rbx = 0x5eed;
    check("setregset", ptrace(PTRACE_SETREGSET, pid, NT_PRSTATUS, (u64)&io) == 0, "rc", 0);
    struct user_regs back;
    ptrace(PTRACE_GETREGS, pid, 0, (u64)&back);
    check("setregset reads back", back.rbx == 0x5eed, "rbx", (i64)back.rbx);
    int status;
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    check("changed calls", status == (3 << 8), "status", status);
}

/* The x87/SSE state: the child stops itself and then exits with xmm0's
 * low byte, which its tracer sets. */
extern char fp_tail[];
__asm__(".text\n"
        "fp_tail: mov $39, %eax\n"
        "  syscall\n"
        "  mov %rax, %rdi\n"
        "  mov $19, %esi\n"
        "  mov $62, %eax\n"
        "  syscall\n"
        "  movq %xmm0, %rdi\n"
        "  mov $231, %eax\n"
        "  syscall\n");

static void fp_body(void) { ((void (*)(void))fp_tail)(); }

static void test_fpregs(void) {
    i64 pid = traced_child(fp_body);
    if (pid < 0) return;
    int status;
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    check("stops in its tail", stopped_with(status) == SIGSTOP, "status", status);
    u8 fx[FX_BYTES];
    check("getfpregs", ptrace(PTRACE_GETFPREGS, pid, 0, (u64)fx) == 0, "rc", 0);
    check("mxcsr", (u32_at(fx, FX_MXCSR) & 0xffbf) == 0x1f80, "mxcsr", u32_at(fx, FX_MXCSR));
    u8 viaset[FX_BYTES];
    struct iov io = {viaset, sizeof(viaset)};
    i64 rc = ptrace(PTRACE_GETREGSET, pid, NT_PRFPREG, (u64)&io);
    int same = rc == 0 && io.len == FX_BYTES;
    for (int i = 0; same && i < FX_BYTES; i++) same = viaset[i] == fx[i];
    check("getregset fpregs", same, "len", (i64)io.len);
    static u8 xs[4096];
    struct iov xio = {xs, sizeof(xs)};
    rc = ptrace(PTRACE_GETREGSET, pid, NT_X86_XSTATE, (u64)&xio);
    check("getregset xstate", rc == 0 && xio.len >= XSAVE_MIN && u32_at(xs, FX_MXCSR) == u32_at(fx, FX_MXCSR) &&
                                  (u64_at(xs, XSAVE_XCR0) & 3) == 3 && (u64_at(xs, XSAVE_BV) & ~u64_at(xs, XSAVE_XCR0)) == 0,
          "len", (i64)xio.len);
    u8 bad[FX_BYTES];
    for (int i = 0; i < FX_BYTES; i++) bad[i] = fx[i];
    *(u32 *)(bad + FX_MXCSR) = 0x80000000u | 0x1f80;
    check("setfpregs refuses a bad mxcsr", ptrace(PTRACE_SETFPREGS, pid, 0, (u64)bad) == -EINVAL, "rc", 0);
    *(u64 *)(fx + FX_XMM0) = 42;
    check("setfpregs", ptrace(PTRACE_SETFPREGS, pid, 0, (u64)fx) == 0, "rc", 0);
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    check("xmm0 as set", status == (42 << 8), "status", status);
}

/* gdb's startup probe (linux_ptrace_test_ret_to_nx): a return into a page
 * mapped without PROT_EXEC holding an int3. Linux stops it with SIGSEGV at
 * the page; a kernel without NX runs the int3. Both stop for the tracer. */
static u8 *nx_page;

static void nx_body(void) {
    __asm__ __volatile__("push %0\n ret" : : "r"(nx_page) : "memory");
}

/* An address no task maps, kept from the compiler. */
static volatile u64 unmapped = 16;

static void segv_body(void) { *(volatile int *)unmapped = 1; }

static void test_fault_stops(void) {
    nx_page = (u8 *)sys6(SYS_mmap, 0, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    nx_page[0] = 0xcc;
    i64 pid = traced_child(nx_body);
    if (pid < 0) return;
    int status;
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    struct user_regs regs;
    ptrace(PTRACE_GETREGS, pid, 0, (u64)&regs);
    int sig = stopped_with(status);
    int nx_ok = (sig == SIGSEGV && regs.rip == (u64)nx_page) || (sig == SIGTRAP && regs.rip == (u64)nx_page + 1);
    check("return to a data page stops", nx_ok, "status", status);
    reap_killed(pid);
    pid = traced_child(segv_body);
    if (pid < 0) return;
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    check("segv stops for the tracer", stopped_with(status) == SIGSEGV, "status", status);
    struct siginfo si;
    ptrace(PTRACE_GETSIGINFO, pid, 0, (u64)&si);
    check("segv siginfo", si.signo == SIGSEGV && si.code == SEGV_MAPERR && si.addr == 16, "code", si.code);
    ptrace(PTRACE_CONT, pid, 0, SIGSEGV);
    wait_for(pid, &status);
    check("segv delivered", killed_by(status) == SIGSEGV, "status", status);
}

/* Text and pids, appended to `buf` at `n`: the new length. */
static int put_text(char *buf, int n, const char *text) {
    while (*text) buf[n++] = *text++;
    buf[n] = 0;
    return n;
}

static int put_num(char *buf, int n, i64 v) {
    char digits[24];
    int d = 0;
    do {
        digits[d++] = (char)('0' + v % 10);
        v /= 10;
    } while (v);
    while (d) buf[n++] = digits[--d];
    buf[n] = 0;
    return n;
}

/* /proc/<pid><tail>, and /proc/<pid>/task/<pid><tail>, written into `buf`. */
static const char *proc_path(char *buf, i64 pid, const char *tail) {
    put_text(buf, put_num(buf, put_text(buf, 0, "/proc/"), pid), tail);
    return buf;
}

static const char *task_path(char *buf, i64 pid, const char *tail) {
    int n = put_text(buf, put_num(buf, put_text(buf, 0, "/proc/"), pid), "/task/");
    put_text(buf, put_num(buf, n, pid), tail);
    return buf;
}

/* A whole file's bytes, NUL-terminated: the length, or the open's error. */
static i64 slurp(const char *path, char *buf, i64 cap) {
    i64 fd = sys2(SYS_open, path, O_RDONLY);
    if (fd < 0) return fd;
    i64 len = 0;
    for (i64 got; len < cap - 1 && (got = sys3(SYS_read, fd, buf + len, cap - 1 - len)) > 0;) len += got;
    sys1(SYS_close, fd);
    buf[len] = 0;
    return len;
}

static int same_text(const char *a, const char *b) {
    while (*a && *a == *b) a++, b++;
    return *a == *b;
}

/* An auxv's value for `type`, or `missing`; well formed means it ends in
 * AT_NULL. */
static u64 aux_value(const u64 *aux, i64 len, u64 type, u64 missing) {
    for (i64 i = 0; i + 1 < len / 8 && aux[i] != AT_NULL; i += 2)
        if (aux[i] == type) return aux[i + 1];
    return missing;
}

static int aux_well_formed(const u64 *aux, i64 len) {
    if (len <= 0 || len % 16) return 0;
    i64 i = 0;
    while (i + 2 < len / 8 && aux[i] != AT_NULL) i += 2;
    return i + 2 == len / 8 && aux[i] == AT_NULL;
}

void _start(void);

/* auxv: u64 pairs ending in AT_NULL, the page size and the program's entry,
 * which a forked child shares with its parent. */
static int auxv_good(const char *path) {
    static u64 aux[128];
    i64 len = slurp(path, (char *)aux, sizeof(aux));
    return aux_well_formed(aux, len) && aux_value(aux, len, AT_PAGESZ, 0) == 4096 &&
           aux_value(aux, len, AT_ENTRY, 0) == (u64)_start;
}

static i64 parse_num(const char **at) {
    i64 v = 0;
    for (; **at >= '0' && **at <= '9'; (*at)++) v = v * 10 + (**at - '0');
    return v;
}

static u64 parse_hex(const char **at) {
    u64 v = 0;
    for (;; (*at)++) {
        char c = **at;
        if (c >= '0' && c <= '9') v = v * 16 + (u64)(c - '0');
        else if (c >= 'a' && c <= 'f') v = v * 16 + (u64)(c - 'a' + 10);
        else return v;
    }
}

/* stat's first field is the pid; its third, after the comm in parens,
 * the state letter. */
static int stat_is(const char *path, i64 pid, char state) {
    static char text[1024];
    if (slurp(path, text, sizeof(text)) <= 0) return 0;
    const char *at = text;
    if (parse_num(&at) != pid) return 0;
    const char *close = 0;
    for (const char *c = at; *c; c++)
        if (*c == ')') close = c;
    return close && close[1] == ' ' && close[2] == state && close[3] == ' ';
}

/* maps has a line whose range holds `addr` with permissions `perms`. */
static int maps_perms_at(const char *path, u64 addr, const char *perms) {
    static char text[16384];
    if (slurp(path, text, sizeof(text)) <= 0) return 0;
    for (const char *at = text; *at;) {
        u64 start = parse_hex(&at);
        at++;
        u64 end = parse_hex(&at);
        at++;
        if (start <= addr && addr < end) {
            int i = 0;
            while (perms[i] && at[i] == perms[i]) i++;
            return perms[i] == 0;
        }
        while (*at && *at != '\n') at++;
        if (*at) at++;
    }
    return 0;
}

/* The directory has a subdirectory named `name`. */
static int lists_dir(const char *path, const char *name) {
    static u8 dents[4096];
    i64 fd = sys2(SYS_open, path, O_RDONLY | O_DIRECTORY);
    if (fd < 0) return 0;
    int found = 0;
    for (i64 len; !found && (len = sys3(SYS_getdents64, fd, dents, sizeof(dents))) > 0;)
        for (i64 at = 0; at < len; at += *(unsigned short *)(dents + at + 16))
            found |= dents[at + 18] == DT_DIR && same_text((const char *)dents + at + 19, name);
    sys1(SYS_close, fd);
    return found;
}

/* gdb's view of its own process: /proc/self's mem and auxv. */
static volatile u64 mem_me = 0x1122334455667788;

static void test_proc_self(void) {
    i64 fd = sys2(SYS_open, "/proc/self/mem", O_RDWR);
    check("proc self mem opens", fd >= 0, "fd", fd);
    u64 word = 0;
    i64 rc = sys4(SYS_pread64, fd, &word, 8, (u64)&mem_me);
    check("proc self mem reads", rc == 8 && word == mem_me, "word", (i64)word);
    sys1(SYS_close, fd);
    check("proc self auxv", auxv_good("/proc/self/auxv"), "rc", 0);
}

/* gdb's view of a stopped tracee: it reads and writes memory through
 * /proc/PID/mem, text and all, and reads auxv, stat, maps and task. */
/* The tracee's own read-only page, its address in a global the tracer
 * peeks: an anonymous page written and then made PROT_READ, before the
 * tracee stops again. */
#define RO_WORD 0x0123456789abcdefUL
static volatile u64 ro_page;

static void ro_body(void) {
    u64 *page = (u64 *)sys6(SYS_mmap, 0, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    *page = RO_WORD;
    sys3(SYS_mprotect, page, 4096, PROT_READ);
    ro_page = (u64)page;
    sys2(SYS_kill, sys0(SYS_getpid), SIGSTOP);
    die(92);
}

static void test_proc_tracee(void) {
    mem_me = 0x5eed;
    i64 pid = traced_child(ro_body);
    mem_me = 0;
    if (pid < 0) return;
    int status;
    ptrace(PTRACE_CONT, pid, 0, 0);
    wait_for(pid, &status);
    if (stopped_with(status) != SIGSTOP) {
        check("child maps its page", 0, "status", status);
        return;
    }
    char path[64];
    i64 fd = sys2(SYS_open, proc_path(path, pid, "/mem"), O_RDWR);
    check("proc pid mem opens", fd >= 0, "fd", fd);
    u64 word = 0;
    i64 rc = sys4(SYS_pread64, fd, &word, 8, (u64)&mem_me);
    check("proc pid mem reads", rc == 8 && word == 0x5eed, "word", (i64)word);
    word = 0xfeed;
    rc = sys4(SYS_pwrite64, fd, &word, 8, (u64)&mem_me);
    u64 peek = 0;
    ptrace(PTRACE_PEEKDATA, pid, (u64)&mem_me, (u64)&peek);
    check("proc pid mem writes", rc == 8 && peek == 0xfeed, "word", (i64)peek);
    u64 page = 0;
    ptrace(PTRACE_PEEKDATA, pid, (u64)&ro_page, (u64)&page);
    check("proc pid maps read-only page", maps_perms_at(proc_path(path, pid, "/maps"), page, "r--p"), "page",
          (i64)page);
    word = ~RO_WORD;
    rc = sys4(SYS_pwrite64, fd, &word, 8, page);
    peek = 0;
    ptrace(PTRACE_PEEKDATA, pid, page, (u64)&peek);
    check("proc pid mem writes read-only page", rc == 8 && peek == ~RO_WORD, "word", (i64)peek);
    check("forced write keeps the page read-only", maps_perms_at(proc_path(path, pid, "/maps"), page, "r--p"),
          "page", (i64)page);
    u64 at = (u64)bp_target;
    u8 trap = 0xcc;
    u8 orig = *(const u8 *)at;
    rc = sys4(SYS_pwrite64, fd, &trap, 1, at);
    ptrace(PTRACE_PEEKTEXT, pid, at, (u64)&peek);
    check("proc pid mem writes text", rc == 1 && (peek & 0xff) == 0xcc, "word", (i64)peek);
    check("the tracer's text stays its own", *(const u8 *)at == orig, "byte", *(const u8 *)at);
    rc = sys4(SYS_pwrite64, fd, &orig, 1, at);
    ptrace(PTRACE_PEEKTEXT, pid, at, (u64)&peek);
    check("proc pid mem restores text", rc == 1 && (peek & 0xff) == orig, "word", (i64)peek);
    sys1(SYS_close, fd);
    fd = sys2(SYS_open, task_path(path, pid, "/mem"), O_RDWR);
    word = 0;
    rc = sys4(SYS_pread64, fd, &word, 8, (u64)&mem_me);
    check("proc task mem reads", rc == 8 && word == 0xfeed, "word", (i64)word);
    sys1(SYS_close, fd);
    check("proc pid auxv", auxv_good(proc_path(path, pid, "/auxv")), "rc", 0);
    check("proc pid stat traced", stat_is(proc_path(path, pid, "/stat"), pid, 't'), "rc", 0);
    check("proc task stat traced", stat_is(task_path(path, pid, "/stat"), pid, 't'), "rc", 0);
    char name[24];
    put_num(name, 0, pid);
    check("proc pid task lists it", lists_dir(proc_path(path, pid, "/task"), name), "rc", 0);
    reap_killed(pid);
}

/* A user may not read another user's memory or auxv: a child that drops
 * to uid and gid 1000 opens its root parent's, and exits with a bit per
 * file refused with EACCES. */
static void test_proc_refused(void) {
    /* The child drops to uid 1000 and opens its parent's files. That is
     * "another user" only if the parent is root: lx starts a guest as uid
     * 1000, where the drop changes nothing and the opens rightly succeed.
     * The suite row runs this under `lx --user root`. */
    i64 uid = sys0(SYS_getuid);
    if (uid != 0) {
        check("refusal test runs as root (run under lx --user root)", 0, "uid", uid);
        return;
    }
    i64 parent = sys0(SYS_getpid);
    i64 pid = sys0(SYS_fork);
    if (pid == 0) {
        if (sys3(SYS_setresgid, 1000, 1000, 1000) != 0 || sys3(SYS_setresuid, 1000, 1000, 1000) != 0) die(64);
        char path[64];
        int refused = sys2(SYS_open, proc_path(path, parent, "/mem"), O_RDONLY) == -EACCES;
        refused |= (sys2(SYS_open, proc_path(path, parent, "/auxv"), O_RDONLY) == -EACCES) << 1;
        refused |= (sys2(SYS_open, proc_path(path, parent, "/maps"), O_RDONLY) == -EACCES) << 2;
        die(refused);
    }
    int status;
    wait_for(pid, &status);
    int bits = (status >> 8) & 0xff;
    check("another user's mem refused", (status & 0x7f) == 0 && (bits & 1), "status", status);
    check("another user's auxv refused", (status & 0x7f) == 0 && (bits & 2), "status", status);
    check("another user's maps refused", (status & 0x7f) == 0 && (bits & 4), "status", status);
}

int start_c(void) {
    test_untraced();
    test_breakpoint();
    test_singlestep();
    test_regs();
    test_fpregs();
    test_fault_stops();
    test_proc_self();
    test_proc_tracee();
    test_proc_refused();
    say("gt: done ");
    say_num(passed);
    say("/");
    say_num(checks);
    say("\n");
    die(passed == checks ? 0 : 1);
}

__attribute__((naked)) void _start(void) {
    __asm__ __volatile__("and $-16, %rsp\n call start_c\n hlt");
}
