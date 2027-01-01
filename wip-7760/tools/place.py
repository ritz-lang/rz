# place.py TREE: probe both failing rows where the full run has them, 6 repeats each.
import sys
p=sys.argv[1]+'/projects/lx/guest/l4test.c'; s=open(p).read()
def sub(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a)); s=s.replace(a,b)
i=s.index('static int probe_walks(void) {'); j=s.index('/* --- naps beside calls:',i)
s=s[:i]+s[j:]
sub('''static int clock_beside_lock_holder(void) {''','''static int probe_row(int (*row)(void)) {
    for (int i = 0; i < 6; i++) {
        syscall(7760);
        int rc = row();
        syscall(7760);
        if (rc) return rc;
        for (int k = 0; k < 12; k++) {
            struct timespec nap = { 0, 15000000 };
            printf("TSYNC %llu\\n", rdtsc());
            fflush(stdout);
            nanosleep(&nap, 0);
        }
    }
    return 0;
}

static int clock_beside_lock_holder(void) {''')
sub('''    long last = 0, gap = 0;
    holder_stop = 0;
    start(&holder, lock_holder, &holder_stop);
''','''    long last = 0, gap = 0;
    unsigned long long was = 0, gap_from = 0, gap_to = 0, began = 0;
    holder_stop = 0;
    start(&holder, lock_holder, &holder_stop);
    unsigned home = this_cpu();
''')
sub('''        long now = elapsed_us(&from);
        if (now - last > gap) gap = now - last;
        last = now;
    }
    __atomic_store_n(&holder_stop, 1, __ATOMIC_RELEASE);
''','''        long now = elapsed_us(&from);
        unsigned long long tsc = rdtsc();
        if (!began) began = tsc;
        if (now - last > gap) { gap = now - last; gap_from = was; gap_to = tsc; }
        was = tsc;
        last = now;
    }
    unsigned long long ended = rdtsc();
    unsigned left = this_cpu();
    __atomic_store_n(&holder_stop, 1, __ATOMIC_RELEASE);
''')
sub('''           gap, holder_calls, holder_longest_us, limit);
    fflush(stdout);
    return gap < limit ? 0 : 61;
''','''           gap, holder_calls, holder_longest_us, limit);
    printf("PGAP %ld %u %llu %llu window %llu %llu per_us %llu row clock end vcpu%u\\n", gap, home, gap_from, gap_to, began, ended, tsc_per_us(), left);
    fflush(stdout);
    return 0;
''')
sub('per_us %llu\\n", gap, home, gap_from, gap_to, began, ended, tsc_per_us());','per_us %llu row walks\\n", gap, home, gap_from, gap_to, began, ended, tsc_per_us());')
sub('''    if (probe_walks() >= 0) { puts("l4: probe done"); fflush(stdout); return 0; }
''','')
sub('= clock_beside_lock_holder();','= probe_row(clock_beside_lock_holder);')
sub('= calls_beside_path_walks();','= probe_row(calls_beside_path_walks);')
open(p,'w').write(s)
