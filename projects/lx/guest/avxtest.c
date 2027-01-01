/* avxtest: a task's AVX state is its own and survives all that lxk does
 * between two of its instructions. One check per line: "avx: <name> ok" or
 * "avx: <name> FAIL <detail>"; the last line is "avx: done <passed>/<checks>"
 * and the exit status is 0 only when all pass. Every check passes on Linux
 * first. On a CPU without AVX the one check is that CPUID offers none.
 *
 * `avxtest hold SECONDS SEED` only holds registers made from SEED through
 * calls and ticks for that long, and exits 0 when none changed: two guests at
 * once run it. It goes by the clock because a `pause` takes several times
 * longer on one CPU than on another.
 * `avxtest clean` is what the exec check runs: every register starts at 0.
 *
 * Each check loads all 16 YMM registers, lets one thing happen with nothing
 * but asm in between, and stores them again. No libc; gcc may not use YMM
 * itself (-march=x86-64).
 *
 * gcc -static -nostdlib -fno-pie -no-pie -march=x86-64 -O2 \
 *     -fno-stack-protector -ffreestanding -Wall -Wextra -s -o avxtest avxtest.c
 */
typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;
typedef unsigned char u8;

#define SYS_write 1
#define SYS_mmap 9
#define SYS_rt_sigaction 13
#define SYS_sched_yield 24
#define SYS_getpid 39
#define SYS_clone 56
#define SYS_fork 57
#define SYS_execve 59
#define SYS_exit 60
#define SYS_wait4 61
#define SYS_kill 62
#define SYS_ptrace 101
#define SYS_gettid 186
#define SYS_sched_setaffinity 203
#define SYS_sched_getaffinity 204
#define SYS_clock_gettime 228
#define SYS_exit_group 231

#define SIGUSR1 10
#define SIGSTOP 19
#define SIGCHLD 17
#define SA_SIGINFO 4UL
#define SA_RESTORER 0x04000000UL
#define PTRACE_TRACEME 0
#define PTRACE_CONT 7
#define PTRACE_GETREGSET 0x4204
#define PTRACE_SETREGSET 0x4205
#define NT_X86_XSTATE 0x202
#define CLONE_THREAD_FLAGS 0x50f00 /* VM, FS, FILES, SIGHAND, THREAD, SYSVSEM */

#define XSTATE_BYTES 832 /* legacy area, header, and the upper halves at 576 */
#define XSTATE_MOST 8192 /* room for what a CPU with more than AVX keeps */
#define XCR0_AVX 7UL
#define MAGIC1 0x46505853U
#define MAGIC2 0x46505845U
#define LANES 64 /* 16 registers of 4 qwords */
#define ROUNDS 2000
#define SPIN_EVERY 20 /* rounds from one spin to the next */
#define CLOCK_MONOTONIC 1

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
#define sys3(n, a, b, c) sys6(n, (i64)(a), (i64)(b), (i64)(c), 0, 0, 0)
#define sys4(n, a, b, c, d) sys6(n, (i64)(a), (i64)(b), (i64)(c), (i64)(d), 0, 0)

void *memset(void *to, int c, unsigned long n) {
    for (unsigned long i = 0; i < n; i++) ((volatile u8 *)to)[i] = (u8)c;
    return to;
}
void *memcpy(void *to, const void *from, unsigned long n) {
    for (unsigned long i = 0; i < n; i++) ((volatile u8 *)to)[i] = ((const u8 *)from)[i];
    return to;
}

static void say(const char *s) {
    i64 n = 0;
    while (s[n]) n++;
    sys3(SYS_write, 1, s, n);
}
static void say_num(i64 v) {
    char buf[24];
    int i = 23;
    u64 u = v < 0 ? (u64)(-v) : (u64)v;
    buf[i] = 0;
    do buf[--i] = (char)('0' + u % 10); while (u /= 10);
    if (v < 0) buf[--i] = '-';
    say(buf + i);
}

static int g_checks, g_passed;
static void check(const char *name, int ok, i64 detail) {
    g_checks++;
    say("avx: ");
    say(name);
    if (ok) {
        g_passed++;
        say(" ok\n");
    } else {
        say(" FAIL ");
        say_num(detail);
        say("\n");
    }
}

#define EACH_YMM(op)                                                          \
    op(0) op(1) op(2) op(3) op(4) op(5) op(6) op(7) op(8) op(9) op(10) op(11) \
        op(12) op(13) op(14) op(15)
#define LOAD_1(n) "vmovdqu " #n "*32(%[in]), %%ymm" #n "\n"
#define STORE_1(n) "vmovdqu %%ymm" #n ", " #n "*32(%[out])\n"
#define ALL_YMM                                                                \
    "xmm0", "xmm1", "xmm2", "xmm3", "xmm4", "xmm5", "xmm6", "xmm7", "xmm8",    \
        "xmm9", "xmm10", "xmm11", "xmm12", "xmm13", "xmm14", "xmm15"

static void fill(u64 *v, u64 seed) {
    for (int i = 0; i < LANES; i++) v[i] = (seed << 32) + 0x1111 * (u64)(i + 1);
}
/* How many lanes of `v` are not what fill(seed) made. */
static i64 wrong(const u64 *v, u64 seed) {
    i64 n = 0;
    for (int i = 0; i < LANES; i++) n += v[i] != (seed << 32) + 0x1111 * (u64)(i + 1);
    return n;
}

/* `in` in every register, system call nr(a, b, c), every register to `out`. */
static i64 across_call(const u64 *in, u64 *out, i64 nr, i64 a, i64 b, i64 c) {
    i64 ret;
    register const u64 *from __asm__("r12") = in;
    register u64 *to __asm__("r13") = out;
    __asm__ __volatile__(EACH_YMM(LOAD_1) "syscall\n" EACH_YMM(STORE_1)
                         : "=a"(ret)
                         : "a"(nr), "D"(a), "S"(b), "d"(c), [in] "r"(from), [out] "r"(to)
                         : "rcx", "r11", "memory", ALL_YMM);
    return ret;
}
/* The same around a loop of `spins`, which only the timer interrupts. */
static void across_spin(const u64 *in, u64 *out, u64 spins) {
    __asm__ __volatile__(EACH_YMM(LOAD_1) "1: pause\n dec %[n]\n jnz 1b\n" EACH_YMM(STORE_1)
                         : [n] "+r"(spins)
                         : [in] "r"(in), [out] "r"(out)
                         : "cc", "memory", ALL_YMM);
}
/* The same around a first store to the page at `page`. */
static void across_fault(const u64 *in, u64 *out, u8 *page) {
    __asm__ __volatile__(EACH_YMM(LOAD_1) "movb $1, (%[p])\n" EACH_YMM(STORE_1)
                         :
                         : [p] "r"(page), [in] "r"(in), [out] "r"(out)
                         : "memory", ALL_YMM);
}

#define CPU_WORDS 16
/* This task on CPU `cpu` alone. */
static i64 pin(int cpu) {
    u64 mask[CPU_WORDS];
    memset(mask, 0, sizeof mask);
    mask[cpu / 64] = 1UL << (cpu % 64);
    return sys3(SYS_sched_setaffinity, 0, sizeof mask, mask);
}
static int g_cpus[2] = {-1, -1}; /* the first two it may run on */
static void find_cpus(void) {
    u64 mask[CPU_WORDS];
    memset(mask, 0, sizeof mask);
    sys3(SYS_sched_getaffinity, 0, sizeof mask, mask);
    for (int cpu = 0, n = 0; cpu < CPU_WORDS * 64 && n < 2; cpu++)
        if (mask[cpu / 64] >> (cpu % 64) & 1) g_cpus[n++] = cpu;
}

/* Round `i`, a call and now and then a spin, with registers of its own: the
 * lanes that changed. */
static i64 hold_round(u64 seed, int i) {
    u64 in[LANES], out[LANES];
    fill(in, seed + (u64)i);
    across_call(in, out, SYS_sched_yield, 0, 0, 0);
    i64 bad = wrong(out, seed + (u64)i);
    if (i % SPIN_EVERY == 0) {
        across_spin(in, out, 200000);
        bad += wrong(out, seed + (u64)i);
    }
    return bad;
}
static i64 hold(u64 seed, int rounds) {
    i64 bad = 0;
    for (int i = 0; i < rounds; i++) bad += hold_round(seed, i);
    return bad;
}

static i64 now_ns(void) {
    i64 t[2] = {0, 0};
    sys3(SYS_clock_gettime, CLOCK_MONOTONIC, t, 0);
    return t[0] * 1000000000 + t[1];
}
/* The same until `seconds` have passed. */
static i64 hold_for(u64 seed, i64 seconds) {
    i64 bad = 0, end = now_ns() + seconds * 1000000000;
    for (int i = 0; i % SPIN_EVERY != 0 || now_ns() < end; i++) bad += hold_round(seed, i);
    return bad;
}

static i64 number(const char *digits) {
    i64 n = 0;
    for (; *digits; digits++) n = n * 10 + (*digits - '0');
    return n;
}

static i64 wait_exit(i64 pid) {
    int status = 0;
    i64 got = sys4(SYS_wait4, pid, &status, 0, 0);
    if (got != pid || (status & 0x7f) != 0) return -1;
    return (status >> 8) & 0xff;
}

/* Two processes hold different registers on one vCPU. */
static void test_switch(void) {
    pin(g_cpus[0]);
    i64 pid = sys3(SYS_fork, 0, 0, 0);
    if (pid == 0) sys3(SYS_exit_group, hold(0x5000, ROUNDS) != 0, 0, 0);
    i64 mine = hold(0x9000, ROUNDS);
    i64 theirs = wait_exit(pid);
    check("two tasks take turns on a vCPU", mine == 0 && theirs == 0, mine != 0 ? mine : theirs);
}

static void test_move(void) {
    u64 in[LANES], out[LANES], masks[2][CPU_WORDS];
    if (g_cpus[1] < 0) {
        check("two vCPUs to move between", 0, g_cpus[0]);
        return;
    }
    memset(masks, 0, sizeof masks);
    for (int i = 0; i < 2; i++) masks[i][g_cpus[i] / 64] = 1UL << (g_cpus[i] % 64);
    i64 pid = sys3(SYS_fork, 0, 0, 0);
    if (pid == 0) {
        pin(g_cpus[1]);
        sys3(SYS_exit_group, hold(0x7000, ROUNDS) != 0, 0, 0);
    }
    i64 bad = 0;
    for (int i = 0; i < ROUNDS; i++) {
        fill(in, 0x3000 + (u64)i);
        across_call(in, out, SYS_sched_setaffinity, 0, sizeof masks[0],
                    (i64)masks[i & 1]);
        bad += wrong(out, 0x3000 + (u64)i);
    }
    i64 theirs = wait_exit(pid);
    check("a task moves between vCPUs", bad == 0 && theirs == 0, bad != 0 ? bad : theirs);
    pin(g_cpus[0]);
}

static void test_fault(void) {
    u64 in[LANES], out[LANES];
    i64 bad = 0;
    u8 *pages = (u8 *)sys6(SYS_mmap, 0, 64 * 4096, 3, 0x22, -1, 0);
    for (int i = 0; i < 64; i++) {
        fill(in, 0x100 + (u64)i);
        across_fault(in, out, pages + i * 4096);
        bad += wrong(out, 0x100 + (u64)i);
    }
    check("a page fault", bad == 0, bad);
}

struct sigact {
    void (*handler)(int, void *, void *);
    u64 flags;
    void (*restorer)(void);
    u64 mask;
};
void restorer(void);
__asm__("restorer: mov $15, %eax\n syscall\n");

static u8 g_seen[XSTATE_MOST];
static u64 g_features; /* XCR0, 0 when CPUID offers no XGETBV */
static u32 g_size;     /* what XSAVE writes for it */
static u64 g_fpstate, g_uc_flags;
static int g_edits;

static void on_signal(int sig, void *info, void *uc) {
    (void)sig;
    (void)info;
    u64 zero[LANES];
    memset(zero, 0xA5, sizeof zero);
    across_fault(zero, zero, (u8 *)&g_edits + 3); /* clobbers every register */
    g_edits &= 0xFFFFFF;
    g_uc_flags = *(u64 *)uc;
    u8 *fp = *(u8 **)((u8 *)uc + 40 + 184);
    g_fpstate = (u64)fp;
    if (!fp) return;
    memcpy(g_seen, fp, g_size + 4);
    if (g_edits == 1) { /* ymm0's four lanes and the upper half of ymm15 */
        ((u64 *)(fp + 160))[0] = 1;
        ((u64 *)(fp + 160))[1] = 2;
        ((u64 *)(fp + 576))[0] = 3;
        ((u64 *)(fp + 576))[1] = 4;
        ((u64 *)(fp + 576))[31] = 5;
    }
}

static u32 word(int at) { return *(u32 *)(g_seen + at); }

static void test_signal(void) {
    u64 in[LANES], out[LANES];
    struct sigact act = {on_signal, SA_SIGINFO | SA_RESTORER, restorer, 0};
    sys4(SYS_rt_sigaction, SIGUSR1, &act, 0, 8);
    i64 me = sys3(SYS_getpid, 0, 0, 0);
    fill(in, 0x4000);
    across_call(in, out, SYS_kill, me, SIGUSR1, 0);
    check("a handler that uses every register", wrong(out, 0x4000) == 0, wrong(out, 0x4000));
    check("fpstate is 64-byte aligned", g_fpstate != 0 && g_fpstate % 64 == 0, (i64)g_fpstate);
    check("uc_flags says it is extended", (g_uc_flags & 1) != 0, (i64)g_uc_flags);
    check("fp_sw_bytes' first magic", word(464) == MAGIC1, word(464));
    check("its size with the second magic", word(468) == g_size + 4, word(468));
    check("its features", (*(u64 *)(g_seen + 472) & g_features) == g_features, (i64) * (u64 *)(g_seen + 472));
    check("its XSAVE size", word(480) == g_size, word(480));
    check("the second magic after the image", word((int)g_size) == MAGIC2, word((int)g_size));
    i64 bad = 0;
    for (int r = 0; r < 16; r++)
        for (int q = 0; q < 2; q++) {
            bad += ((u64 *)(g_seen + 160))[r * 2 + q] != in[r * 4 + q];
            bad += ((u64 *)(g_seen + 576))[r * 2 + q] != in[r * 4 + 2 + q];
        }
    check("the handler sees both halves", bad == 0, bad);
    g_edits = 1;
    across_call(in, out, SYS_kill, me, SIGUSR1, 0);
    int ok = out[0] == 1 && out[1] == 2 && out[2] == 3 && out[3] == 4 && out[63] == 5;
    out[0] = in[0], out[1] = in[1], out[2] = in[2], out[3] = in[3], out[63] = in[63];
    check("what the handler stores comes back", ok && wrong(out, 0x4000) == 0, wrong(out, 0x4000));
    g_edits = 0;
}

static void test_fork(void) {
    u64 in[LANES], out[LANES];
    fill(in, 0x6000);
    i64 pid = across_call(in, out, SYS_fork, 0, 0, 0);
    if (pid == 0) sys3(SYS_exit_group, wrong(out, 0x6000) != 0, 0, 0);
    i64 child = wait_exit(pid);
    check("fork: the parent's registers", wrong(out, 0x6000) == 0, wrong(out, 0x6000));
    check("fork: the child has them", child == 0, child);
}

/* clone of a thread, whose registers go to g_thread_out on its own stack. */
static u64 g_thread_out[LANES];
static volatile int g_thread_done;
static u8 g_stack[8192] __attribute__((aligned(16)));

static void test_clone(void) {
    u64 in[LANES];
    fill(in, 0x8000);
    i64 tid;
    register const u64 *from __asm__("r12") = in;
    register u64 *to __asm__("r13") = g_thread_out;
    __asm__ __volatile__(EACH_YMM(LOAD_1)
                         "syscall\n test %%eax, %%eax\n jnz 1f\n" EACH_YMM(STORE_1)
                         "movl $1, %[done]\n mov $60, %%eax\n xor %%edi, %%edi\n syscall\n 1:\n"
                         : "=a"(tid), [done] "+m"(g_thread_done)
                         : "a"((i64)SYS_clone), "D"((i64)CLONE_THREAD_FLAGS), "S"(g_stack + sizeof g_stack),
                           "d"(0L), [in] "r"(from), [out] "r"(to)
                         : "rcx", "r11", "memory", ALL_YMM);
    for (int i = 0; i < 1000000 && !g_thread_done; i++) sys3(SYS_sched_yield, 0, 0, 0);
    check("clone: the thread has them", tid > 0 && g_thread_done && wrong(g_thread_out, 0x8000) == 0,
          g_thread_done ? wrong(g_thread_out, 0x8000) : -1);
}

static void test_exec(const char *self) {
    u64 in[LANES], out[LANES];
    const char *argv[] = {self, "clean", 0};
    fill(in, 0x2000);
    i64 pid = sys3(SYS_fork, 0, 0, 0);
    if (pid == 0) {
        across_call(in, out, SYS_execve, (i64)self, (i64)argv, 0);
        sys3(SYS_exit_group, 99, 0, 0);
    }
    i64 left = wait_exit(pid);
    check("exec starts with every register 0", left == 0, left);
}

struct iovec {
    void *base;
    u64 len;
};

static void test_ptrace(void) {
    static u8 image[4096] __attribute__((aligned(64)));
    u64 in[LANES], out[LANES];
    fill(in, 0xA000);
    i64 pid = sys3(SYS_fork, 0, 0, 0);
    if (pid == 0) {
        sys4(SYS_ptrace, PTRACE_TRACEME, 0, 0, 0);
        i64 me = sys3(SYS_getpid, 0, 0, 0);
        across_call(in, out, SYS_kill, me, SIGSTOP, 0);
        int ok = out[2] == 77 && out[61] == 78;
        out[2] = in[2], out[61] = in[61];
        sys3(SYS_exit_group, ok ? (wrong(out, 0xA000) != 0) : 2, 0, 0);
    }
    int status = 0;
    sys4(SYS_wait4, pid, &status, 0, 0);
    struct iovec io = {image, sizeof image};
    i64 rc = sys4(SYS_ptrace, PTRACE_GETREGSET, pid, NT_X86_XSTATE, &io);
    u64 *upper = (u64 *)(image + 576);
    i64 bad = 0;
    for (int r = 0; r < 16; r++)
        bad += upper[r * 2] != in[r * 4 + 2] || upper[r * 2 + 1] != in[r * 4 + 3];
    check("a tracer reads the upper halves", rc == 0 && bad == 0, rc != 0 ? rc : bad);
    /* Linux may append components it can name past AVX; lx has none. */
    check("the xstate regset holds AVX", io.len >= XSTATE_BYTES, (i64)io.len);
    check("and says so", (*(u64 *)(image + 464) & XCR0_AVX) == XCR0_AVX, (i64) * (u64 *)(image + 464));
    upper[0] = 77;
    ((u64 *)(image + 160))[31] = 78;
    rc = sys4(SYS_ptrace, PTRACE_SETREGSET, pid, NT_X86_XSTATE, &io);
    check("a tracer writes them", rc == 0, rc);
    sys4(SYS_ptrace, PTRACE_CONT, pid, 0, 0);
    i64 code = wait_exit(pid);
    check("the tracee has what it wrote", code == 0, code);
}

static u64 xcr0(void) {
    u32 a = 1, b, c = 0, d;
    __asm__ __volatile__("cpuid" : "+a"(a), "=b"(b), "+c"(c), "=d"(d));
    if ((c & (1u << 27)) == 0) return 0;
    u32 low, high;
    a = 0xD, c = 0;
    __asm__ __volatile__("cpuid" : "+a"(a), "=b"(g_size), "+c"(c), "=d"(d));
    __asm__ __volatile__("xgetbv" : "=a"(low), "=d"(high) : "c"(0));
    return ((u64)high << 32) | low;
}

static int same(const char *a, const char *b) {
    while (*a && *a == *b) a++, b++;
    return *a == *b;
}

u64 g_start[LANES];

__attribute__((used)) static void run(u64 *sp) {
    i64 argc = (i64)sp[0];
    const char **argv = (const char **)(sp + 1);
    u64 features = g_features = xcr0();
    find_cpus();
    if (argc == 2 && same(argv[1], "clean")) {
        u64 now = 0;
        i64 dirty = 0;
        for (int i = 0; i < LANES; i++) now |= g_start[i], dirty += g_start[i] != 0;
        sys3(SYS_exit_group, now != 0 ? dirty : 0, 0, 0);
    }
    if ((features & XCR0_AVX) != XCR0_AVX) {
        check("no AVX, and CPUID says so", features == 0, (i64)features);
    } else if (argc == 4 && same(argv[1], "hold")) {
        sys3(SYS_exit_group, hold_for((u64)number(argv[3]) << 32, number(argv[2])) != 0, 0, 0);
    } else {
        check("only x87, SSE and AVX", argc == 2 || features == XCR0_AVX, (i64)features);
        test_switch();
        test_move();
        test_fault();
        test_signal();
        test_fork();
        test_clone();
        test_exec(argv[0]);
        test_ptrace();
    }
    say("avx: done ");
    say_num(g_passed);
    say("/");
    say_num(g_checks);
    say("\n");
    sys3(SYS_exit_group, g_passed != g_checks, 0, 0);
}

/* The registers as exec left them go to g_start before any C runs. */
#define KEEP_1(n) "vmovdqu %ymm" #n ", g_start+" #n "*32(%rip)\n"
__asm__(".globl _start\n_start:\n"
        "xor %ebp, %ebp\n mov $1, %eax\n xor %ecx, %ecx\n cpuid\n"
        "bt $27, %ecx\n jnc 1f\n" EACH_YMM(KEEP_1) "1: mov %rsp, %rdi\n"
        "and $-16, %rsp\n call run\n");
