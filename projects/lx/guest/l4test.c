#define _GNU_SOURCE
/* Static musl pthread: mutex, cond, join, a futex ping-pong, a blocked read, and many threads' guard pages. */
#include <pthread.h>
#include <sched.h>
#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <sys/wait.h>
#include <sys/time.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <unistd.h>
#include <time.h>
#include <sys/sendfile.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <ucontext.h>
#include <poll.h>

#define FUTEX_WAIT 0
#define FUTEX_WAKE 1
#define FUTEX_PRIVATE 128

static void wr(const char *s) {
    unsigned long n = 0;
    while (s[n] != 0) {
        n++;
    }
    if (n > 0) {
        write(1, s, n);
    }
}

static void wr_u(unsigned long long v) {
    char tmp[32];
    int n = 0;
    if (v == 0) {
        wr("0");
        return;
    }
    while (v != 0 && n < 32) {
        tmp[n] = (char)('0' + (v % 10));
        v /= 10;
        n++;
    }
    while (n > 0) {
        n--;
        write(1, &tmp[n], 1);
    }
}

static unsigned long long rdtsc(void) {
    unsigned int lo;
    unsigned int hi;
    __asm__ __volatile__("rdtsc" : "=a"(lo), "=d"(hi));
    return ((unsigned long long)hi << 32) | lo;
}

static int futex(int *addr, int op, int val) {
    return (int)syscall(SYS_futex, addr, op, val, 0, 0, 0);
}

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
enum { WORKERS = 4, ROUNDS = 1000 };
static pthread_cond_t cv[WORKERS];
static int steps;
static unsigned placement[WORKERS];
static int go;
static int turn;
static unsigned long long cycles;

static void *sync_worker(void *arg) {
    int id = (int)(intptr_t)arg;
    unsigned cpu;
    if (syscall(SYS_getcpu, &cpu, 0, 0) || cpu >= WORKERS) _exit(21);
    placement[id] = 1u << cpu;
    for (int i = 0; i < ROUNDS; i++) {
        if (pthread_mutex_lock(&mu)) _exit(2);
        while (steps % WORKERS != id) {
            if (pthread_cond_wait(&cv[id], &mu)) _exit(3);
        }
        steps++;
        if (pthread_cond_signal(&cv[steps % WORKERS])) _exit(4);
        if (pthread_mutex_unlock(&mu)) _exit(5);
    }
    return 0;
}

static void *pong(void *arg) {
    int me = (int)(intptr_t)arg;
    unsigned long long t0 = 0;
    int i;
    while (__atomic_load_n(&go, __ATOMIC_ACQUIRE) == 0) {
        futex(&go, FUTEX_WAIT | FUTEX_PRIVATE, 0);
    }
    if (me == 0) {
        t0 = rdtsc();
    }
    for (i = 0; i < 1000; i++) {
        for (;;) {
            int seen = __atomic_load_n(&turn, __ATOMIC_ACQUIRE);
            if (seen == me) {
                break;
            }
            futex(&turn, FUTEX_WAIT | FUTEX_PRIVATE, seen);
        }
        __atomic_store_n(&turn, 1 - me, __ATOMIC_RELEASE);
        futex(&turn, FUTEX_WAKE | FUTEX_PRIVATE, 1);
    }
    if (me == 0) {
        /* The final reply completes the last measured round trip. */
        while (__atomic_load_n(&turn, __ATOMIC_ACQUIRE) != 0) {
            futex(&turn, FUTEX_WAIT | FUTEX_PRIVATE, 1);
        }
        cycles = rdtsc() - t0;
    }
    return 0;
}

static void *other(void *arg) {
    (void)arg;
    wr("l4: other\n");
    return 0;
}

static void start(pthread_t *th, void *(*fn)(void *), void *arg) {
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, 65536);
    if (pthread_create(th, &attr, fn, arg)) _exit(6);
    pthread_attr_destroy(&attr);
}

static volatile sig_atomic_t received;
static volatile int spin_until_set;

/* Spins without a syscall: only the slice timer takes the vCPU back. */
static void *spinner(void *arg) {
    (void)arg;
    while (!spin_until_set) {}
    return 0;
}

/* A task that never makes a syscall is still preempted: a sleeping thread
 * wakes beside it, and a timer signal reaches a busy child. */
static int preemption(void) {
    pthread_t th;
    start(&th, spinner, 0);
    struct timespec nap = { .tv_nsec = 20000000 };
    if (nanosleep(&nap, 0)) return 55;
    spin_until_set = 1;
    if (pthread_join(th, 0)) return 56;
    pid_t child = fork();
    if (child < 0) return 57;
    if (child == 0) {
        struct itimerval t = { .it_value = { .tv_usec = 10000 } };
        if (setitimer(ITIMER_REAL, &t, NULL)) _exit(58);
        for (;;) {}
    }
    int status;
    if (waitpid(child, &status, 0) != child ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGALRM) return 59;
    wr("l4: preempted ok\n");
    return 0;
}

static void handle_signal(int sig) {
    received = sig;
}

static int check_handlers(void) {
    struct sigaction act = { .sa_handler = handle_signal }, old;
    if (sigaction(SIGUSR1, &act, NULL) || sigaction(SIGUSR1, NULL, &old)) return 24;
    if (old.sa_handler != handle_signal) return 25;
    if (raise(SIGUSR1) || received != SIGUSR1) return 26;
    if (sigaction(SIGALRM, &act, NULL)) return 27;
    struct itimerval t = { .it_value = { .tv_usec = 10000 } };
    if (setitimer(ITIMER_REAL, &t, NULL)) return 28;
    for (int i = 0; i < 100000 && received != SIGALRM; ++i) syscall(SYS_getpid);
    if (received != SIGALRM) return 29;
    wr("l4: signal return ok\n");
    return 0;
}

static volatile sig_atomic_t moved;

/* Returns 1 once `moved` is set, or 42 when resumed at moved_here. */
int wait_moved(void);
extern const char moved_here[];
__asm__(
    ".text\n"
    "wait_moved:\n"
    "1: mov moved(%rip), %ecx\n"
    "   test %ecx, %ecx\n"
    "   jz 1b\n"
    "   mov $1, %eax\n"
    "   ret\n"
    ".globl moved_here\n"
    "moved_here:\n"
    "   mov $42, %eax\n"
    "   ret\n");

static void move_context(int sig, siginfo_t *info, void *context) {
    (void)info;
    ucontext_t *uc = context;
    uc->uc_mcontext.gregs[REG_RIP] = (greg_t)(uintptr_t)moved_here;
    sigaddset(&uc->uc_sigmask, SIGUSR2);
    moved = sig;
}

/* A handler's changes to its ucontext are what it returns to: the
 * instruction pointer and the signal mask. */
static int handler_context(void) {
    struct sigaction act = { .sa_sigaction = move_context, .sa_flags = SA_SIGINFO };
    if (sigaction(SIGALRM, &act, NULL)) return 58;
    struct itimerval t = { .it_value = { .tv_usec = 10000 } };
    if (setitimer(ITIMER_REAL, &t, NULL)) return 59;
    if (wait_moved() != 42) return 60;
    sigset_t mask;
    if (sigprocmask(SIG_SETMASK, NULL, &mask) || !sigismember(&mask, SIGUSR2)) return 61;
    sigdelset(&mask, SIGUSR2);
    if (sigprocmask(SIG_SETMASK, &mask, NULL)) return 62;
    wr("l4: handler context ok\n");
    return 0;
}

static int never[2];

static void *blocked_reader(void *arg) {
    (void)arg;
    char c;
    read(never[0], &c, 1);
    return 0;
}

/* Four hundred threads each leave a guard page below their stack, and code
   can still be mapped beside them: lxk keeps a protection row for each. */
#define GUARDED 400
static int guard_gate;

static void *guarded(void *arg) {
    while (__atomic_load_n(&guard_gate, __ATOMIC_ACQUIRE) == 0)
        syscall(SYS_futex, &guard_gate, FUTEX_WAIT | FUTEX_PRIVATE, 0, 0, 0, 0);
    return arg;
}

static int guards_beside_code(void) {
    static pthread_t th[GUARDED];
    int made = 0;
    int bad = 0;
    while (made < GUARDED && pthread_create(&th[made], 0, guarded, 0) == 0) made++;
    if (made < GUARDED) bad = 170;
    void *code = mmap(NULL, 1 << 20, PROT_READ | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (!bad && code == MAP_FAILED) bad = 171;
    __atomic_store_n(&guard_gate, 1, __ATOMIC_RELEASE);
    syscall(SYS_futex, &guard_gate, FUTEX_WAKE | FUTEX_PRIVATE, 0x7fffffff, 0, 0, 0);
    for (int i = 0; i < made; i++)
        if (pthread_join(th[i], 0) && !bad) bad = 172;
    if (code != MAP_FAILED && munmap(code, 1 << 20) && !bad) bad = 173;
    if (!bad) wr("l4: guards ok\n");
    return bad;
}

/* pthread_cancel ends a thread blocked in a cancellation point. */
static int cancel_blocked(void) {
    pthread_t th;
    void *end;
    if (pipe(never)) return 63;
    start(&th, blocked_reader, 0);
    struct timespec nap = { .tv_nsec = 20000000 };
    if (nanosleep(&nap, 0)) return 64;
    if (pthread_cancel(th) || pthread_join(th, &end)) return 65;
    if (end != PTHREAD_CANCELED) return 66;
    close(never[0]);
    close(never[1]);
    wr("l4: cancelled ok\n");
    return 0;
}

static int answered;

/* Spins until `answered`, or for 40 seconds, and returns which. */
static void *await_answer(void *arg) {
    struct timespec now, start;
    clock_gettime(CLOCK_MONOTONIC, &start);
    do {
        for (int i = 0; i < 1000000; i++) {
            if (__atomic_load_n(&answered, __ATOMIC_ACQUIRE)) return arg;
        }
        clock_gettime(CLOCK_MONOTONIC, &now);
    } while (now.tv_sec - start.tv_sec < 40);
    return 0;
}

/* The host answers a socket call while another thread keeps the caller's
 * CPU busy. Any answer will do: a guest without a network gets an error. */
static int busy_sibling(void) {
    pthread_t th;
    void *in_time;
    cpu_set_t all, one;
    CPU_ZERO(&one);
    CPU_SET(0, &one);
    if (sched_getaffinity(0, sizeof all, &all) || sched_setaffinity(0, sizeof one, &one)) return 67;
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd < 0) return 68;
    start(&th, await_answer, &answered);
    struct sockaddr_in to = { .sin_family = AF_INET, .sin_port = htons(9) };
    to.sin_addr.s_addr = htonl(0x0a000202);
    (void)sendto(fd, "x", 1, 0, (struct sockaddr *)&to, sizeof to);
    __atomic_store_n(&answered, 1, __ATOMIC_RELEASE);
    if (pthread_join(th, &in_time) || !in_time) return 69;
    close(fd);
    if (sched_setaffinity(0, sizeof all, &all)) return 70;
    wr("l4: busy sibling ok\n");
    return 0;
}

/* --- stall: `l4test stall`, with stdout a pipe nobody drains yet, stdin a
 * pipe with nothing in it, and stderr the terminal. A handler first cuts one
 * write to the full pipe short. Then one thread is stuck in a write, one in
 * a poll, and main still sleeps and makes host calls. The
 * driver feeds stdin only after `l4: ran on` and drains stdout only after
 * `l4: fed ok`, so nothing but its own input can end the poll. */
enum { STALL_BYTES = 256 * 1024, HOST_CALLS = 200 };
static char flood[STALL_BYTES];
static ssize_t flooded;

static void on_alarm(int sig) { (void)sig; }

/* A handler that runs while a write waits with some of its bytes written
 * ends the write there, SA_RESTART or not: how many those were. */
static ssize_t interrupted_write(void) {
    struct sigaction act = { .sa_handler = on_alarm, .sa_flags = SA_RESTART };
    struct itimerval soon = { .it_value = { .tv_usec = 200000 } };
    if (sigaction(SIGALRM, &act, 0) || setitimer(ITIMER_REAL, &soon, 0)) return -1;
    return write(1, flood, sizeof flood);
}

/* Writes what the interrupted write left, each time as two segments: one
 * that waits must not make the call repeat the one before it. */
static void *stuck_writer(void *arg) {
    size_t sent = (size_t)arg;
    while (sent < sizeof flood) {
        size_t left = sizeof flood - sent, head = left < 1000 ? left : 1000;
        struct iovec parts[2] = {
            { .iov_base = flood + sent, .iov_len = head },
            { .iov_base = flood + sent + head, .iov_len = left - head },
        };
        ssize_t n = writev(1, parts, 2);
        if (n <= 0) return 0;
        sent += n;
        __atomic_store_n(&flooded, sent, __ATOMIC_RELEASE);
    }
    return 0;
}

static void *stuck_poller(void *arg) {
    char got[4] = {0};
    /* The write end never has input, and must not cost the other its wait. */
    struct pollfd in[2] = { { .fd = 1, .events = POLLIN }, { .fd = 0, .events = POLLIN } };
    if (poll(in, 2, -1) != 1 || in[0].revents || !(in[1].revents & POLLIN)) return 0;
    if (read(0, got, sizeof got) != sizeof got || memcmp(got, "abcd", 4)) return 0;
    return arg;
}

static long elapsed_us(const struct timespec *from) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (now.tv_sec - from->tv_sec) * 1000000L + (now.tv_nsec - from->tv_nsec) / 1000;
}

static int stall(void) {
    pthread_t writer, poller;
    void *polled;
    struct timespec nap = { .tv_nsec = 200000000 }, from;
    struct stat root;
    char noise[8];
    memset(flood, 'x', sizeof flood);
    if (read(1, noise, sizeof noise) != -1 || errno != EBADF) return 77;
    ssize_t sent = interrupted_write();
    if (sent <= 0 || sent >= STALL_BYTES) return 76;
    start(&writer, stuck_writer, (void *)sent);
    start(&poller, stuck_poller, flood);
    if (nanosleep(&nap, 0)) return 71;
    clock_gettime(CLOCK_MONOTONIC, &from);
    for (int i = 0; i < HOST_CALLS; i++) {
        if (stat("/", &root)) return 72;
    }
    long spent = elapsed_us(&from);
    if (__atomic_load_n(&flooded, __ATOMIC_ACQUIRE)) return 73;
    dprintf(2, "l4: host call us %ld\n", spent / HOST_CALLS);
    dprintf(2, "l4: ran on\n");
    if (pthread_join(poller, &polled) || !polled) return 74;
    dprintf(2, "l4: fed ok\n");
    if (pthread_join(writer, 0) || flooded != STALL_BYTES) return 75;
    dprintf(2, "l4: unstuck ok\n");
    return 0;
}

/* --- disk: `l4test disk FILE`, FILE on a slow disk. While one thread writes
 * and syncs, or reads what no cache holds, another computes and then makes
 * host calls: neither may wait for the disk. Then the threads share one
 * descriptor, with signals arriving, and no byte may be lost, repeated or
 * torn. */
enum {
    DISK_BLOCK = 4096, DISK_BLOCKS = 6144,          /* past the host's cache */
    STRIDE = 32,                                    /* the file system reads 128 KiB at once */
    RECORDS = 6, RECORD = 70000,                    /* longer than one host call moves */
    EXITS = 30,
    CALLS = 4,                                      /* outlives_threads' threaded calls */
    SENT = 40,                                      /* blocks */
    FILL_SAID = 1024,                               /* blocks between the fill's lines */
    SPIN_US = 2000000, LATE_MAX = 25,               /* percent */
    SLICE_US = 500000,                              /* SPIN_US in four, each side */
    /* Disk ops beside the computing loop, as a percent of those with it
     * asleep: under it the loop starves the io thread. */
    OPS_SHARE = 33,
    /* The disk makes 50 transfers a second and a sync or a read takes two or
     * more, 40 ms. The CPU a read costs the host, checking 128 KiB under
     * emulation, is a gap too, of about 10 ms: not one this counts. */
    GAP_US = 20000,
};
static const char *disk_path;
static int disk_stop, disk_failed;
static long disk_ops;
/* When disk_steps began. Each step, and the rounds of the long ones, say how
 * far in they are: a serial log that stops names where, and the gaps time
 * each, which keeps the boot's silence limit for a guest that is stuck. */
static struct timespec disk_from;

/* The io thread stops between calls while `disk_pause` is set: `disk_idle`
 * says its call in flight has ended and it waits, not spinning. */
static pthread_mutex_t disk_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t disk_cv = PTHREAD_COND_INITIALIZER;
static int disk_pause, disk_idle;

/* The io thread, between two calls: wait out a pause. */
static void disk_wait_paused(void) {
    pthread_mutex_lock(&disk_mu);
    while (disk_pause && !__atomic_load_n(&disk_stop, __ATOMIC_ACQUIRE)) {
        if (!disk_idle) disk_idle = 1, pthread_cond_broadcast(&disk_cv);
        pthread_cond_wait(&disk_cv, &disk_mu);
    }
    disk_idle = 0;
    pthread_mutex_unlock(&disk_mu);
}

/* The io thread, ending: a pause asked for now must not wait on it. */
static void disk_gone(void) {
    pthread_mutex_lock(&disk_mu);
    disk_idle = 1;
    pthread_cond_broadcast(&disk_cv);
    pthread_mutex_unlock(&disk_mu);
}

/* Pause the io thread, once its call in flight has ended, or resume it. */
static void disk_set_paused(int pause) {
    pthread_mutex_lock(&disk_mu);
    disk_pause = pause;
    pthread_cond_broadcast(&disk_cv);
    while (pause && !disk_idle) pthread_cond_wait(&disk_cv, &disk_mu);
    pthread_mutex_unlock(&disk_mu);
}

/* This run's noise, odd. The host keeps file records by their hash, so the
 * blocks of a run before this one in the boot would be in its cache. A program
 * this one runs inherits it. */
static unsigned long noise;
static int noise_start(void) {
    const char *given = getenv("L4_NOISE");
    char text[24];
    if (given) noise = strtoul(given, 0, 10);
    else if (getrandom(&noise, sizeof noise, 0) != sizeof noise) return 0;
    noise |= 1;
    snprintf(text, sizeof text, "%lu", noise);
    return !setenv("L4_NOISE", text, 1);
}

/* Block `n`: noise, which the host cannot compress and so cache whole. */
static void disk_fill(char *block, long n) {
    unsigned long x = noise + 2 * (unsigned long)n;         /* odd, so never 0 */
    for (int i = 0; i < DISK_BLOCK; i += sizeof x) {
        x ^= x << 13, x ^= x >> 7, x ^= x << 17;
        memcpy(block + i, &x, sizeof x);
    }
}

static void *disk_syncer(void *arg) {
    static char block[DISK_BLOCK];
    int fd = open(disk_path, O_RDWR);
    (void)arg;
    if (fd < 0) disk_failed = 1;
    for (;;) {
        disk_wait_paused();
        if (disk_failed || __atomic_load_n(&disk_stop, __ATOMIC_ACQUIRE)) break;
        long at = disk_ops % 16;
        disk_fill(block, at);
        if (pwrite(fd, block, sizeof block, at * DISK_BLOCK) != sizeof block || fsync(fd)) disk_failed = 2;
        disk_ops++;
    }
    close(fd);
    disk_gone();
    return 0;
}

static void *disk_reader(void *arg) {
    static char got[DISK_BLOCK], want[DISK_BLOCK];
    int fd = open(disk_path, O_RDONLY);
    (void)arg;
    if (fd < 0) disk_failed = 3;
    for (;;) {
        disk_wait_paused();
        if (disk_failed || __atomic_load_n(&disk_stop, __ATOMIC_ACQUIRE)) break;
        long n = disk_ops * STRIDE % DISK_BLOCKS;
        disk_fill(want, n);
        if (pread(fd, got, sizeof got, n * DISK_BLOCK) != sizeof got || memcmp(got, want, sizeof got)) disk_failed = 4;
        disk_ops++;
    }
    close(fd);
    disk_gone();
    return 0;
}

/* A loop that computes, or that makes host calls, for `us`: the time that
 * went in gaps longer than GAP_US between two turns, -1 when a call failed. */
static long late_us(int host_calls, long us, long *ran) {
    struct timespec from;
    struct stat root;
    long last = 0, late = 0;
    clock_gettime(CLOCK_MONOTONIC, &from);
    while (last < us) {
        if (host_calls && stat("/", &root)) return -1;
        long now = elapsed_us(&from);
        if (now - last > GAP_US) late += now - last;
        last = now;
    }
    *ran = last;
    return late;
}

/* What the computing loop's slices found: its late percent with the io
 * thread working and, its control at the same load, with it idle; and the
 * disk ops the io thread finished beside it and, with the loop asleep, alone. */
struct computing {
    long with_io, without, ops_beside, ops_alone;
};

/* The computing loop and the io thread, SLICE_US turns about through three:
 * both, the loop alone (the io thread idle), the io thread alone (the loop
 * asleep). SPIN_US of each. */
static struct computing computing_late(void) {
    enum { BOTH, LOOP, DISK, TURNS };
    long late[TURNS] = {0}, ran[TURNS] = {0}, ops[TURNS] = {0};
    for (long i = 0; i < TURNS * SPIN_US / SLICE_US; i++) {
        int turn = i % TURNS;
        disk_set_paused(turn == LOOP);
        long ops_from = __atomic_load_n(&disk_ops, __ATOMIC_ACQUIRE);
        if (turn == DISK) {
            struct timespec nap = {0, SLICE_US * 1000L};
            nanosleep(&nap, 0);
        } else {
            long slice;
            late[turn] += late_us(0, SLICE_US, &slice);
            ran[turn] += slice;
        }
        ops[turn] += __atomic_load_n(&disk_ops, __ATOMIC_ACQUIRE) - ops_from;
    }
    disk_set_paused(0);
    return (struct computing){
        .with_io = late[BOTH] * 100 / ran[BOTH], .without = late[LOOP] * 100 / ran[LOOP],
        .ops_beside = ops[BOTH], .ops_alone = ops[DISK],
    };
}

/* The calling loop's late percent with the io thread working and, its
 * control at the same load, idle: SLICE_US turns about, SPIN_US each side.
 * A host as loaded as the disk is slow makes both late, which the host's
 * check (harland tools/suite_checks.py) names INCONCLUSIVE. */
static int calling_late(long *with_io, long *without) {
    long late[2] = {0}, ran[2] = {0};
    for (long i = 0; i < 2 * SPIN_US / SLICE_US; i++) {
        int idle = i % 2;
        long slice;
        disk_set_paused(idle);
        long got = late_us(1, SLICE_US, &slice);
        if (got < 0) return -1;
        late[idle] += got, ran[idle] += slice;
    }
    disk_set_paused(0);
    *with_io = late[0] * 100 / ran[0];
    *without = late[1] * 100 / ran[1];
    return 0;
}

/* The guest's other threads beside `io`'s disk calls. The host judges both
 * loops' lateness, each against its control, from their lines; here, that
 * the computing loop left the io thread its share of the disk. `late_max` is
 * the percent late the host allows. */
static int runs_beside(const char *name, void *(*io)(void *), int late_max) {
    pthread_t th;
    disk_stop = 0;
    disk_ops = 0;
    disk_pause = disk_idle = 0;
    start(&th, io, 0);
    struct computing computing = computing_late();
    long with_io = 0, without = 0;
    int called = calling_late(&with_io, &without);
    __atomic_store_n(&disk_stop, 1, __ATOMIC_RELEASE);
    disk_set_paused(0);
    if (pthread_join(th, 0) || called) return 81;
    printf("l4: beside %s ops %ld beside the loop, %ld with it asleep, limit %d%%\n", name,
           computing.ops_beside, computing.ops_alone, OPS_SHARE);
    printf("l4: beside %s computing late %ld%% with I/O, %ld%% without, limit %d%%\n", name,
           computing.with_io, computing.without, late_max);
    printf("l4: beside %s calling late %ld%% with I/O, %ld%% without, limit %d%%\n", name, with_io, without, late_max);
    if (disk_failed) {
        printf("l4: %s failed at step %d\n", name, disk_failed);
        return 81;
    }
    if (!computing.ops_alone) {
        printf("l4: %s: no op finished in %ld ms with the loop asleep\n", name, (long)SPIN_US / 1000);
        return 81;
    }
    return computing.ops_beside * 100 < OPS_SHARE * computing.ops_alone ? 82 : 0;
}

/* Keep the calling thread to vCPU `cpu`, or to every vCPU for -1. */
static int pin(int cpu) {
    cpu_set_t set;
    CPU_ZERO(&set);
    for (int i = 0; i < WORKERS; i++)
        if (cpu < 0 || i == cpu) CPU_SET(i, &set);
    return sched_setaffinity(0, sizeof set, &set);
}

static unsigned this_cpu(void) {
    unsigned cpu = WORKERS;
    syscall(SYS_getcpu, &cpu, 0, 0);
    return cpu;
}

/* The TSC cycles in a microsecond, 0 when none passed. */
static unsigned long long tsc_per_us(void) {
    enum { CALIBRATE_US = 20000 };
    struct timespec from;
    clock_gettime(CLOCK_MONOTONIC, &from);
    unsigned long long t0 = rdtsc();
    long calibrated;
    while ((calibrated = elapsed_us(&from)) < CALIBRATE_US) {}
    return (rdtsc() - t0) / (unsigned long long)calibrated;
}

/* --- how the vCPUs run: at once, or in turn, each until it leaves for the
 * host (libvm guest.ritz, Drive). Two threads on two vCPUs echo a count in
 * ring 3, with no call. At once, an echo is quick, the time a store takes to
 * cross; in turn, it takes two slices, milliseconds, and none is quick.
 *
 * No clock ends the count: a host that takes the vCPUs' CPUs away makes some
 * echoes slow and the run long, but the first moment both vCPUs have a CPU
 * brings ECHOES quick ones, long before TURNS slow ones. In turn, only slow
 * ones come.
 *
 * In turn, nothing in lxk can let a thread run beside another vCPU's call,
 * so a case that times such a thread allows the calls it waits out
 * (gap_limit_us). The host checks which of the two its backend gives. */
enum { ECHOES = 100, ECHO_US = 100, TURNS = 200 };
static int in_turn;
static int echo_asked, echo_said, echo_stop;

static void *echoer(void *arg) {
    if (pin((int)(uintptr_t)arg)) return 0;
    while (!__atomic_load_n(&echo_stop, __ATOMIC_ACQUIRE))
        __atomic_store_n(&echo_said, __atomic_load_n(&echo_asked, __ATOMIC_ACQUIRE), __ATOMIC_RELEASE);
    return &echo_stop;
}

static int how_vcpus_run(void) {
    pthread_t th;
    void *echoed;
    unsigned long long per_us = tsc_per_us();
    unsigned home = this_cpu();
    if (!per_us || pin((int)home)) return 135;
    start(&th, echoer, (void *)(uintptr_t)((home + 1) % WORKERS));
    int quick = 0, slow = 0;
    for (int i = 1; quick < ECHOES && slow < TURNS; i++) {
        unsigned long long asked = rdtsc();
        __atomic_store_n(&echo_asked, i, __ATOMIC_RELEASE);
        while (__atomic_load_n(&echo_said, __ATOMIC_ACQUIRE) != i) {}
        if (rdtsc() - asked < ECHO_US * per_us) quick++;
        else slow++;
    }
    __atomic_store_n(&echo_stop, 1, __ATOMIC_RELEASE);
    if (pthread_join(th, &echoed) || !echoed || pin(-1)) return 136;
    in_turn = quick < ECHOES;
    printf("l4: vcpus %s\n", in_turn ? "take turns" : "run at once");
    fflush(stdout);
    return 0;
}

/* The longest gap a thread may see beside `callers` threads on other vCPUs
 * whose calls took up to `longest_us`. */
static long gap_limit_us(int callers, long longest_us) {
    return GAP_US + (in_turn ? callers * longest_us : 0);
}

/* --- clock beside a lock holder: one thread reads the clock in a loop
 * while another keeps lxk's kernel lock in long calls, mapping memory with
 * MAP_POPULATE, whose every page lxk brings in under the lock. A clock read
 * never takes the lock, so no gap between two reads is long. */
enum { HELD_BYTES = 32 << 20, CLOCK_SPIN_US = 500000 };
static int holder_stop;
static long holder_longest_us, holder_calls;

static void *lock_holder(void *arg) {
    while (!__atomic_load_n(&holder_stop, __ATOMIC_ACQUIRE)) {
        struct timespec from;
        clock_gettime(CLOCK_MONOTONIC, &from);
        void *held = mmap(NULL, HELD_BYTES, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_POPULATE, -1, 0);
        if (held == MAP_FAILED) return 0;
        long took = elapsed_us(&from);
        if (took > holder_longest_us) holder_longest_us = took;
        holder_calls++;
        if (munmap(held, HELD_BYTES)) return 0;
    }
    return arg;
}

static int clock_beside_lock_holder(void) {
    pthread_t holder;
    void *held;
    struct timespec from;
    long last = 0, gap = 0;
    holder_stop = 0;
    start(&holder, lock_holder, &holder_stop);
    clock_gettime(CLOCK_MONOTONIC, &from);
    while (last < CLOCK_SPIN_US) {
        long now = elapsed_us(&from);
        if (now - last > gap) gap = now - last;
        last = now;
    }
    __atomic_store_n(&holder_stop, 1, __ATOMIC_RELEASE);
    if (pthread_join(holder, &held) || !held || !holder_calls) return 60;
    long limit = gap_limit_us(1, holder_longest_us);
    printf("l4: clock beside lock gap %ld us, %ld calls held up to %ld us, limit %ld us\n",
           gap, holder_calls, holder_longest_us, limit);
    fflush(stdout);
    return gap < limit ? 0 : 61;
}

/* --- ring 3 beside munmap: one thread spins in ring 3 reading the TSC, no
 * syscall, while another on another vCPU maps populated memory, then
 * write-protects and unmaps it, all under lxk's kernel lock. Each mprotect
 * and munmap sends the spinning thread's vCPU TLB shootdowns, which reload
 * CR3 and return: the thread never waits out the call.
 *
 * The case judges each mprotect and munmap by the reader's longest stall
 * inside it, clipped to it: an op is waited out when that stall is two thirds
 * of its length or more, and 2 of the 3 munmaps waited out, or 3 of the 6 ops,
 * fail the case. A shootdown taken under the kernel lock stalls the reader for
 * nearly all of a munmap, though for none of an mprotect, which sends its one
 * as it ends, and often for none of the last munmap. Busy loops on the host's
 * CPUs make stalls too, one for each of their turns on the reader's. Those
 * are often half of an op, so that is no measure of a wait, but never failed
 * the case in 194 rounds (#7844). One op waited out, as by a slice tick left
 * armed on the reader's vCPU, passes. What is left of each gap outside every
 * op fails at GAP_US. A tick waiting behind an mmap's populate is not judged
 * here: that waits out the populate's own hold of the lock. Where the vCPUs
 * take turns the reader waits out every op, so only what is left outside them
 * is judged. */
enum {
    UNMAP_BYTES = 64 << 20, UNMAPS = 3, PLACE_TRIES = 4,
    /* Each round's mmap, mprotect and munmap. */
    OP_MMAP = 0, OP_MPROTECT = 1, OP_MUNMAP = 2, OP_KINDS = 3,
    JUDGED_OPS = UNMAPS * 2, WAITED_OUT_FAILS = 3, UNMAPS_WAITED_OUT_FAILS = 2,
    /* Gaps of 1 ms and more are kept: room for 16 s of nothing else. How many
     * there are says how often the host took the reader's CPU away, most of
     * them inside an mmap: it is no fault of the guest's. */
    KEPT_GAP_US = 1000, MAX_GAPS = 16384,
};
static const char *const op_name[OP_KINDS] = { "mmap", "mprotect", "munmap" };
struct span { unsigned long long from, to; };
static int unmapper_done;
/* 1: the unmapper runs off the reader's vCPU; 2: it landed beside it. */
static int placed;
static unsigned reader_cpu, unmapper_cpu;
static long unmaps;
/* Every op's TSC span, by round and kind, and every gap the reader kept. */
static struct span ops[UNMAPS][OP_KINDS], gaps[MAX_GAPS];

static void *unmapper(void *arg) {
    if (syscall(SYS_getcpu, &unmapper_cpu, 0, 0) || unmapper_cpu == reader_cpu) {
        __atomic_store_n(&placed, 2, __ATOMIC_RELEASE);
        return 0;
    }
    __atomic_store_n(&placed, 1, __ATOMIC_RELEASE);
    for (int i = 0; i < UNMAPS; i++) {
        ops[i][OP_MMAP].from = rdtsc();
        void *held = mmap(NULL, UNMAP_BYTES, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_POPULATE, -1, 0);
        ops[i][OP_MMAP].to = rdtsc();
        if (held == MAP_FAILED) break;
        ops[i][OP_MPROTECT].from = rdtsc();
        if (mprotect(held, UNMAP_BYTES, PROT_READ)) break;
        ops[i][OP_MPROTECT].to = ops[i][OP_MUNMAP].from = rdtsc();
        if (munmap(held, UNMAP_BYTES)) break;
        ops[i][OP_MUNMAP].to = rdtsc();
        unmaps++;
    }
    __atomic_store_n(&unmapper_done, 1, __ATOMIC_RELEASE);
    return arg;
}

/* Start an unmapper on a vCPU other than this thread's: lxk gives each new
 * thread the next vCPU in turn, so one that lands beside it ends and the
 * next try lands elsewhere. False when every try landed beside it. */
static int start_unmapper(pthread_t *th) {
    for (int i = 0; i < PLACE_TRIES; i++) {
        int where;
        __atomic_store_n(&placed, 0, __ATOMIC_RELAXED);
        start(th, unmapper, &unmapper_done);
        while (!(where = __atomic_load_n(&placed, __ATOMIC_ACQUIRE))) {}
        if (where == 1) return 1;
        if (pthread_join(*th, 0)) return 0;
    }
    return 0;
}

/* The TSC cycles two spans share. */
static unsigned long long overlap(struct span a, struct span b) {
    unsigned long long from = a.from > b.from ? a.from : b.from, to = a.to < b.to ? a.to : b.to;
    return to > from ? to - from : 0;
}

static long longest_op_us(int kind, unsigned long long per_us) {
    unsigned long long longest = 0;
    for (int i = 0; i < UNMAPS; i++)
        if (ops[i][kind].to - ops[i][kind].from > longest) longest = ops[i][kind].to - ops[i][kind].from;
    return (long)(longest / per_us);
}

/* Judge the ops and the kept gaps, print the verdict, return the status. */
static int judge_ring3(int kept, unsigned long long per_us) {
    int waited_out = 0, unmaps_waited_out = 0;
    for (int i = 0; i < UNMAPS; i++)
        for (int kind = OP_MPROTECT; kind <= OP_MUNMAP; kind++) {
            unsigned long long stall = 0, length = ops[i][kind].to - ops[i][kind].from;
            for (int g = 0; g < kept; g++)
                if (overlap(gaps[g], ops[i][kind]) > stall) stall = overlap(gaps[g], ops[i][kind]);
            if (3 * stall >= 2 * length) {
                waited_out++;
                unmaps_waited_out += kind == OP_MUNMAP;
            }
            printf("l4: ring 3 beside munmap round %d %s %ld us, stalled %ld us\n", i, op_name[kind],
                   (long)(length / per_us), (long)(stall / per_us));
        }
    unsigned long long largest = 0, largest_left = 0;
    const char *largest_over = "no op";
    for (int g = 0; g < kept; g++) {
        unsigned long long length = gaps[g].to - gaps[g].from, inside = 0, by_kind[OP_KINDS] = {0};
        for (int i = 0; i < UNMAPS; i++)
            for (int kind = 0; kind < OP_KINDS; kind++) by_kind[kind] += overlap(gaps[g], ops[i][kind]);
        for (int kind = 0; kind < OP_KINDS; kind++) inside += by_kind[kind];
        if (length - inside > largest_left) largest_left = length - inside;
        if (length <= largest) continue;
        int most = 0;
        for (int kind = 1; kind < OP_KINDS; kind++)
            if (by_kind[kind] > by_kind[most]) most = kind;
        largest = length;
        largest_over = by_kind[most] ? op_name[most] : "no op";
    }
    long left_us = (long)(largest_left / per_us);
    printf("l4: ring 3 beside munmap waited out %d of %d, %d of %d munmaps, largest gap %ld us over %s, "
           "mmap up to %ld us, mprotect up to %ld us, munmap up to %ld us, largest outside the ops %ld us, "
           "vcpus %u and %u, fails at ",
           waited_out, JUDGED_OPS, unmaps_waited_out, UNMAPS, (long)(largest / per_us), largest_over,
           longest_op_us(OP_MMAP, per_us), longest_op_us(OP_MPROTECT, per_us), longest_op_us(OP_MUNMAP, per_us),
           left_us, reader_cpu, unmapper_cpu);
    if (!in_turn)
        printf("%d of %d, %d of %d munmaps or ", WAITED_OUT_FAILS, JUDGED_OPS, UNMAPS_WAITED_OUT_FAILS, UNMAPS);
    printf("%d us\n", GAP_US);
    fflush(stdout);
    if (!in_turn && (waited_out >= WAITED_OUT_FAILS || unmaps_waited_out >= UNMAPS_WAITED_OUT_FAILS)) return 65;
    return left_us < GAP_US ? 0 : 66;
}

static int ring3_beside_munmap(void) {
    pthread_t th;
    void *done;
    if (syscall(SYS_getcpu, &reader_cpu, 0, 0)) return 62;
    unsigned long long per_us = tsc_per_us();
    if (!per_us) return 62;
    /* Fault the tables in now, so the reader takes no fault of its own. */
    memset(ops, 0, sizeof ops);
    memset(gaps, 0, sizeof gaps);
    if (!start_unmapper(&th)) {
        printf("l4: ring 3 beside munmap: no unmapper off vcpu %u\n", reader_cpu);
        return 63;
    }
    unsigned long long last = rdtsc(), kept_gap = (unsigned long long)KEPT_GAP_US * per_us;
    int kept = 0, full = 0;
    while (!__atomic_load_n(&unmapper_done, __ATOMIC_ACQUIRE)) {
        unsigned long long now = rdtsc();
        if (now - last >= kept_gap) {
            if (kept < MAX_GAPS) gaps[kept++] = (struct span){ last, now };
            else full = 1;
        }
        last = now;
    }
    if (pthread_join(th, &done) || !done || unmaps != UNMAPS) return 64;
    if (full) {
        printf("l4: ring 3 beside munmap: more than %d gaps of %d us, the table is full\n", MAX_GAPS, KEPT_GAP_US);
        return 67;
    }
    return judge_ring3(kept, per_us);
}

/* --- ready beside a long call: a holder kept to the reader's vCPU maps
 * populated memory in a loop, every call under lxk's kernel lock, while the
 * reader spins in ring 3 and the other vCPUs idle. Each slice end there
 * hands the vCPU to the holder; an idle vCPU must take the reader at once,
 * not leave it ready behind the holder's call. The host judges the gap
 * (harland tools/suite_checks.py), less what it measured itself taking from
 * a vCPU then. It places the gap by the clock this prints first, before
 * there is a holder to delay the line. */
static int pinned_stop;
static unsigned holders_calling;
static long pinned_calls;
/* The longest call of the holder kept to each vCPU. */
static long pinned_longest_us[WORKERS];
/* The vCPU each holder ran on, by the vCPU it was kept to. */
static unsigned holder_ran_on[WORKERS];

static long clock_us(const struct timespec *at) {
    return at->tv_sec * 1000000L + at->tv_nsec / 1000;
}

/* When the holders' calls ended, on the clock: as many as fit. */
enum { KEPT_ENDS = 4096 };
static long call_ends[KEPT_ENDS];
static int call_ends_used;

static void call_ended(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    int at = __atomic_fetch_add(&call_ends_used, 1, __ATOMIC_RELAXED);
    if (at < KEPT_ENDS) call_ends[at] = clock_us(&now);
}

/* How far clock `at` is from the nearest end of a holder's call, once the
 * holders have ended; -1 when they made none. */
static long from_call_end_us(long at) {
    long nearest = -1;
    for (int i = 0; i < call_ends_used && i < KEPT_ENDS; i++) {
        long off = labs(at - call_ends[i]);
        if (nearest < 0 || off < nearest) nearest = off;
    }
    return nearest;
}

/* A holder kept to vCPU `arg`. Its value is non-null when every call worked. */
static void *pinned_holder(void *arg) {
    unsigned cpu = (unsigned)(uintptr_t)arg;
    if (pin((int)cpu)) return 0;
    holder_ran_on[cpu] = this_cpu();
    __atomic_add_fetch(&holders_calling, 1, __ATOMIC_RELEASE);
    while (!__atomic_load_n(&pinned_stop, __ATOMIC_ACQUIRE)) {
        struct timespec from;
        clock_gettime(CLOCK_MONOTONIC, &from);
        void *held = mmap(NULL, HELD_BYTES, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_POPULATE, -1, 0);
        if (held == MAP_FAILED) return 0;
        long took = elapsed_us(&from);
        call_ended();
        if (took > pinned_longest_us[cpu]) pinned_longest_us[cpu] = took;
        if (munmap(held, HELD_BYTES)) return 0;
        call_ended();
        __atomic_add_fetch(&pinned_calls, 1, __ATOMIC_RELAXED);
    }
    return &pinned_stop;
}

/* Start a holder kept to vCPU `cpu`. */
static void start_holder(pthread_t *th, unsigned cpu) {
    holder_ran_on[cpu] = WORKERS;
    pinned_longest_us[cpu] = 0;
    start(th, pinned_holder, (void *)(uintptr_t)cpu);
}

/* Whether the holder kept to `cpu` ran there; prints which it ran on if not. */
static int holder_kept(const char *name, unsigned cpu) {
    if (holder_ran_on[cpu] == cpu) return 1;
    printf("l4: %s: the holder kept to vcpu %u ran on %u\n", name, cpu, holder_ran_on[cpu]);
    return 0;
}

/* The longest gap between two clock reads in CLOCK_SPIN_US of reading, and
 * the clock at its end. */
struct gap { long us, end_us; };
static struct gap longest_gap(void) {
    struct timespec from;
    long last = 0;
    struct gap gap = {0, 0};
    clock_gettime(CLOCK_MONOTONIC, &from);
    while (last < CLOCK_SPIN_US) {
        long now = elapsed_us(&from);
        if (now - last > gap.us) gap = (struct gap){ now - last, now };
        last = now;
    }
    gap.end_us += clock_us(&from);
    return gap;
}

static int ready_beside_long_call(void) {
    pthread_t holder;
    void *held;
    if (pin(-1)) return 113;
    unsigned home = this_cpu();
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    printf("l4: ready beside a long call from clock %ld us\n", clock_us(&now));
    fflush(stdout);
    pinned_stop = 0;
    pinned_calls = 0;
    start_holder(&holder, home);
    /* The holder joins this vCPU at its first call; the gaps count from its
     * first call's end. */
    while (!__atomic_load_n(&pinned_calls, __ATOMIC_ACQUIRE)) {}
    struct gap gap = longest_gap();
    unsigned ended_on = this_cpu();
    __atomic_store_n(&pinned_stop, 1, __ATOMIC_RELEASE);
    if (pthread_join(holder, &held) || !held) return 114;
    if (!holder_kept("ready beside a long call", home)) return 121;
    long longest = pinned_longest_us[home], limit = gap_limit_us(1, longest);
    printf("l4: ready beside a long call gap %ld us to clock %ld us, %ld calls up to %ld us, "
           "vcpu %u then %u, limit %ld us\n",
           gap.us, gap.end_us, pinned_calls, longest, home, ended_on, limit);
    fflush(stdout);
    return 0;
}

/* --- alone after the sibling left: the reader, kept to its vCPU, shares it
 * with a sibling kept there too, starts a thread on each of two other vCPUs
 * that keep lxk's kernel lock in long calls between them, then moves the
 * sibling to the last vCPU and spins in ring 3 alone. A slice armed while
 * the two shared the vCPU must not take the reader into lxk once it is
 * alone: there it would wait out a holder's call. The host judges the gap,
 * as `ready beside a long call`'s, but a gap that ends as a holder's call
 * does was a wait for that call, whatever the host took. */
static int sibling_landed, sibling_stop, sibling_tid;
static unsigned reader_home, sibling_ran_on;

static void *sibling(void *arg) {
    __atomic_store_n(&sibling_tid, (int)syscall(SYS_gettid), __ATOMIC_RELEASE);
    if (pin((int)reader_home)) return 0;
    sibling_ran_on = this_cpu();
    __atomic_store_n(&sibling_landed, 1, __ATOMIC_RELEASE);
    while (!__atomic_load_n(&sibling_stop, __ATOMIC_ACQUIRE)) {}
    return arg;
}

static int alone_after_sibling_left(void) {
    pthread_t holders[2], sib;
    void *held[2], *left;
    reader_home = this_cpu();
    if (pin((int)reader_home)) return 116;
    unsigned away_cpu = (reader_home + 1) % WORKERS;
    pinned_stop = 0;
    holders_calling = 0;
    pinned_calls = 0;
    sibling_landed = sibling_stop = sibling_tid = 0;
    call_ends_used = 0;
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    printf("l4: alone after the sibling left from clock %ld us\n", clock_us(&now));
    fflush(stdout);
    start(&sib, sibling, &sibling_stop);
    /* The sibling runs here only once this thread gives way. */
    while (!__atomic_load_n(&sibling_landed, __ATOMIC_ACQUIRE)) sched_yield();
    for (int i = 0; i < 2; i++) start_holder(&holders[i], (reader_home + 2 + (unsigned)i) % WORKERS);
    while (__atomic_load_n(&holders_calling, __ATOMIC_ACQUIRE) < 2) {}
    cpu_set_t away;
    CPU_ZERO(&away);
    CPU_SET(away_cpu, &away);
    if (sched_setaffinity(__atomic_load_n(&sibling_tid, __ATOMIC_ACQUIRE), sizeof away, &away)) return 117;
    struct gap gap = longest_gap();
    __atomic_store_n(&sibling_stop, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&pinned_stop, 1, __ATOMIC_RELEASE);
    if (pthread_join(sib, &left) || !left) return 118;
    for (int i = 0; i < 2; i++)
        if (pthread_join(holders[i], &held[i]) || !held[i]) return 118;
    if (pin(-1)) return 119;
    if (sibling_ran_on != reader_home) {
        printf("l4: alone after the sibling left: the sibling kept to vcpu %u ran on %u\n", reader_home, sibling_ran_on);
        return 122;
    }
    long longest = 0;
    for (int i = 0; i < 2; i++) {
        unsigned cpu = (reader_home + 2 + (unsigned)i) % WORKERS;
        if (!holder_kept("alone after the sibling left", cpu)) return 122;
        if (pinned_longest_us[cpu] > longest) longest = pinned_longest_us[cpu];
    }
    long limit = gap_limit_us(2, longest);
    printf("l4: alone after the sibling left gap %ld us to clock %ld us, %ld us from a call's end, "
           "%ld calls beside up to %ld us, vcpu %u, limit %ld us\n",
           gap.us, gap.end_us, from_call_end_us(gap.end_us), pinned_calls, longest, reader_home, limit);
    fflush(stdout);
    return 0;
}

/* --- calls beside path walks: a walker on one vCPU stats a deep path in a
 * loop, by the short route (a guest path) and by the long one (past it),
 * while the reader on another makes a call that takes lxk's kernel lock and
 * reads the clock between them. Every name a walk looks up is a host call or
 * two; lxk drops the lock around each, so no gap between two reads is long.
 * The walker is uid 1000 here, so each directory's search right is asked of
 * the host too. lx walks every path from `/`, so the tree is kept shallow
 * enough to make quickly and the long path climbs back into it. */
#define WALK_TOP "/tmp/l4walk"
enum {
    WALK_DEPTH = 30,                /* WALK_TOP and these `/a`s: 32 lookups */
    WALK_CLIMBS = 60,               /* then `/../a`s, one lookup each: 371 bytes, 92 lookups */
};
static char walk_short[sizeof WALK_TOP + 2 * WALK_DEPTH], walk_long[sizeof walk_short + 5 * WALK_CLIMBS];
static int walker_stop;
static long walks, walk_longest_us;

/* Make (`make` 1) or remove (0) WALK_TOP and its WALK_DEPTH `a`s, each
 * directory walk_short up to one of its slashes. The status is 0 when every
 * call worked. */
static int walk_tree(int make) {
    int top = sizeof WALK_TOP - 1, failed = 0;
    for (int i = 0; i <= WALK_DEPTH; i++) {
        int depth = make ? i : WALK_DEPTH - i;
        char *cut = walk_short + top + 2 * depth;
        char keep = *cut;
        *cut = 0;
        if (make ? mkdir(walk_short, 0755) : rmdir(walk_short)) failed = 1;
        *cut = keep;
    }
    return failed;
}

static void walk_paths(void) {
    char *at = walk_short;
    for (const char *s = WALK_TOP; *s; s++) *at++ = *s;
    for (int i = 0; i < WALK_DEPTH; i++) *at++ = '/', *at++ = 'a';
    *at = 0;
    memcpy(walk_long, walk_short, (size_t)(at - walk_short));
    at = walk_long + (at - walk_short);
    for (int i = 0; i < WALK_CLIMBS; i++)
        for (const char *s = "/../a"; *s; s++) *at++ = *s;
    *at = 0;
}

/* The walker, kept to vCPU `arg`. Its value is non-null when every stat named
 * the deepest directory. */
static void *path_walker(void *arg) {
    const char *paths[2] = { walk_short, walk_long };
    struct stat st;
    if (pin((int)(uintptr_t)arg)) return 0;
    while (!__atomic_load_n(&walker_stop, __ATOMIC_ACQUIRE)) {
        for (int i = 0; i < 2; i++) {
            struct timespec from;
            clock_gettime(CLOCK_MONOTONIC, &from);
            if (stat(paths[i], &st) || !S_ISDIR(st.st_mode)) return 0;
            long took = elapsed_us(&from);
            if (took > walk_longest_us) walk_longest_us = took;
            __atomic_add_fetch(&walks, 1, __ATOMIC_RELEASE);
        }
    }
    return &walker_stop;
}

static int calls_beside_path_walks(void) {
    pthread_t walker;
    void *walked;
    struct timespec from;
    long last = 0, gap = 0;
    walk_paths();
    if (walk_tree(1)) return 123;
    unsigned home = this_cpu();
    if (pin((int)home)) return 124;
    walker_stop = 0;
    walks = walk_longest_us = 0;
    start(&walker, path_walker, (void *)(uintptr_t)((home + 1) % WORKERS));
    /* The gaps count from the first walk's end. */
    while (!__atomic_load_n(&walks, __ATOMIC_ACQUIRE)) {}
    clock_gettime(CLOCK_MONOTONIC, &from);
    while (last < CLOCK_SPIN_US) {
        syscall(SYS_getppid);
        long now = elapsed_us(&from);
        if (now - last > gap) gap = now - last;
        last = now;
    }
    __atomic_store_n(&walker_stop, 1, __ATOMIC_RELEASE);
    if (pthread_join(walker, &walked) || !walked) return 125;
    if (pin(-1) || walk_tree(0)) return 126;
    long limit = gap_limit_us(1, walk_longest_us);
    printf("l4: calls beside path walks gap %ld us, %ld walks up to %ld us, limit %ld us\n",
           gap, walks, walk_longest_us, limit);
    fflush(stdout);
    return gap < limit ? 0 : 127;
}

/* --- naps beside calls: a thread kept to one vCPU naps while another, on the
 * next, makes calls in a loop, each of which gives up lxk's kernel lock and
 * looks for a vCPU to wake. The napper's vCPU must be woken once for each nap,
 * not again at every call until it is in. Its control, turns about at the
 * same load, is the same naps with the caller resting. vCPUs that take turns
 * wake none, so there the two counts are printed and not judged. */
enum { NAP_US = 1000, NAP_SLICE_US = 250000, NAP_SLICES = 12, NAPS_SHARE = 50 /* percent */ };
static int caller_stop, caller_rests;
static long caller_calls;

/* Calls in a loop, kept to vCPU `arg`. Non-null when it was kept there. */
static void *caller(void *arg) {
    if (pin((int)(uintptr_t)arg)) return 0;
    while (!__atomic_load_n(&caller_stop, __ATOMIC_ACQUIRE)) {
        if (__atomic_load_n(&caller_rests, __ATOMIC_ACQUIRE)) {
            struct timespec rest = { .tv_nsec = NAP_US * 1000 };
            nanosleep(&rest, 0);
            continue;
        }
        syscall(SYS_getppid);
        caller_calls++;
    }
    return &caller_stop;
}

static int naps_beside_calls(void) {
    pthread_t th;
    void *kept;
    long naps[2] = {0};
    struct timespec nap = { .tv_nsec = NAP_US * 1000 };
    unsigned home = this_cpu();
    if (pin((int)home)) return 131;
    caller_stop = caller_rests = 0;
    caller_calls = 0;
    start(&th, caller, (void *)(uintptr_t)((home + 1) % WORKERS));
    for (int i = 0; i < NAP_SLICES; i++) {
        struct timespec from;
        __atomic_store_n(&caller_rests, i % 2, __ATOMIC_RELEASE);
        clock_gettime(CLOCK_MONOTONIC, &from);
        while (elapsed_us(&from) < NAP_SLICE_US) {
            if (nanosleep(&nap, 0)) return 132;
            naps[i % 2]++;
        }
    }
    __atomic_store_n(&caller_stop, 1, __ATOMIC_RELEASE);
    if (pthread_join(th, &kept) || !kept || pin(-1)) return 133;
    printf("l4: naps beside calls %ld, %ld without, %ld calls, ", naps[0], naps[1], caller_calls);
    if (in_turn) printf("no limit\n");
    else printf("limit %d%%\n", NAPS_SHARE);
    fflush(stdout);
    if (in_turn) return naps[0] ? 0 : 134;
    return naps[0] * 100 >= NAPS_SHARE * naps[1] ? 0 : 134;
}

/* --- process ends beside its threads: a process of more threads than vCPUs
 * is killed as they compute, or as they walk paths while its first sleeps, or
 * ended by exit_group from one of them. The parent waits for it and at once
 * fills new processes' memory, which takes the pages its tables were in. */
enum { ENDS = 20, ENDS_THREADS = 6, ENDS_BYTES = 1 << 20, ENDS_CODE = 7 };

static void *end_spinner(void *arg) {
    volatile unsigned char *mem = arg;
    for (unsigned i = 0;; i++) mem[i * 4096 % ENDS_BYTES] = (unsigned char)i;
    return 0;
}

static void *end_walker(void *arg) {
    for (;;) access("/bin/../bin/../bin/../bin/../bin/../bin/../bin/none", F_OK);
    return arg;
}

static void *end_exiter(void *arg) {
    struct timespec nap = { .tv_nsec = 2000000 };
    (void)arg;
    nanosleep(&nap, 0);
    syscall(SYS_exit_group, ENDS_CODE);
    return 0;
}

enum end_by { KILL_COMPUTING, KILL_WALKING, EXIT_GROUP, END_KINDS };

/* The child: its threads run until it is ended. */
static void end_child(enum end_by by) {
    static unsigned char mem[ENDS_THREADS + 1][ENDS_BYTES];
    pthread_t th;
    for (int i = 0; i < ENDS_THREADS; i++)
        start(&th, by == KILL_WALKING ? end_walker : by == EXIT_GROUP && !i ? end_exiter : end_spinner, mem[i]);
    if (by == KILL_WALKING) for (;;) pause();
    end_spinner(mem[ENDS_THREADS]);
}

/* --- a process ends beside one that shares its memory (CLONE_VM) and runs on.
 * The end is told at once, whatever vCPU the other computes on, with threads
 * of the first out on others; the other's memory stays its own through the
 * reaping, and goes with it. */
enum { SHARER_STACK = 65536, TOLD_MS = 3000 };
struct sharing { volatile int pid, bad; volatile long turns; };

static int sharer(void *arg) {
    static volatile unsigned mem[ENDS_BYTES / sizeof(unsigned)];
    struct sharing *seen = arg;
    enum { STEP = 1024, WORDS = ENDS_BYTES / sizeof(unsigned) };
    for (unsigned turn = 1;; turn++) {
        for (unsigned i = 0; i < WORDS; i += STEP) mem[i] = turn + i;
        for (unsigned i = 0; i < WORDS; i += STEP) if (mem[i] != turn + i) seen->bad = 1;
        seen->turns++;
    }
    return 0;
}

/* Wait for `child`'s end, by SIGKILL, for TOLD_MS at most. */
static int told_killed(pid_t child) {
    struct timespec from, nap = { .tv_nsec = 1000000 };
    int status;
    pid_t got;
    clock_gettime(CLOCK_MONOTONIC, &from);
    while (!(got = waitpid(child, &status, WNOHANG)) && elapsed_us(&from) < TOLD_MS * 1000L) nanosleep(&nap, 0);
    return got == child && WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL;
}

static int fill_afresh(void);

static int ends_beside_sharer(void) {
    static char stack[SHARER_STACK] __attribute__((aligned(16)));
    struct timespec nap = { .tv_nsec = 3000000 };
    struct sharing *seen = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
    if (seen == MAP_FAILED || prctl(PR_SET_CHILD_SUBREAPER, 1)) return 146;
    for (int i = 0; i < ENDS; i++) {
        long turns;
        seen->pid = seen->bad = seen->turns = 0;
        pid_t child = fork();
        if (child < 0) return 141;
        if (!child) {
            seen->pid = clone(sharer, stack + SHARER_STACK, CLONE_VM | SIGCHLD, seen);
            if (seen->pid < 0) _exit(1);
            end_child(i % 2 ? KILL_WALKING : KILL_COMPUTING);
        }
        /* The sharer may run before the child has stored its pid, and kill(0) is this group. */
        while (!seen->turns || !seen->pid) nanosleep(&nap, 0);
        /* Every other pair ends together, the rest one after the other. */
        if (kill(child, SIGKILL) || (i % 4 > 1 && kill(seen->pid, SIGKILL))) return 142;
        if (!told_killed(child)) return 147;
        if (!fill_afresh()) return 145;
        if (i % 4 < 2) {
            turns = seen->turns;
            nanosleep(&nap, 0);
            while (seen->turns < turns + 2) nanosleep(&nap, 0);
            if (kill(seen->pid, SIGKILL)) return 142;
        }
        if (!told_killed(seen->pid)) return 148;
        if (seen->bad) return 149;
        if (!fill_afresh()) return 145;
    }
    if (munmap(seen, 4096) || prctl(PR_SET_CHILD_SUBREAPER, 0)) return 146;
    printf("l4: ends beside a sharer of its memory ok\n");
    fflush(stdout);
    return 0;
}

/* A process that writes and checks fresh memory. */
static int fill_afresh(void) {
    pid_t child = fork();
    int status;
    if (!child) {
        unsigned char *mem = mmap(0, ENDS_BYTES, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (mem == MAP_FAILED) _exit(1);
        memset(mem, 0xA5, ENDS_BYTES);
        for (int i = 0; i < ENDS_BYTES; i += 512) if (mem[i] != 0xA5) _exit(2);
        _exit(0);
    }
    return child > 0 && waitpid(child, &status, 0) == child && !status;
}

static int ends_beside_threads(void) {
    static const char *const how[END_KINDS] = { "kill", "kill in walks", "exit_group" };
    for (int by = 0; by < END_KINDS; by++) {
        for (int i = 0; i < ENDS; i++) {
            struct timespec nap = { .tv_nsec = 3000000 };
            int status;
            pid_t child = fork();
            if (child < 0) return 141;
            if (!child) end_child(by);
            if (by != EXIT_GROUP && (nanosleep(&nap, 0) || kill(child, SIGKILL))) return 142;
            if (waitpid(child, &status, 0) != child) return 143;
            if (by == EXIT_GROUP ? !WIFEXITED(status) || WEXITSTATUS(status) != ENDS_CODE
                                 : !WIFSIGNALED(status) || WTERMSIG(status) != SIGKILL) return 144;
            if (!fill_afresh()) return 145;
        }
        printf("l4: ends beside threads by %s ok\n", how[by]);
        fflush(stdout);
    }
    return ends_beside_sharer();
}

static int shared_fd;
static void *disk_writer(void *arg) {
    static char records[2][RECORD];
    char *record = records[*(char *)arg - 'a'];
    memset(record, *(char *)arg, RECORD);
    for (int i = 0; i < RECORDS; i++) {
        if (write(shared_fd, record, RECORD) != RECORD) return 0;
        if (i % 2 && fsync(shared_fd)) return 0;
    }
    return arg;
}

/* Two threads write whole records through one descriptor, O_APPEND or by its
 * offset, while an interval timer keeps interrupting them. */
static int shares_descriptor(void) {
    static char all[2 * RECORDS * RECORD + 1];
    struct sigaction act = { .sa_handler = on_alarm };
    struct itimerval tick = { .it_interval = { .tv_usec = 7000 }, .it_value = { .tv_usec = 7000 } }, off = {0};
    char names[2] = {'a', 'b'};
    int seen[2] = {0};
    pthread_t th[2];
    void *ok[2];
    ssize_t n, len = 0;
    if (ftruncate(shared_fd, 0) || lseek(shared_fd, 0, SEEK_SET)) return 83;
    if (sigaction(SIGALRM, &act, 0) || setitimer(ITIMER_REAL, &tick, 0)) return 84;
    for (int i = 0; i < 2; i++) start(&th[i], disk_writer, &names[i]);
    for (int i = 0; i < 2; i++) if (pthread_join(th[i], &ok[i]) || !ok[i]) return 85;
    if (lseek(shared_fd, 0, SEEK_CUR) != 2 * RECORDS * RECORD || lseek(shared_fd, 0, SEEK_SET)) return 86;
    while ((n = read(shared_fd, all + len, sizeof all - len)) > 0) len += n;
    if (setitimer(ITIMER_REAL, &off, 0)) return 84;
    if (n || len != 2 * RECORDS * RECORD) return 87;
    for (int r = 0; r < 2 * RECORDS; r++) {
        char *record = all + r * RECORD;
        for (int i = 1; i < RECORD; i++) if (record[i] != record[0]) return 88;
        if (record[0] != 'a' && record[0] != 'b') return 88;
        seen[record[0] - 'a']++;
    }
    return seen[0] == RECORDS && seen[1] == RECORDS ? 0 : 89;
}

/* A process killed in the middle of a sync leaves the file usable. */
static int killed_syncing(void) {
    struct timespec nap = { .tv_nsec = 300000000 };
    int status;
    disk_stop = 0;
    pid_t child = fork();
    if (child < 0) return 90;
    if (!child) {
        disk_syncer(0);
        _exit(1);
    }
    if (nanosleep(&nap, 0) || kill(child, SIGKILL) || waitpid(child, &status, 0) != child) return 91;
    if (!WIFSIGNALED(status) || WTERMSIG(status) != SIGKILL) return 92;
    int fd = open(disk_path, O_RDWR);
    return fd < 0 || pwrite(fd, "z", 1, 0) != 1 || fsync(fd) || close(fd) ? 93 : 0;
}

/* One call on `fd` that waits for the disk, and what it returned. */
struct disk_call { int fd, reads; char *buf; long at, got; int err, entered; };

static void *disk_caller(void *arg) {
    struct disk_call *c = arg;
    __atomic_store_n(&c->entered, 1, __ATOMIC_RELEASE);
    c->got = c->reads ? pread(c->fd, c->buf, DISK_BLOCK, c->at * DISK_BLOCK) : fsync(c->fd);
    c->err = errno;
    return arg;
}

/* Start a call that is still waiting for the disk 5 ms later: a sync of a
 * block just written, or a read of block `at`, which no cache holds. */
static int call_going(pthread_t *th, struct disk_call *c) {
    static char block[DISK_BLOCK];
    struct timespec nap = { .tv_nsec = 5000000 };
    disk_fill(block, c->at);
    if (!c->reads && pwrite(c->fd, block, sizeof block, c->at * DISK_BLOCK) != sizeof block) return 0;
    start(th, disk_caller, c);
    while (!__atomic_load_n(&c->entered, __ATOMIC_ACQUIRE)) sched_yield();
    nanosleep(&nap, 0);
    return 1;
}

/* outlives_threads' call `n` of CALLS has ended: a line for the serial log,
 * so a slow step is not taken for a silent guest. */
static void call_said(int n) {
    printf("l4: disk outlives_threads call %d of %d at %ld ms\n", n, CALLS, elapsed_us(&disk_from) / 1000);
}

/* What another thread does to a call that waits for the disk: closes its
 * descriptor or puts another file there, takes its buffer away, or cancels
 * it. The call ends as if alone, and the next file there is untouched. */
static int outlives_threads(void) {
    char *page;
    char want[DISK_BLOCK];
    pthread_t th;
    void *end;
    for (int replace = 0; replace < 2; replace++) {
        struct disk_call c = { .fd = open(disk_path, O_RDWR), .at = 7 + replace };
        int null = open("/dev/null", O_RDWR);
        if (c.fd < 0 || null < 0 || !call_going(&th, &c)) return 94;
        if (replace ? dup2(null, c.fd) != c.fd : close(c.fd)) return 95;
        if (pthread_join(th, 0) || c.got) return 96;
        if (replace && close(c.fd)) return 95;
        close(null);
        call_said(replace + 1);
    }
    int fd = open(disk_path, O_RDWR);
    page = mmap(0, DISK_BLOCK, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (fd < 0 || page == MAP_FAILED) return 97;
    struct disk_call gone = { .fd = fd, .reads = 1, .buf = page, .at = 1000 };
    if (!call_going(&th, &gone) || munmap(page, DISK_BLOCK) || pthread_join(th, 0)) return 97;
    if (gone.got != DISK_BLOCK && (gone.got != -1 || gone.err != EFAULT)) return 98;
    call_said(3);
    struct disk_call cut = { .fd = fd, .reads = 1, .buf = want, .at = 2000 };
    if (!call_going(&th, &cut) || pthread_cancel(th) || pthread_join(th, &end)) return 99;
    call_said(4);
    char got[DISK_BLOCK];
    disk_fill(want, 3000);
    if (pread(fd, got, sizeof got, 3000L * DISK_BLOCK) != sizeof got || memcmp(got, want, sizeof got)) return 99;
    struct timespec settled = { .tv_nsec = 80000000 };
    for (int i = 0; i < EXITS; i++) {
        pid_t child = fork();
        int status;
        if (child < 0) return 100;
        if (!child) {
            struct disk_call left = { .fd = fd, .at = 9 };
            _exit(call_going(&th, &left) ? 0 : 1);
        }
        if (waitpid(child, &status, 0) != child || status) return 101;
        /* What the call left behind ends now, and takes no later file with it. */
        int next = open(disk_path, O_RDONLY);
        nanosleep(&settled, 0);
        if (next < 0 || pread(next, got, 1, 0) != 1 || close(next)) return 103;
        printf("l4: disk outlives_threads exit %d of %d\n", i + 1, EXITS);
    }
    disk_fill(want, 9);
    if (pread(fd, got, sizeof got, 9L * DISK_BLOCK) != sizeof got || memcmp(got, want, sizeof got)) return 102;
    return close(fd) ? 102 : 0;
}

/* `fd` holds the DISK_BLOCKs `from` to `from + n` and nothing else. */
static int holds_blocks(int fd, long from, long n) {
    char got[DISK_BLOCK], want[DISK_BLOCK];
    if (lseek(fd, 0, SEEK_END) != n * DISK_BLOCK) return 0;
    for (long i = 0; i < n; i++) {
        disk_fill(want, from + i);
        if (pread(fd, got, sizeof got, i * DISK_BLOCK) != sizeof got || memcmp(got, want, sizeof got)) return 0;
    }
    return 1;
}

static int sent_from;
static void *source_reader(void *arg) {
    char got[DISK_BLOCK];
    for (long n = 0; !__atomic_load_n(&disk_stop, __ATOMIC_ACQUIRE); n += STRIDE)
        if (pread(sent_from, got, sizeof got, n % DISK_BLOCKS * DISK_BLOCK) != sizeof got) return 0;
    return arg;
}

/* sendfile to a file writes each block once: while another thread reads the
 * source, and to a file whose sync a killed process left behind. */
static int sends_file(void) {
    char other[256], block[DISK_BLOCK];
    pthread_t th;
    void *ok;
    snprintf(other, sizeof other, "%s.sent", disk_path);
    int to = open(other, O_RDWR | O_CREAT | O_TRUNC, 0644);
    sent_from = open(disk_path, O_RDONLY);
    if (to < 0 || sent_from < 0 || lseek(sent_from, 100 * DISK_BLOCK, SEEK_SET) < 0) return 104;
    disk_stop = 0;
    start(&th, source_reader, other);
    for (int i = 0; i < SENT; i++)
        if (sendfile(to, sent_from, 0, DISK_BLOCK) != DISK_BLOCK) return 105;
    __atomic_store_n(&disk_stop, 1, __ATOMIC_RELEASE);
    if (pthread_join(th, &ok) || !ok) return 106;
    if (!holds_blocks(to, 100, SENT)) return 107;
    printf("l4: disk sends_file sent %d blocks at %ld ms\n", SENT, elapsed_us(&disk_from) / 1000);
    snprintf(other, sizeof other, "%s.small", disk_path);
    for (int i = 0; i < EXITS; i++) {
        struct timespec nap = { .tv_nsec = 30000000 };
        printf("l4: disk sends_file exit %d of %d\n", i + 1, EXITS);
        off_t start_at = 0;
        int small = open(other, O_RDWR | O_CREAT | O_TRUNC, 0644);
        disk_fill(block, i);
        if (small < 0 || write(small, block, sizeof block) != sizeof block || fsync(small) || close(small)) return 108;
        /* The host keeps a copy of a small file open for reading: its read
         * does not queue behind the sync, and the write finds that at work. */
        small = open(other, O_RDONLY);
        if (small < 0 || ftruncate(to, 0) || lseek(to, 0, SEEK_SET)) return 109;
        pid_t child = fork();
        if (child < 0) return 109;
        if (!child) {
            while (pwrite(to, block, 1, 0) == 1 && !fsync(to)) {}
            _exit(1);
        }
        if (nanosleep(&nap, 0) || kill(child, SIGKILL) || waitpid(child, 0, 0) != child) return 110;
        if (sendfile(to, small, &start_at, DISK_BLOCK) != DISK_BLOCK || start_at != DISK_BLOCK) return 111;
        if (!holds_blocks(to, i, 1) || close(small)) return 112;
    }
    return close(to) || close(sent_from) ? 113 : 0;
}

static void disk_step(const char *name) {
    printf("l4: disk step %s at %ld ms\n", name, elapsed_us(&disk_from) / 1000);
}

static int disk_steps(const char *path) {
    static char block[DISK_BLOCK];
    int rc, slow = 0;
    disk_path = path;
    setvbuf(stdout, 0, _IOLBF, 0);
    clock_gettime(CLOCK_MONOTONIC, &disk_from);
    disk_step("fill");
    int fd = open(path, O_RDWR | O_CREAT, 0644);
    if (fd < 0) return 80;
    for (long n = 0; n < DISK_BLOCKS; n++) {
        if (n && n % FILL_SAID == 0) printf("l4: disk fill %ld of %d blocks\n", n, DISK_BLOCKS);
        disk_fill(block, n);
        if (write(fd, block, sizeof block) != sizeof block) return 80;
    }
    if (fsync(fd) || close(fd)) return 80;
    disk_step("beside_fsync");
    if ((rc = runs_beside("fsync", disk_syncer, LATE_MAX)) == 82) slow = rc;
    else if (rc) return rc;
    disk_step("beside_read");
    if ((rc = runs_beside("read", disk_reader, LATE_MAX)) == 82) slow = rc;
    else if (rc) return rc;
    disk_step("killed_syncing");
    if ((rc = killed_syncing())) return rc;
    disk_step("outlives_threads");
    if ((rc = outlives_threads())) return rc;
    disk_step("sends_file");
    if ((rc = sends_file())) return rc;
    for (int append = 0; append < 2; append++) {
        char other[256];
        disk_step(append ? "shares_descriptor_append" : "shares_descriptor_plain");
        snprintf(other, sizeof other, "%s.shared", path);
        shared_fd = open(other, O_RDWR | O_CREAT | O_TRUNC | (append ? O_APPEND : 0), 0644);
        if (shared_fd < 0) return 83;
        if ((rc = shares_descriptor())) return rc;
        if (close(shared_fd)) return 83;
    }
    disk_step("done");
    printf("l4: disk whole\n");
    if (!slow) printf("l4: disk ok\n");
    return slow;
}

static int disk(const char *path) {
    int rc = disk_steps(path);
    if (rc) printf("l4: disk FAIL %d\n", rc);
    return rc;
}

/* --- faults: `l4test faults PROGRAM`, where PROGRAM is this program with one
 * more load, at BIG_AT: DISK_BLOCKS blocks of noise on the slow disk
 * (big_program). The first touch of a page there reads it. The other threads
 * run on meanwhile, as beside a read; then threads that touch the same pages
 * at once, with signals arriving, each see the file's bytes, and a process
 * ends in the middle of a fault. The load is read-only: a store or a jump to
 * it is refused, whether or not its page is in memory. Its last block is half
 * a page, which lxk's page cache does not keep. */
#define BIG_AT 0x10000000UL
#define BIG_BYTES ((long)DISK_BLOCKS * DISK_BLOCK - DISK_BLOCK / 2)
enum {
    FAULTERS = 4, FAULT_KILLS = 10,
    AROUND = 16,                                    /* blocks one fault fills */
    REFUSED = 4,                                    /* windows each kind of refused access takes */
    TAILS = 3, TAIL_MS = 20000,                     /* programs run in turn, and what each may take */
    /* Percent. A fault that waits on the vCPU holds the loops up for 90. */
    FAULT_LATE_MAX = 50,
};

/* Write PROGRAM to `path`: this program, its stack note's header made the
 * new load's. */
static int big_program(const char *path) {
    static char block[DISK_BLOCK];
    Elf64_Ehdr head;
    Elf64_Phdr load;
    long len = 0, n;
    int from = open("/proc/self/exe", O_RDONLY), to = open(path, O_RDWR | O_CREAT | O_TRUNC, 0755);
    if (from < 0 || to < 0) return 0;
    while ((n = read(from, block, sizeof block)) > 0) {
        if (write(to, block, n) != n) return 0;
        len += n;
    }
    long at = (len + DISK_BLOCK - 1) / DISK_BLOCK * DISK_BLOCK;
    if (n < 0 || close(from) || pread(to, &head, sizeof head, 0) != sizeof head) return 0;
    int i = 0;
    for (;; i++) {
        if (i == head.e_phnum) return 0;
        if (pread(to, &load, sizeof load, head.e_phoff + i * sizeof load) != sizeof load) return 0;
        if (load.p_type == PT_GNU_STACK) break;
    }
    load = (Elf64_Phdr){
        .p_type = PT_LOAD, .p_flags = PF_R, .p_offset = at, .p_vaddr = BIG_AT, .p_paddr = BIG_AT,
        .p_filesz = BIG_BYTES, .p_memsz = BIG_BYTES, .p_align = DISK_BLOCK,
    };
    if (pwrite(to, &load, sizeof load, head.e_phoff + i * sizeof load) != sizeof load) return 0;
    if (lseek(to, at, SEEK_SET) != at) return 0;
    for (n = 0; n < DISK_BLOCKS; n++) {
        if (n && n % FILL_SAID == 0) printf("l4: faults fill %ld of %d blocks\n", n, DISK_BLOCKS);
        disk_fill(block, n);
        if (write(to, block, sizeof block) != sizeof block) return 0;
    }
    return !fsync(to) && !close(to);
}

static int holds_big(long n) {
    static __thread char want[DISK_BLOCK];
    disk_fill(want, n);
    return !memcmp((char *)BIG_AT + n * DISK_BLOCK, want, sizeof want);
}

/* The io thread that faults: each op touches a page no cache holds. */
static void *disk_faulter(void *arg) {
    (void)arg;
    for (;;) {
        disk_wait_paused();
        if (disk_failed || __atomic_load_n(&disk_stop, __ATOMIC_ACQUIRE)) break;
        if (disk_ops * STRIDE >= DISK_BLOCKS) disk_failed = 5;   /* every page is in: no more to read */
        else if (!holds_big(disk_ops * STRIDE)) disk_failed = 6;
        else disk_ops++;
    }
    disk_gone();
    return 0;
}

static long faults_signalled;
static int faults_over;

/* One alarm in 5 ms. The handler asks for the next as it ends: from a timer
 * that repeats, a handler slower than that would leave its thread no time. */
static int next_fault_alarm(void) {
    struct itimerval once = { .it_value = { .tv_usec = 5000 } };
    return setitimer(ITIMER_REAL, &once, 0);
}

static void on_fault_alarm(int sig) {
    struct stat root;
    (void)sig;
    /* A handler that makes calls, a file's among them. */
    if (!stat("/", &root)) __atomic_add_fetch(&faults_signalled, 1, __ATOMIC_RELAXED);
    char byte;
    if (pread(shared_fd, &byte, 1, 0) != 1) disk_failed = 7;
    if (!__atomic_load_n(&faults_over, __ATOMIC_RELAXED) && next_fault_alarm()) disk_failed = 8;
}

/* Touches a page of each window runs_beside left out, all FAULTERS at once,
 * and reads the same file by a call after each. */
static void *window_faulter(void *arg) {
    char elf[4];
    for (long n = AROUND; n < DISK_BLOCKS / 2; n += STRIDE)
        for (long k = 0; k < AROUND; k += FAULTERS) {
            if (!holds_big(n + k + (uintptr_t)arg)) return 0;
            if (pread(shared_fd, elf, sizeof elf, 0) != sizeof elf || memcmp(elf, ELFMAG, SELFMAG)) return 0;
        }
    return (void *)1;
}

/* Threads fault on the same windows at once, under a timer's signals. */
static int faults_together(void) {
    pthread_t th[FAULTERS];
    void *ok;
    struct sigaction act = { .sa_handler = on_fault_alarm, .sa_flags = SA_RESTART };
    struct itimerval none = {0};
    shared_fd = open("/proc/self/exe", O_RDONLY);
    if (shared_fd < 0 || sigaction(SIGALRM, &act, 0) || next_fault_alarm()) return 151;
    for (long i = 0; i < FAULTERS; i++) start(&th[i], window_faulter, (void *)i);
    int rc = 0;
    for (int i = 0; i < FAULTERS; i++) if (pthread_join(th[i], &ok) || !ok) rc = 152;
    __atomic_store_n(&faults_over, 1, __ATOMIC_RELAXED);
    if (setitimer(ITIMER_REAL, &none, 0)) return 151;
    if (!rc && (disk_failed || !faults_signalled)) rc = 153;
    printf("l4: faults together, %ld signals\n", faults_signalled);
    return rc;
}

/* A process killed while a fault of it reads leaves the file and the guest
 * usable: the parent faults on the same page next. */
static int killed_faulting(void) {
    for (int i = 0; i < FAULT_KILLS; i++) {
        struct timespec nap = { .tv_nsec = 5000000 };
        long n = DISK_BLOCKS / 2 + AROUND + (long)i * STRIDE;
        int status;
        pid_t child = fork();
        if (child < 0) return 154;
        if (!child) {
            pthread_t th;
            start(&th, window_faulter, 0);
            for (;; n += STRIDE) if (!holds_big(n % DISK_BLOCKS)) _exit(1);
        }
        if (nanosleep(&nap, 0) || kill(child, SIGKILL) || waitpid(child, &status, 0) != child) return 155;
        if (!WIFSIGNALED(status) || WTERMSIG(status) != SIGKILL) return 156;
        if (!holds_big(n)) return 157;
    }
    return 0;
}

/* An access PROGRAM's load does not allow. */
enum refused { STORE, FETCH };
static const char *const refused_name[] = { "store", "fetch" };
static __thread struct { int sig, code; uintptr_t at, rip; } refusal;
static __thread uintptr_t refused_sp;

/* Make `access` to `page`. on_refusal returns to refused_out. */
void refused_access(char *page, int access, uintptr_t *sp);
extern const char refused_out[];
__asm__(
    ".text\n"
    "refused_access:\n"
    "   push %rbx\n   push %rbp\n   push %r12\n   push %r13\n   push %r14\n   push %r15\n"
    "   mov %rsp, (%rdx)\n"
    "   test %esi, %esi\n"
    "   jnz 1f\n"
    "   movb $0, (%rdi)\n"
    "   jmp refused_out\n"
    "1: jmp *%rdi\n"
    ".globl refused_out\n"
    "refused_out:\n"
    "   pop %r15\n   pop %r14\n   pop %r13\n   pop %r12\n   pop %rbp\n   pop %rbx\n"
    "   ret\n");

static void on_refusal(int sig, siginfo_t *info, void *context) {
    greg_t *regs = ((ucontext_t *)context)->uc_mcontext.gregs;
    refusal.sig = sig;
    refusal.code = info->si_code;
    refusal.at = (uintptr_t)info->si_addr;
    refusal.rip = regs[REG_RIP];
    regs[REG_RSP] = refused_sp;
    regs[REG_RIP] = (greg_t)(uintptr_t)refused_out;
}

/* Whether `access` to block `n` is SIGSEGV there for its protection. */
static int is_refused(long n, enum refused access) {
    char *page = (char *)BIG_AT + n * DISK_BLOCK;
    refusal.sig = 0;
    refused_access(page, access, &refused_sp);
    if (refusal.sig == SIGSEGV && refusal.code == SEGV_ACCERR && refusal.at == (uintptr_t)page
        && (access == STORE || refusal.rip == (uintptr_t)page)) return 1;
    printf("l4: %s to block %ld: signal %d code %d at %lx, rip %lx\n", refused_name[access], n, refusal.sig,
           refusal.code, (unsigned long)refusal.at, (unsigned long)refusal.rip);
    return 0;
}

static pthread_barrier_t refused_start;

/* All FAULTERS go for one page at once: thread 0 reads it, thread 1 stores to
 * it and the others jump into it. */
static void *refused_toucher(void *arg) {
    uintptr_t id = (uintptr_t)arg, ok = 1;
    for (long i = 0; i < REFUSED; i++) {
        long n = DISK_BLOCKS - AROUND - (2 * REFUSED + i) * STRIDE;
        pthread_barrier_wait(&refused_start);
        if (!(id == 0 ? holds_big(n) : is_refused(n, id == 1 ? STORE : FETCH))) ok = 0;
    }
    return (void *)ok;
}

/* A store to PROGRAM's read-only load, and a jump into it, is SIGSEGV: when
 * the page has first to be read from the disk, once it is in, and while other
 * threads touch it too. Comes first, while no window is in memory. */
static int faults_refused(void) {
    struct sigaction act = { .sa_sigaction = on_refusal, .sa_flags = SA_SIGINFO }, old[3];
    static const int sigs[] = { SIGSEGV, SIGILL, SIGBUS };
    long cold = 0, warm = 0;
    for (int i = 0; i < 3; i++) if (sigaction(sigs[i], &act, &old[i])) return 158;
    for (long i = 0; i < 2 * REFUSED; i++) {
        long n = DISK_BLOCKS - AROUND - i * STRIDE;
        struct timespec from;
        clock_gettime(CLOCK_MONOTONIC, &from);
        if (!is_refused(n, i % 2)) return 159;
        cold += elapsed_us(&from);
        clock_gettime(CLOCK_MONOTONIC, &from);
        if (!is_refused(n, i % 2) || !is_refused(n, !(i % 2))) return 160;
        warm += elapsed_us(&from);
        if (!holds_big(n)) return 161;
    }
    pthread_t th[FAULTERS];
    void *ok;
    int rc = 0;
    if (pthread_barrier_init(&refused_start, 0, FAULTERS)) return 158;
    for (long i = 0; i < FAULTERS; i++) start(&th[i], refused_toucher, (void *)i);
    for (int i = 0; i < FAULTERS; i++) if (pthread_join(th[i], &ok) || !ok) rc = 162;
    for (int i = 0; i < 3; i++) if (sigaction(sigs[i], &old[i], 0)) return 158;
    if (!rc) printf("l4: faults refused, %ld us from the disk, %ld us in memory\n", cold / (2 * REFUSED),
                    warm / (4 * REFUSED));
    return rc;
}

/* `l4test tail`, from PROGRAM: touch its last whole block. */
static int tail(void) {
    return holds_big(DISK_BLOCKS - 2) ? 0 : 1;
}

/* PROGRAM, run again, faults on a block the run before it left in lxk's page
 * cache, beside one that is never there: it has its block, and does not wait
 * for the other's read. */
static int faults_beside_uncached(void) {
    for (int i = 0; i < TAILS; i++) {
        struct timespec from, nap = { .tv_nsec = 5000000 };
        int status;
        pid_t child = fork(), done;
        if (child < 0) return 163;
        if (!child) {
            execl("/proc/self/exe", "l4test", "tail", (char *)0);
            _exit(2);
        }
        clock_gettime(CLOCK_MONOTONIC, &from);
        while (!(done = waitpid(child, &status, WNOHANG)) && elapsed_us(&from) < TAIL_MS * 1000L) nanosleep(&nap, 0);
        if (!done) {
            printf("l4: faults tail %d hangs\n", i);
            if (kill(child, SIGKILL) || waitpid(child, &status, 0) != child) return 163;
            return 164;
        }
        if (done != child || !WIFEXITED(status) || WEXITSTATUS(status)) return 165;
    }
    printf("l4: faults beside uncached ok\n");
    return 0;
}

static int fault_steps(void) {
    int rc;
    setvbuf(stdout, 0, _IOLBF, 0);
    clock_gettime(CLOCK_MONOTONIC, &disk_from);
    if ((rc = faults_refused())) return rc;
    disk_step("beside_fault");
    if ((rc = runs_beside("fault", disk_faulter, FAULT_LATE_MAX)) && rc != 82) return rc;
    int slow = rc;
    disk_step("faults_together");
    if ((rc = faults_together())) return rc;
    if ((rc = killed_faulting())) return rc;
    if ((rc = faults_beside_uncached())) return rc;
    printf("l4: faults whole\n");
    if (!slow) printf("l4: faults ok\n");
    return slow;
}

static int faults(void) {
    int rc = fault_steps();
    if (rc) printf("l4: faults FAIL %d\n", rc);
    return rc;
}

/* `l4test bigfaults PROGRAM`: write PROGRAM, then run it. */
static int bigfaults(const char *path) {
    setvbuf(stdout, 0, _IOLBF, 0);
    if (!big_program(path)) {
        printf("l4: faults FAIL: no program, errno %d\n", errno);
        return 150;
    }
    execl(path, "l4test", "faults", (char *)0);
    printf("l4: faults FAIL: exec errno %d\n", errno);
    return 150;
}

static int queued_signals(void) {
    int sig = SIGRTMIN;
    sigset_t mask, saved, pending;
    sigemptyset(&mask);
    sigaddset(&mask, sig);
    if (sigprocmask(SIG_BLOCK, &mask, &saved)) return 33;
    for (int i = 1; i <= 2; ++i) {
        siginfo_t notice = {0};
        notice.si_signo = sig;
        notice.si_code = SI_QUEUE;
        notice.si_value.sival_int = i;
        if (syscall(SYS_rt_sigqueueinfo, getpid(), sig, &notice)) return 34;
    }
    for (int i = 1; i <= 2; ++i) {
        if (sigpending(&pending) || !sigismember(&pending, sig)) return 35;
        siginfo_t info;
        struct timespec zero = {0};
        if (sigtimedwait(&mask, &info, &zero) != sig ||
            info.si_value.sival_int != i || info.si_code != SI_QUEUE ||
            info.si_pid != getpid()) return 36;
    }
    if (sigpending(&pending) || sigismember(&pending, sig)) return 37;
    if (syscall(SYS_tgkill, getpid(), syscall(SYS_gettid), sig)) return 53;
    siginfo_t sent = {0};
    struct timespec zero = {0};
    if (syscall(SYS_rt_sigtimedwait, &mask, &sent, &zero, 8) != sig ||
        sent.si_code != SI_TKILL || sent.si_pid != getpid()) return 54;
    return sigprocmask(SIG_SETMASK, &saved, NULL) ? 38 : 0;
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "busy")) return busy_sibling();
    if (argc > 1 && !strcmp(argv[1], "naps")) {
        int how_status = how_vcpus_run();
        return how_status ? how_status : naps_beside_calls();
    }
    if (argc > 1 && !strcmp(argv[1], "ends")) return ends_beside_threads();
    if (argc > 1 && !strcmp(argv[1], "stall")) return stall();
    if (!noise_start()) return 48;
    if (argc > 2 && !strcmp(argv[1], "disk")) return disk(argv[2]);
    if (argc > 2 && !strcmp(argv[1], "bigfaults")) return bigfaults(argv[2]);
    if (argc > 1 && !strcmp(argv[1], "faults")) return faults();
    if (argc > 1 && !strcmp(argv[1], "tail")) return tail();
    int ends[2];
    char payload[4096] = { [4095] = 42 };
    if (pipe(ends) || write(ends[1], payload, sizeof payload) != sizeof payload) return 51;
    payload[4095] = 0;
    if (read(ends[0], payload, sizeof payload) != sizeof payload || payload[4095] != 42) return 52;
    close(ends[0]);
    close(ends[1]);
    int queued = queued_signals();
    if (queued) return queued;
    /* musl's sched_getparam wrapper can report ENOSYS without a syscall. */
    struct sched_param param = { .sched_priority = -1 };
    if (syscall(SYS_sched_getscheduler, 0) != SCHED_OTHER ||
        syscall(SYS_sched_getparam, 0, &param) || param.sched_priority) return 30;
    if (syscall(SYS_sched_getparam, 0, NULL) != -1 || errno != EINVAL) return 31;
    if (syscall(SYS_sched_getscheduler, -1) != -1 || errno != EINVAL) return 32;
    pid_t child = fork();
    if (child < 0) return 12;
    if (child == 0) __builtin_trap();
    int status;
    if (waitpid(child, &status, 0) != child ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGILL) return 13;
    wr("l4: child SIGILL ok\n");
    child = fork();
    if (child < 0) return 14;
    if (child == 0) {
        struct itimerval t = { .it_value = { .tv_usec = 10000 } };
        if (alarm(60) || alarm(0) == 0 || setitimer(ITIMER_REAL, &t, NULL)) _exit(15);
        for (;;) syscall(SYS_getpid);
    }
    if (waitpid(child, &status, 0) != child ||
        !WIFSIGNALED(status) || WTERMSIG(status) != SIGALRM) return 16;
    wr("l4: child SIGALRM ok\n");
    for (int fault = 0; fault < 2; ++fault) {
        child = fork();
        if (child < 0) return 17;
        if (child == 0) {
            if (fault) __asm__ volatile ("hlt");
            else __asm__ volatile ("xor %%eax, %%eax; mov (%%rax), %%eax" ::: "rax", "memory");
            _exit(18);
        }
        if (waitpid(child, &status, 0) != child ||
            !WIFSIGNALED(status) || WTERMSIG(status) != SIGSEGV) return 19;
    }
    wr("l4: child SIGSEGV ok\n");
    volatile unsigned char *page = mmap(NULL, 4096, PROT_READ | PROT_WRITE,
                                        MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (page == MAP_FAILED) return 20;
    *page = 42;
    child = fork();
    if (child < 0) return 21;
    if (child == 0) {
        if (munmap((void *)page, 1)) _exit(22);
        _exit(*page);
    }
    if (waitpid(child, &status, 0) != child || !WIFSIGNALED(status) ||
        WTERMSIG(status) != SIGSEGV || *page != 42 || munmap((void *)page, 4096)) return 23;
    wr("l4: munmap isolated\n");
    int preempted = preemption();
    if (preempted) return preempted;
    int handler_status = check_handlers();
    if (handler_status) return handler_status;
    int context_status = handler_context();
    if (context_status) return context_status;
    int cancel_status = cancel_blocked();
    if (cancel_status) return cancel_status;
    int guard_status = guards_beside_code();
    if (guard_status) return guard_status;
    pthread_t worker;
    pthread_t a;
    pthread_t b;
    char buf[4];
    int n;

    pthread_t threads[WORKERS];
    for (int i = 0; i < WORKERS; i++) {
        if (pthread_cond_init(&cv[i], 0)) return 7;
    }
    for (int i = 0; i < WORKERS; i++) {
        start(&threads[i], sync_worker, (void *)(intptr_t)i);
    }
    for (int i = 0; i < WORKERS; i++) {
        if (pthread_join(threads[i], 0)) return 8;
    }
    if (steps != WORKERS * ROUNDS) return 9;
    unsigned seen = 0;
    for (int i = 0; i < WORKERS; i++) seen |= placement[i];
    if (seen != (1u << WORKERS) - 1) return 22;
    wr("l4: four vcpus ok\n");
    wr("l4: stress ");
    wr_u(steps);
    wr(" ok\n");
    wr("l4: sync ok\n");

    start(&a, pong, (void *)(intptr_t)0);
    start(&b, pong, (void *)(intptr_t)1);
    __atomic_store_n(&go, 1, __ATOMIC_RELEASE);
    futex(&go, FUTEX_WAKE | FUTEX_PRIVATE, 2);
    if (pthread_join(a, 0) || pthread_join(b, 0)) return 10;
    wr("l4: futex 1000 ");
    wr_u(cycles);
    wr("\n");

    /* Cross repeated VcpuRun budget boundaries without a guest halt. */
    struct timespec ts;
    for (int i = 0; i < 100001; i++) {
        if (syscall(SYS_clock_gettime, CLOCK_MONOTONIC, &ts)) return 12;
    }
    wr("l4: resumed ok\n");
    int how_status = how_vcpus_run();
    if (how_status) return how_status;
    int clock_status = clock_beside_lock_holder();
    if (clock_status) return clock_status;
    int unmap_status = ring3_beside_munmap();
    if (unmap_status) return unmap_status;
    int ready_status = ready_beside_long_call();
    if (ready_status) return ready_status;
    int alone_status = alone_after_sibling_left();
    if (alone_status) return alone_status;
    int walk_status = calls_beside_path_walks();
    if (walk_status) return walk_status;
    int nap_status = naps_beside_calls();
    if (nap_status) return nap_status;
    int end_status = ends_beside_threads();
    if (end_status) return end_status;

    start(&worker, other, 0);
    n = (int)read(0, buf, 4);
    wr("l4: got ");
    if (n > 0) {
        write(1, buf, (unsigned long)n);
    }
    wr("\n");
    if (pthread_join(worker, 0)) return 11;
    return 0;
}
