import os
t=os.environ['TMPDIR']
s=open('projects/lx/guest/c6test.c').read()
a='sys1(SYS_exit, r == -ETIMEDOUT ? 0 : 1);'
assert s.count(a)==1
s=s.replace(a,'sys1(SYS_exit, r == -ETIMEDOUT ? 0 : (r < 0 && r > -200 ? -r : 200));')
i=s.index('    if (sp[0] > 1 && has(argv[1], len(argv[1]), "exec-smp")) {')
s=s[:i]+'''    if (1) {
        struct timespec64 t0, t1;
        sys2(SYS_clock_gettime, 1, &t0);
        int n = 0, bad = 0;
        do {
            int st = mq_receive_stopped();
            n++;
            if (st) { bad++; out("mqstop "); out_num(n); out(" status "); out_num(st >> 8); out("\\n"); }
            sys2(SYS_clock_gettime, 1, &t1);
        } while (t1.sec - t0.sec < 75);
        out("mqstops bad "); out_num(bad); out(" of "); out_num(n); out("\\n");
        sys1(SYS_exit, 0);
    }
'''+s[i:]
open(t+'/mq/mq.c','w').write(s)
