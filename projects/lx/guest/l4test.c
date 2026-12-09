/* Static musl pthread: mutex, cond, join, a futex ping-pong, and a blocked read. */
#include <pthread.h>
#include <stdint.h>
#include <unistd.h>
#include <sys/syscall.h>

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
static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static int ready;
static int go;
static int turn;
static unsigned long long cycles;

static void *sync_worker(void *arg) {
    (void)arg;
    pthread_mutex_lock(&mu);
    ready = 1;
    pthread_cond_signal(&cv);
    pthread_mutex_unlock(&mu);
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
    pthread_create(th, &attr, fn, arg);
    pthread_attr_destroy(&attr);
}

int main(void) {
    pthread_t worker;
    pthread_t a;
    pthread_t b;
    char buf[4];
    int n;

    start(&worker, sync_worker, 0);
    pthread_mutex_lock(&mu);
    while (!ready) {
        pthread_cond_wait(&cv, &mu);
    }
    pthread_mutex_unlock(&mu);
    pthread_join(worker, 0);
    wr("l4: sync ok\n");

    start(&a, pong, (void *)(intptr_t)0);
    start(&b, pong, (void *)(intptr_t)1);
    __atomic_store_n(&go, 1, __ATOMIC_RELEASE);
    futex(&go, FUTEX_WAKE | FUTEX_PRIVATE, 2);
    pthread_join(a, 0);
    pthread_join(b, 0);
    wr("l4: futex 1000 ");
    wr_u(cycles);
    wr("\n");

    start(&worker, other, 0);
    n = (int)read(0, buf, 4);
    wr("l4: got ");
    if (n > 0) {
        write(1, buf, (unsigned long)n);
    }
    wr("\n");
    pthread_join(worker, 0);
    return 0;
}
