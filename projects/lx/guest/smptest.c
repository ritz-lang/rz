/* smptest: one process's threads on every vCPU at once.
 *
 * lx runs it on a host with a runner CPU per vCPU, so its vCPUs run at
 * once and each new thread takes the next vCPU. One line per check:
 *
 *   smp: futex N A B         N futex round trips between vCPUs A and B
 *   smp: shootdown ok        a page made read-only by one thread stops the
 *                            other vCPU's writes before mprotect returns
 *   smp: spread A B ...      the scale check's workers ran on vCPUs A, B, ...
 *   smp: scale P A B         one worker per vCPU at once, each with one
 *                            worker's work, took P per mille of one worker's
 *                            time (1000 scales perfectly, 1000 per worker
 *                            not at all); A and B are those times in ms
 *   smp: done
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
#define MAX_WORKERS 64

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

/* --- spread and scale: a worker per vCPU at once against one alone. */

static int worker_cpu[MAX_WORKERS];

static void *spin(void *arg) {
    long id = (long)arg;
    if (id < MAX_WORKERS) worker_cpu[id] = cpu_now();
    unsigned long x = (unsigned long)id | 1;
    for (unsigned long i = 0; i < WORK; i++) {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
    }
    if (x == 0) fail("xorshift reached zero");
    return 0;
}

static void scale(void) {
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    if (n < 2 || n > MAX_WORKERS) fail("vCPU count");
    pthread_t th[MAX_WORKERS];
    /* Untimed: the first run pays for the emulator translating the loop. */
    start(&th[0], spin, (void *)MAX_WORKERS);
    join(th[0]);
    long t0 = now_ns();
    start(&th[0], spin, (void *)MAX_WORKERS);
    join(th[0]);
    long one = now_ns() - t0;
    t0 = now_ns();
    for (long i = 0; i < n; i++) start(&th[i], spin, (void *)i);
    for (long i = 0; i < n; i++) join(th[i]);
    long all = now_ns() - t0;
    if (one <= 0) fail("clock");
    printf("smp: spread");
    for (long i = 0; i < n; i++) printf(" %d", worker_cpu[i]);
    printf("\n");
    for (long i = 0; i < n; i++)
        for (long j = i + 1; j < n; j++)
            if (worker_cpu[i] == worker_cpu[j]) fail("two workers on one vCPU");
    printf("smp: scale %ld %ld %ld\n", all * 1000 / one, one / 1000000, all / 1000000);
}

int main(void) {
    setvbuf(stdout, 0, _IONBF, 0);
    ping_pong();
    shootdown();
    scale();
    printf("smp: done\n");
    return 0;
}
