/* smptest: one process's threads on every vCPU at once.
 *
 * lx runs it on a host with a runner CPU per vCPU, so its vCPUs run at
 * once and each new thread takes the next vCPU. One line per check:
 *
 *   smp: futex N A B         N futex round trips between vCPUs A and B
 *   smp: shootdown ok        a page made read-only by one thread stops the
 *                            other vCPU's writes before mprotect returns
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

/* --- ping-pong: two workers on two vCPUs hand a futex word back and forth. */

static atomic_int turn;
static int cpus[2];

static void futex_wait(atomic_int *word, int val) {
    syscall(SYS_futex, word, FUTEX_WAIT_PRIVATE, val, 0, 0, 0);
}

static void futex_wake(atomic_int *word) {
    syscall(SYS_futex, word, FUTEX_WAKE_PRIVATE, 1, 0, 0, 0);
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

static void burn(unsigned long loops) {
    for (unsigned long i = 0; i < loops; i++) __asm__ volatile("" ::: "memory");
}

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
 * it. */

#define SLICE_ROUNDS 100

static atomic_int slice_go;
static atomic_int slice_blocked;
static atomic_int slice_ran[2];

static void *slicer(void *arg) {
    int me = (int)(long)arg;
    if (cpu_now() == 0) fail("a slice thread on main's vCPU");
    for (int r = 1; r <= SLICE_ROUNDS; r++) {
        atomic_fetch_add(&slice_blocked, 1);
        while (atomic_load(&slice_go) < r) futex_wait(&slice_go, r - 1);
        atomic_store(&slice_ran[me], r);
        while (atomic_load(&slice_ran[1 - me]) < r) {}
    }
    return 0;
}

static void *bystander(void *arg) {
    (void)arg;
    return 0;
}

static void slice(void) {
    pthread_t skip, th[2];
    start(&th[0], slicer, (void *)0L);
    start(&skip, bystander, 0);         /* takes main's vCPU, the next in turn */
    start(&th[1], slicer, (void *)1L);
    for (int r = 1; r <= SLICE_ROUNDS; r++) {
        while (atomic_load(&slice_blocked) != 2 * r) {}
        burn(IDLE_SPINS);
        atomic_store(&slice_go, r);
        syscall(SYS_futex, &slice_go, FUTEX_WAKE_PRIVATE, 2, 0, 0, 0);
    }
    join(skip);
    join(th[0]);
    join(th[1]);
    printf("smp: slice %d\n", SLICE_ROUNDS);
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
    work(vcpus);
    spread();
    printf("smp: done\n");
    return 0;
}
