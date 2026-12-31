/* smptest: one process's threads on every vCPU at once.
 *
 * lx runs it on a host with a runner CPU per vCPU, so its vCPUs run at
 * once and each new thread takes the next vCPU. One line per check:
 *
 *   smp: futex N A B         N futex round trips between vCPUs A and B
 *   smp: shootdown ok        a page made read-only by one thread stops the
 *                            other vCPU's writes before mprotect returns
 *   smp: truncate ok         a process reading a memfd page on another vCPU
 *                            gets SIGBUS once ftruncate drops the page, and
 *                            reads it no more after ftruncate returns
 *   smp: fork ok             a thread's writes after its process forked on
 *                            another vCPU reach none of FORKS children
 *   smp: touch ok            threads on every vCPU read, then run, the same
 *                            page before anything touched it, TOUCHES times
 *   smp: workers C:M ...     after each timed run: each worker's vCPU and
 *                            its own time in ms
 *   smp: spread A B C D      the four workers ran on vCPUs A, B, C, D
 *   smp: work V W T          W CPU-bound workers, started at once on a
 *                            guest with V vCPUs, all finished in T us:
 *                            the best of REPS runs, since the host's
 *                            load moves any one of them
 *   smp: done
 *
 * `smptest work` runs only the workers and prints only the work line:
 * the boot suite lx runs it on one vCPU, then the whole test on four,
 * and compares the two times.
 *
 * `smptest idle` prints only this line, and wants two vCPUs:
 *
 *   smp: idle N              N times, a thread blocked on a futex while the
 *                            other vCPU's TLB shootdowns were reaching its
 *                            own, which then had nothing to run. A vCPU
 *                            asleep makes no VM exits, so the suite bounds
 *                            the count lx prints (LX_EXITS)
 *
 * `smptest slice` too:
 *
 *   smp: slice N             N times, two busy threads on one vCPU took turns
 *                            after their slice ran out while it slept
 *
 * A failed check prints "smp: FAIL <what>" and exits 1.
 *
 * musl-gcc -Wall -Wextra -Werror -static -no-pie -O2 -s -pthread \
 *     -o smptest smptest.c
 */
#define _GNU_SOURCE
#include <limits.h>
#include <pthread.h>
#include <setjmp.h>
#include <sched.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <linux/futex.h>

#define ROUNDS 10000
#define WORK 200000000UL
#define WRITES_BEFORE 100000
#define WORKERS 4
#define REPS 3

static void fail(const char *what) {
    printf("smp: FAIL %s\n", what);
    fflush(stdout);
    _exit(1);
}

static int cpu_now(void) {
    unsigned cpu = 0;
    if (syscall(SYS_getcpu, &cpu, 0, 0) != 0) fail("getcpu");
    return (int)cpu;
}

static void keep_to(int cpu) {
    cpu_set_t one;
    CPU_ZERO(&one);
    CPU_SET(cpu, &one);
    if (sched_setaffinity(0, sizeof one, &one) != 0) fail("sched_setaffinity");
    if (cpu_now() != cpu) fail("a task off the vCPU it keeps to");
}

static long now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000000000L + ts.tv_nsec;
}

static void start(pthread_t *th, void *(*fn)(void *), void *arg) {
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, 65536);
    if (pthread_create(th, &attr, fn, arg)) fail("pthread_create");
    pthread_attr_destroy(&attr);
}

static void join(pthread_t th) {
    if (pthread_join(th, 0)) fail("pthread_join");
}

static void burn(unsigned long loops) {
    for (unsigned long i = 0; i < loops; i++) __asm__ volatile("" ::: "memory");
}

/* --- ping-pong: two workers on two vCPUs hand a futex word back and forth. */

static atomic_int turn;
static int cpus[2];

static void futex_wait(atomic_int *word, int val) {
    syscall(SYS_futex, word, FUTEX_WAIT_PRIVATE, val, 0, 0, 0);
}

static void futex_wake(atomic_int *word) {
    syscall(SYS_futex, word, FUTEX_WAKE_PRIVATE, 1, 0, 0, 0);
}

static void futex_wake_all(atomic_int *word) {
    syscall(SYS_futex, word, FUTEX_WAKE_PRIVATE, INT_MAX, 0, 0, 0);
}

static void *pinger(void *arg) {
    int me = (int)(long)arg;
    cpus[me] = cpu_now();
    for (int i = 0; i < ROUNDS; i++) {
        int v;
        while ((v = atomic_load(&turn)) != me) futex_wait(&turn, v);
        if (cpu_now() != cpus[me]) fail("a worker moved vCPU");
        atomic_store(&turn, 1 - me);
        futex_wake(&turn);
    }
    return 0;
}

static void ping_pong(void) {
    pthread_t a, b;
    atomic_store(&turn, 0);
    start(&a, pinger, (void *)0L);
    start(&b, pinger, (void *)1L);
    join(a);
    join(b);
    if (cpus[0] == cpus[1]) fail("both ping-pong workers on one vCPU");
    printf("smp: futex %d %d %d\n", ROUNDS, cpus[0], cpus[1]);
}

/* --- shootdown: the writer's stale TLB entry must not outlive mprotect. */

static volatile unsigned long *page;
static atomic_ulong writes;
static atomic_int faulted;
static atomic_int writer_cpu;

static sigjmp_buf writer_out;

static void on_segv(int sig) {
    (void)sig;
    atomic_store(&faulted, 1);
    siglongjmp(writer_out, 1);
}

static void *writer(void *arg) {
    (void)arg;
    if (sigsetjmp(writer_out, 1)) return 0;
    atomic_store(&writer_cpu, cpu_now());
    for (;;) {
        page[0] = page[0] + 1;
        atomic_fetch_add(&writes, 1);
    }
    return 0;
}

static void *protector(void *arg) {
    (void)arg;
    if (cpu_now() == atomic_load(&writer_cpu)) fail("protector on the writer's vCPU");
    while (atomic_load(&writes) < WRITES_BEFORE) {}
    if (mprotect((void *)page, 4096, PROT_READ) != 0) fail("mprotect");
    unsigned long first = page[0];
    struct timespec pause = {0, 50 * 1000 * 1000};
    nanosleep(&pause, 0);
    unsigned long later = page[0];
    if (later != first) fail("a write landed after mprotect returned");
    return 0;
}

static void shootdown(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_segv;
    if (sigaction(SIGSEGV, &sa, 0) != 0) fail("sigaction");
    void *p = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (p == MAP_FAILED) fail("mmap");
    page = p;
    atomic_store(&writer_cpu, -1);
    pthread_t w, m;
    start(&w, writer, 0);
    while (atomic_load(&writer_cpu) < 0) {}
    start(&m, protector, 0);
    join(m);
    join(w);
    if (!atomic_load(&faulted)) fail("the writer never faulted");
    printf("smp: shootdown ok\n");
}

/* --- truncate: a reader in another process, never in the kernel, must lose
 * its TLB entry for a memfd page before ftruncate returns and lets the page
 * be used again. */

#define PATTERN 0x5a5a5a5a5a5a5a5aUL
#define REUSED 64

struct report {
    atomic_ulong reads;
    atomic_int cpu;
};

static const struct timespec SETTLE = {0, 50 * 1000 * 1000};

static void on_bus(int sig) {
    (void)sig;
    _exit(0);
}

static void *shared(size_t size, int fd) {
    void *p = mmap(0, size, PROT_READ | PROT_WRITE, fd < 0 ? MAP_SHARED | MAP_ANONYMOUS : MAP_SHARED, fd, 0);
    if (p == MAP_FAILED) fail("mmap");
    return p;
}

/* Where the vCPUs take turns a forked process starts on its parent's
 * vCPU, so both are kept to a vCPU of their own: the reader's TLB entry is
 * on another vCPU however the host runs them. */
static void truncated(void) {
    cpu_set_t all;
    if (sched_getaffinity(0, sizeof all, &all) != 0) fail("sched_getaffinity");
    int home = cpu_now();
    keep_to(home);
    struct report *seen = shared(4096, -1);
    atomic_store(&seen->cpu, -1);
    int fd = memfd_create("smp", 0);
    if (fd < 0 || ftruncate(fd, 4096) != 0) fail("memfd");
    volatile unsigned long *word = shared(4096, fd);
    *word = PATTERN;
    pid_t child = fork();
    if (child < 0) fail("fork");
    if (child == 0) {
        keep_to((home + 1) % WORKERS);
        if (signal(SIGBUS, on_bus) == SIG_ERR) _exit(2);
        if (*word != PATTERN) _exit(3);
        atomic_store(&seen->cpu, cpu_now());
        for (;;) {
            if (*word != PATTERN) _exit(4);
            atomic_fetch_add(&seen->reads, 1);
        }
    }
    while (atomic_load(&seen->reads) < WRITES_BEFORE)
        if (waitpid(child, 0, WNOHANG) == child) fail("the reader ended before its reads");
    if (atomic_load(&seen->cpu) == cpu_now()) fail("the reader on the truncater's vCPU");
    if (ftruncate(fd, 0) != 0) fail("ftruncate");
    unsigned long first = atomic_load(&seen->reads);
    memset(shared(REUSED * 4096, -1), 0xa5, REUSED * 4096);
    nanosleep(&SETTLE, 0);
    /* One read made before the page went may be counted after. */
    if (atomic_load(&seen->reads) > first + 1) {
        kill(child, SIGKILL);
        fail("a read of a truncated page after ftruncate returned");
    }
    int status;
    if (waitpid(child, &status, 0) != child) fail("waitpid");
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) fail("the reader did not end by SIGBUS");
    if (sched_setaffinity(0, sizeof all, &all) != 0) fail("sched_setaffinity");
    printf("smp: truncate ok\n");
}

/* --- fork: a thread that writes on another vCPU while its process forks
 * must write to its own copy of the page from then on. The parent stores
 * nothing until the child is done: its first store would copy a page, whose
 * shootdown would hide a missing one. A host tick on the writer's vCPU hides
 * it too, so only some of the FORKS rounds can catch one. */

#define FORKS 100
#define FORK_SPINS 1000000UL

struct outcome {
    atomic_int done;
    atomic_int leaked;
};

static atomic_ulong *counter;
static atomic_int counting;

static void *count(void *arg) {
    (void)arg;
    atomic_store(&writer_cpu, cpu_now());
    while (atomic_load(&counting)) atomic_fetch_add(counter, 1);
    return 0;
}

/* fork; the parent then waits for *done in registers alone. */
static long fork_and_watch(atomic_int *done) {
    long pid = SYS_fork;
    __asm__ volatile(
        "syscall\n"
        "testq %%rax, %%rax\n"
        "jle 2f\n"
        "1: pause\n"
        "cmpl $0, (%1)\n"
        "je 1b\n"
        "2:\n"
        : "+a"(pid)
        : "r"(done)
        : "rcx", "r11", "cc", "memory");
    return pid;
}

static void forked(void) {
    pthread_t th;
    struct outcome *seen = shared(4096, -1);
    counter = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (counter == MAP_FAILED) fail("mmap");
    atomic_store(&counting, 1);
    start(&th, count, 0);
    while (atomic_load(counter) < WRITES_BEFORE) {}
    if (atomic_load(&writer_cpu) == cpu_now()) fail("the counter on main's vCPU");
    for (int r = 0; r < FORKS; r++) {
        unsigned long before = atomic_load(counter);
        while (atomic_load(counter) < before + WRITES_BEFORE) {}
        atomic_store(&seen->done, 0);
        long child = fork_and_watch(&seen->done);
        if (child < 0) fail("fork");
        if (child == 0) {
            unsigned long first = atomic_load(counter);
            burn(FORK_SPINS);
            if (atomic_load(counter) != first) atomic_fetch_add(&seen->leaked, 1);
            atomic_store(&seen->done, 1);
            _exit(0);
        }
        if (waitpid((pid_t)child, 0, 0) != child) fail("waitpid");
    }
    atomic_store(&counting, 0);
    join(th);
    if (atomic_load(&seen->leaked)) fail("a thread's write after fork reached the child");
    printf("smp: fork ok\n");
}

/* --- work: WORKERS CPU-bound workers at once, timed. */

static int worker_cpu[WORKERS];
static long worker_us[WORKERS];

static void *spin(void *arg) {
    long id = (long)arg;
    long t0 = now_ns();
    if (id < WORKERS) worker_cpu[id] = cpu_now();
    unsigned long x = (unsigned long)id | 1;
    for (unsigned long i = 0; i < WORK; i++) {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
    }
    if (x == 0) fail("xorshift reached zero");
    if (id < WORKERS) worker_us[id] = (now_ns() - t0) / 1000;
    return 0;
}

/* The workers' wall time in us, the best of REPS runs. The untimed
 * first run pays for the emulator translating the loop. */
static void work(long vcpus) {
    pthread_t th[WORKERS];
    start(&th[0], spin, (void *)WORKERS);
    join(th[0]);
    long best = 0;
    for (int r = 0; r < REPS; r++) {
        long t0 = now_ns();
        for (long i = 0; i < WORKERS; i++) start(&th[i], spin, (void *)i);
        for (long i = 0; i < WORKERS; i++) join(th[i]);
        long took = (now_ns() - t0) / 1000;
        if (took <= 0) fail("clock");
        if (r == 0 || took < best) best = took;
        printf("smp: workers");
        for (long i = 0; i < WORKERS; i++) printf(" %d:%ld", worker_cpu[i], worker_us[i] / 1000);
        printf("\n");
    }
    printf("smp: work %ld %d %ld\n", vcpus, WORKERS, best);
}

/* --- idle: a shootdown's IPI that finds its vCPU already in the kernel,
 * on its way to sleep, must not keep it awake. Each round the sleeper heads
 * for its futex AIM_STEP loops later into the other thread's SHOOTDOWNS, so
 * some rounds meet an IPI on the way in. It is then left asleep for
 * IDLE_SPINS loops, long enough for a vCPU that spins to show. */

#define IDLE_ROUNDS 100
#define SHOOTDOWNS 6
#define AIM_STEP 600
#define IDLE_SPINS 10000000UL

static atomic_int idle_go;
static atomic_int idle_woke;

static void *sleeper(void *arg) {
    (void)arg;
    if (cpu_now() == 0) fail("the sleeper on main's vCPU");
    for (int r = 1; r <= IDLE_ROUNDS; r++) {
        while (atomic_load(&idle_go) < 2 * r - 1) {}
        burn((unsigned long)r * AIM_STEP);
        while (atomic_load(&idle_go) == 2 * r - 1) futex_wait(&idle_go, 2 * r - 1);
        atomic_store(&idle_woke, r);
    }
    return 0;
}

static void idle(void) {
    void *p = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (p == MAP_FAILED) fail("mmap");
    *(volatile char *)p = 1;
    pthread_t th;
    start(&th, sleeper, 0);
    for (int r = 1; r <= IDLE_ROUNDS; r++) {
        atomic_store(&idle_go, 2 * r - 1);
        for (int i = 0; i < SHOOTDOWNS; i++)
            if (mprotect(p, 4096, i % 2 ? PROT_READ | PROT_WRITE : PROT_READ) != 0) fail("mprotect");
        burn(IDLE_SPINS);
        atomic_store(&idle_go, 2 * r);
        futex_wake(&idle_go);
        while (atomic_load(&idle_woke) != r) {}
    }
    join(th);
    printf("smp: idle %d\n", IDLE_ROUNDS);
}

/* --- slice: the slice timer is armed while one of two threads runs, and
 * runs out while both are blocked and their vCPU sleeps. Each then spins
 * until it has seen the other run, with nothing but the next slice to stop
 * it. Main keeps to vCPU 0 and they to vCPU 1: an idle vCPU takes a thread
 * that waits behind another. */

#define SLICE_ROUNDS 100

static atomic_int slice_go;
static atomic_int slice_blocked;
static atomic_int slice_ran[2];

static void *slicer(void *arg) {
    int me = (int)(long)arg;
    keep_to(1);
    for (int r = 1; r <= SLICE_ROUNDS; r++) {
        atomic_fetch_add(&slice_blocked, 1);
        while (atomic_load(&slice_go) < r) futex_wait(&slice_go, r - 1);
        atomic_store(&slice_ran[me], r);
        while (atomic_load(&slice_ran[1 - me]) < r) {}
    }
    return 0;
}

static void slice(void) {
    pthread_t th[2];
    keep_to(0);
    start(&th[0], slicer, (void *)0L);
    start(&th[1], slicer, (void *)1L);
    for (int r = 1; r <= SLICE_ROUNDS; r++) {
        while (atomic_load(&slice_blocked) != 2 * r) {}
        burn(IDLE_SPINS);
        atomic_store(&slice_go, r);
        syscall(SYS_futex, &slice_go, FUTEX_WAKE_PRIVATE, 2, 0, 0, 0);
    }
    join(th[0]);
    join(th[1]);
    printf("smp: slice %d\n", SLICE_ROUNDS);
}

/* --- touch: every vCPU faults on one absent page at once. The first to get
 * into the kernel backs it, and the others' faults are then stale. */

#define TOUCHES 2000
#define TOUCH_BYTES 8192

static unsigned char *_Atomic touch_map;
static atomic_int touch_round;
static atomic_int touch_done;

/* Spins before a wait for the touch's next step sleeps on a futex. Where
 * the vCPUs run at once the step comes within the spin, so the faults still
 * meet; where they take turns a spinning vCPU holds the CPU the others need,
 * and 2000 rounds of that are a minute with no output. */
#define TOUCH_SPINS 100000

static void await(atomic_int *word, int want) {
    for (int i = 0; i < TOUCH_SPINS; i++)
        if (atomic_load(word) == want) return;
    int v;
    while ((v = atomic_load(word)) != want) futex_wait(word, v);
}

/* Run from `code`, a page of zeros (each pair `add %al, (%rax)`) and then a
 * `ret`, with rax the address of a byte of our own. */
static void run_zeros(const unsigned char *code) {
    unsigned char own = 0;
    unsigned char *at = &own;
    __asm__ volatile("call *%1" : "+a"(at) : "r"(code) : "memory", "cc");
}

static void *toucher(void *arg) {
    (void)arg;
    for (int r = 1; r <= TOUCHES; r++) {
        await(&touch_round, r);
        unsigned char *map = atomic_load(&touch_map);
        if (r % 2 == 0 && *(volatile unsigned char *)map != 0) fail("an untouched page is not zeros");
        run_zeros(map);
        atomic_fetch_add(&touch_done, 1);
        futex_wake(&touch_done);
    }
    return 0;
}

static void touched(void) {
    pthread_t th[WORKERS - 1];
    if (signal(SIGSEGV, SIG_DFL) == SIG_ERR) fail("signal");
    for (int i = 0; i < WORKERS - 1; i++) start(&th[i], toucher, 0);
    for (int r = 1; r <= TOUCHES; r++) {
        unsigned char *map = mmap(0, TOUCH_BYTES, PROT_READ | PROT_WRITE | PROT_EXEC,
                                  MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (map == MAP_FAILED) fail("mmap");
        map[TOUCH_BYTES / 2] = 0xc3;
        atomic_store(&touch_map, map);
        atomic_store(&touch_done, 0);
        atomic_store(&touch_round, r);
        futex_wake_all(&touch_round);
        run_zeros(map);
        await(&touch_done, WORKERS - 1);
        if (munmap(map, TOUCH_BYTES) != 0) fail("munmap");
    }
    for (int i = 0; i < WORKERS - 1; i++) join(th[i]);
    printf("smp: touch ok\n");
}

static void spread(void) {
    printf("smp: spread");
    for (long i = 0; i < WORKERS; i++) printf(" %d", worker_cpu[i]);
    printf("\n");
    for (long i = 0; i < WORKERS; i++)
        for (long j = i + 1; j < WORKERS; j++)
            if (worker_cpu[i] == worker_cpu[j]) fail("two workers on one vCPU");
}

int main(int argc, char **argv) {
    setvbuf(stdout, 0, _IONBF, 0);
    long vcpus = sysconf(_SC_NPROCESSORS_ONLN);
    if (vcpus < 1) fail("vCPU count");
    if (argc > 1 && strcmp(argv[1], "work") == 0) {
        work(vcpus);
        printf("smp: done\n");
        return 0;
    }
    if (argc > 1 && strcmp(argv[1], "idle") == 0) {
        if (vcpus != 2) fail("vCPU count");
        idle();
        printf("smp: done\n");
        return 0;
    }
    if (argc > 1 && strcmp(argv[1], "slice") == 0) {
        if (vcpus != 2) fail("vCPU count");
        slice();
        printf("smp: done\n");
        return 0;
    }
    if (vcpus != WORKERS) fail("vCPU count");
    ping_pong();
    shootdown();
    truncated();
    forked();
    touched();
    work(vcpus);
    spread();
    printf("smp: done\n");
    return 0;
}
