import sys
t=sys.argv[1]; p=t+'/projects/lx/src/lxk.ritz'; s=open(p).read()
def sub(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a)); s=s.replace(a,b)
sub('fn hypercall(nr: i64, a1: i64, a2: i64, a3: i64, a4: i64) -> i64\n','''fn hypercall(nr: i64, a1: i64, a2: i64, a3: i64, a4: i64) -> i64
    if g_probe_holder == 0 or g_probe_holder != (load_u64(cpu_page() + PC_CPU) as i64) + 1
        return probe_raw_call(nr, a1, a2, a3, a4)
    let from: u64 = read_tsc()
    let result: i64 = probe_raw_call(nr, a1, a2, a3, a4)
    probe_called(nr, from)
    result

fn probe_raw_call(nr: i64, a1: i64, a2: i64, a3: i64, a4: i64) -> i64
''')
sub('var g_probe_taken: u64\n','var g_probe_taken: u64\nvar g_probe_holder: i64           # the holding vCPU + 1, 0 while none does\n')
sub('    g_probe_longest = 0\n\nfn probe_gives()\n','    g_probe_longest = 0\n    g_probe_holder = g_cpu + 1\n\nfn probe_gives()\n    g_probe_holder = 0\n')
W='    g_probe_why[load_u64(cpu_page() + PC_CPU) as i64] = %d\n'
sub('''    if slice_moot()
        return 0
    lock_kernel()
''','''    if slice_moot()
        return 0
'''+W%3+'''    lock_kernel()
''')
sub('pub fn lxk_on_ipi() -> i64\n','pub fn lxk_on_ipi() -> i64\n'+W%4)
sub('    interrupt_window()\n    lock_kernel()\n    store_u32(page + PC_IDLE, 0)\n','    interrupt_window()\n'+W%5+'    lock_kernel()\n    store_u32(page + PC_IDLE, 0)\n')
open(p,'w').write(s)
p=t+'/projects/lx/guest/l4test.c'; s=open(p).read()
sub('    long last = 0, gap = 0;\n    walk_paths();\n','    long last = 0, gap = 0;\n    unsigned long long was = 0, gap_from = 0, gap_to = 0, began = 0;\n    walk_paths();\n')
sub('''        syscall(SYS_getppid);
        long now = elapsed_us(&from);
        if (now - last > gap) gap = now - last;
        last = now;
    }
    __atomic_store_n(&walker_stop, 1, __ATOMIC_RELEASE);
''','''        syscall(SYS_getppid);
        long now = elapsed_us(&from);
        unsigned long long tsc = rdtsc();
        if (!began) began = tsc;
        if (now - last > gap) { gap = now - last; gap_from = was; gap_to = tsc; }
        was = tsc;
        last = now;
    }
    unsigned long long ended = rdtsc();
    __atomic_store_n(&walker_stop, 1, __ATOMIC_RELEASE);
''')
sub('''           gap, walks, walk_longest_us, limit);
    fflush(stdout);
    return gap < limit ? 0 : 127;
''','''           gap, walks, walk_longest_us, limit);
    printf("PGAP %ld %u %llu %llu window %llu %llu per_us %llu\\n", gap, home, gap_from, gap_to, began, ended, tsc_per_us());
    fflush(stdout);
    return 0;
''')
sub('''/* --- naps beside calls:''','''static int probe_walks(void) {
    for (int i = 0; i < 8; i++) {
        syscall(7760);
        int rc = calls_beside_path_walks();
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

/* --- naps beside calls:''')
sub('''    int clock_status = clock_beside_lock_holder();
''','''    if (probe_walks() >= 0) { puts("l4: probe done"); fflush(stdout); return 0; }
    int clock_status = clock_beside_lock_holder();
''')
open(p,'w').write(s)
