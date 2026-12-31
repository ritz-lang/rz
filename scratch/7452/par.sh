# P one-home pools in P processes: sum of create+commit throughput
for P in 1 2 4 8 16; do for t in 1 2 3; do
 rm -f /dev/shm/r7452/x*.img
 s=$(date +%s%N)
 for i in $(seq $P); do ./sc /dev/shm/r7452/x$i.img 1 sealed 1500 0 > runs/par.$P.$t.$i & done; wait
 e=$(date +%s%N)
 python3 - $P $t $(( (e-s)/1000000 )) <<'PY'
import sys
P,t,ms=sys.argv[1:]
cpu=[]
for i in range(1,int(P)+1):
    c=0
    for l in open(f'runs/par.{P}.{t}.{i}'):
        r=l.split(',')
        if r[0]=='ROW': c+=int(r[2])*int(r[4])
    cpu.append(c/1e6)
print(f'P={P} t={t} wall_ms={ms} phase_cpu_ms_mean={sum(cpu)/len(cpu):.0f} pools_per_s={int(P)*1000/int(ms):.2f}')
PY
done; done
