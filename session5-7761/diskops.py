import sys,re
t=sys.argv[1]
p=f'{t}/projects/lx/guest/l4test.c'; s=open(p).read()
def sub(a,b,n=1):
    global s
    assert s.count(a)>=1,a
    s=s.replace(a,b) if n==0 else s.replace(a,b,n)
sub('static void *disk_syncer(void *arg) {','''static inline unsigned long long ptsc(void) { unsigned a, d; __asm__ volatile("rdtsc" : "=a"(a), "=d"(d)); return (unsigned long long)d << 32 | a; }
#define POPS 2000
static struct { unsigned long long from, mid, to; unsigned cpu; int turn; } pop[POPS];
static struct { unsigned long long from, to; int turn; } pslice[64];
static int pslices;

static void *disk_syncer(void *arg) {''')
sub('''        if (pwrite(fd, block, sizeof block, at * DISK_BLOCK) != sizeof block || fsync(fd)) disk_failed = 2;
        disk_ops++;''','''        long op = disk_ops;
        unsigned pcpu = 0; syscall(SYS_getcpu, &pcpu, 0, 0);
        unsigned long long t0 = ptsc(), t1;
        if (pwrite(fd, block, sizeof block, at * DISK_BLOCK) != sizeof block) disk_failed = 2;
        t1 = ptsc();
        if (fsync(fd)) disk_failed = 2;
        if (op < POPS) { pop[op].from = t0; pop[op].mid = t1; pop[op].to = ptsc(); pop[op].cpu = pcpu; }
        disk_ops++;''')
sub('''        if (pread(fd, got, sizeof got, n * DISK_BLOCK) != sizeof got || memcmp(got, want, sizeof got)) disk_failed = 4;
        disk_ops++;''','''        long op = disk_ops;
        unsigned pcpu = 0; syscall(SYS_getcpu, &pcpu, 0, 0);
        unsigned long long t0 = ptsc();
        if (pread(fd, got, sizeof got, n * DISK_BLOCK) != sizeof got || memcmp(got, want, sizeof got)) disk_failed = 4;
        if (op < POPS) { pop[op].from = pop[op].mid = t0; pop[op].to = ptsc(); pop[op].cpu = pcpu; }
        disk_ops++;''')
sub('''        int turn = i % TURNS;
        disk_set_paused(turn == LOOP);''','''        int turn = i % TURNS;
        disk_set_paused(turn == LOOP);
        if (pslices < 64) { pslice[pslices].from = ptsc(); pslice[pslices].turn = turn; }''')
sub('''        ops[turn] += __atomic_load_n(&disk_ops, __ATOMIC_ACQUIRE) - ops_from;
    }
    disk_set_paused(0);''','''        ops[turn] += __atomic_load_n(&disk_ops, __ATOMIC_ACQUIRE) - ops_from;
        if (pslices < 64) pslice[pslices++].to = ptsc();
    }
    disk_set_paused(1);
    probe_ops();
    disk_set_paused(0);''')
sub('''static struct computing computing_late(void) {''','''static void probe_ops(void) {
    long n = disk_ops < POPS ? disk_ops : POPS;
    while (!__atomic_load_n(&disk_idle, __ATOMIC_ACQUIRE)) { struct timespec nap = {0, 5000000}; nanosleep(&nap, 0); }
    n = disk_ops < POPS ? disk_ops : POPS;
    for (int k = 0; k < pslices; k++) printf("PSLICE %d %llu %llu\\n", pslice[k].turn, pslice[k].from, pslice[k].to);
    for (long i = 0; i < n; i++) {
        pop[i].turn = -1;
        for (int k = 0; k < pslices; k++) if (pop[i].to > pslice[k].from && pop[i].to <= pslice[k].to) pop[i].turn = pslice[k].turn;
        printf("POP %ld %d %u %llu %llu %llu\\n", i, pop[i].turn, pop[i].cpu, pop[i].from, pop[i].mid, pop[i].to);
    }
    fflush(stdout);
    for (int pick = 0; pick < 6; pick++) {
        int turn = pick < 4 ? 0 : 2; long best = -1;
        for (long i = 0; i < n; i++)
            if (pop[i].turn == turn && (best < 0 || pop[i].to - pop[i].from > pop[best].to - pop[best].from)) best = i;
        if (best < 0) continue;
        printf("PSLOW %ld %d %u %llu %llu %llu\\n", best, turn, pop[best].cpu, pop[best].from, pop[best].mid, pop[best].to);
        fflush(stdout);
        syscall(7760, 1, pop[best].from, pop[best].to);
        pop[best].turn = 9;
    }
    pslices = 0;
    printf("PDONE\\n"); fflush(stdout);
}

static struct computing computing_late(void) {
    syscall(7760, 0);''')
open(p,'w').write(s)
for f,a,b in((f'{t}/projects/lx/src/lxk.ritz','PROBE_EVENTS: i64 = 600','PROBE_EVENTS: i64 = 6000'),(f'{t}/projects/harland/kernel/src/probe7760.ritz','SEG_KEEP: i64 = 4000','SEG_KEEP: i64 = 40000'),(f'{t}/projects/harland/kernel/src/vm/svm.ritz','PROBE_KEEP: i64 = 1500','PROBE_KEEP: i64 = 3000')):
    x=open(f).read(); assert a in x,f; open(f,'w').write(x.replace(a,b))
