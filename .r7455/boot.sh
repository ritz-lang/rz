#!/bin/bash
# boot.sh NAME: self-build boot at 16 CPUs, counters to $TMPDIR/NAME
cd /home/aaron/dev/ritz-lang/rz-task-7455
d="$TMPDIR/$1"; mkdir -p "$d"; mkdir -p /dev/shm/r7455
TMPDIR=/dev/shm/r7455 SMP=${CPUS:-16} GUEST_MEM=${MEM:-4G} PEAK_BUDGET_MIB=3000 REFERENCE=0 REQUIRE_KVM=1 KEEP_WORK="$d" bash ${BOOTER:-projects/harland/tools/test_selfbuild_boot.sh} > "$d/run.log" 2>&1
echo "exit $?" >> "$d/run.log"
tail -4 "$d/run.log" | cut -c1-200
python3 - "$d/selfbuild.log" <<'P'
import sys,re,collections
t=open(sys.argv[1],errors='replace').read().replace('\r','')
L=[l.split('counters ',1)[1] for l in t.split('\n') if '[selfbuild] counters ' in l]
sec=None; ap=collections.Counter(); apmax=collections.Counter()
for l in L:
    if l in('CPUS','OVER_BUDGET','KINDS','TIME','FORWARDED') or l.startswith('FORWARD_TIME'): sec=l; continue
    if sec=='CPUS':
        m=re.match(r'(\d+) .*over_budget (\d+)(.*)',l)
        if m and int(m[1])<2: print('cpu',m[1],'over',m[2],m[3])
        if m: ap['total']+=int(m[2])
    if sec=='OVER_BUDGET':
        c,s,n,_,mx=l.split()
        if c=='0': print('  cpu0',s,n,'max_us',int(mx)//1000)
        else: ap[s]+=int(n); apmax[s]=max(apmax[s],int(mx)//1000)
for k,v in ap.most_common(): print('  AP',k,v,'max_us',apmax[k])
P
