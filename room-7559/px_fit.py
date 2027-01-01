import sys
p=sys.argv[1]+'/projects/lx/src/lxk.ritz'; s=open(p).read()
def rep(a,b,n=1):
    global s
    assert s.count(a)==n,(s.count(a),a); s=s.replace(a,b)
rep('''var g_px_n: [528]u64
var g_px_c: [528]u64
var g_px_pid_c: [256]u64
var g_px_pid_n: [256]u64
''','''# The counters, in the unused top half of /etc/group's area: PX_STATES cycle
# qwords, then as many counts, then PX_PIDS cycle qwords.
const PX_C_GPA: u64 = 0x10E000
const PX_N_GPA: u64 = 0x10F080
const PX_PID_GPA: u64 = 0x10F8C0

fn px_add(base: u64, index: i64, by: u64)
    let at: u64 = base + (index as u64) * 8
    store_u64(at, load_u64(at) +% by)

fn px_get(base: u64, index: i64) -> u64
    load_u64(base + (index as u64) * 8)

fn px_hit(index: i64)
    let p: *u32 = (PX_N_GPA + (index as u64) * 4) as *u32
    *p = *p +% 1

fn px_hits(index: i64) -> u64
    let p: *u32 = (PX_N_GPA + (index as u64) * 4) as *u32
    *p as u64

''')
rep('const PX_PIDS: i64 = 256','const PX_PIDS: i64 = 128')
rep('        g_px_c[g_px_now] += spent\n','        px_add(PX_C_GPA, g_px_now, spent)\n')
rep('            g_px_pid_c[pid] += spent\n            g_px_pid_n[pid] += 1\n','            px_add(PX_PID_GPA, pid, spent)\n')
rep('    g_px_n[state] += 1\n','    px_hit(state)\n')
rep('''        if g_px_n[i] != 0 or g_px_c[i] != 0
            px_line("state", i, g_px_n[i], g_px_c[i])
''','''        if px_hits(i) != 0
            px_line("state", i, px_hits(i), px_get(PX_C_GPA, i))
''')
rep('''        if g_px_pid_n[i] != 0
            px_line("pid", i, g_px_pid_n[i], g_px_pid_c[i])
''','''        if px_get(PX_PID_GPA, i) != 0
            px_line("pid", i, 1, px_get(PX_PID_GPA, i))
''')
open(p,'w').write(s)
