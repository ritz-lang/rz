#!/bin/bash
# #7510: lane.sh LANE [cpu-list]: svm install boots until $TMPDIR/stop exists.
# Serial silence: registers at 30 s, RAM at 60, 150 (past linuxinit's 120 s
# timeout) and 200 s; our QEMU is ended at 320 s of silence or 1500 s wall.
cd /home/aaron/.cache/adele-tmp/ritz-task-7510/old || exit 2
T=/home/aaron/.cache/adele-tmp/ritz-task-7510; EV=$T/ev; L=$1
export PATH=$T/bin:$PATH LX_CPUS=${2:-}
AT=(30 60 150 200); i=0
while [ ! -e $T/stop-trc ]; do
    i=$((i+1)); name=$L-$i; w=$EV/$name; sock=$T/$name.mon
    rm -rf "$w"; mkdir -p "$w"; start=$(date +%s); load=$(cut -d' ' -f1 /proc/loadavg)
    SKIP_BUILD=1 LX_MONITOR="unix:$sock,server,nowait" LX_PIDFILE=$w/qemu.pid STAGES=install KEEP_WORK="$w" \
        bash projects/harland/tools/test_lx_linux_boot.sh svm > "$w/out" 2>&1 &
    r=$!; next=0; maxq=0; why=""
    while kill -0 $r 2>/dev/null; do
        sleep 2; log=$w/lx_linux_install.log; now=$(date +%s)
        [ -S "$sock" ] && [ -f "$log" ] || continue
        q=$((now - $(stat -c %Y "$log"))); ((q>maxq)) && maxq=$q
        ((q<30)) && next=0
        if ((next<4 && q>=AT[next])); then
            ram=ram; ((next==0)) && ram=
            echo "$name snap q=$q after: $(tail -c 80 "$log" | tr -c '[:print:]' ' ')"
            python3 $T/hsnap.py "$sock" "$w/snap-q$q" $ram >> "$w/snaps.out" 2>&1; next=$((next+1))
        fi
        ((q>=320)) && why="silent$q"; ((now-start>=1500)) && why=hard
        [ -n "$why" ] && { kill "$(cat "$w/qemu.pid")"; break; }
    done
    wait $r; rc=$?; v=pass; grep -q 'PASS (install)' "$w/out" || v=FAIL
    echo -e "$name\t$(date -u +%T)\trc=$rc\t$v\tsecs=$(($(date +%s)-start))\tmaxquiet=$maxq\tload=$load\t$why" | tee -a $T/summary.tsv
    rm -f "$sock"
    if [ $v = pass ]; then mkdir -p $T/trcpass; cp "$w/lx_linux_install.log" $T/trcpass/$name.log; rm -rf "$w"; else echo "$name KEPT $w"; [ $(($(date +%s)-start)) -lt 10 ] && break; [ $rc = 3 ] && break; [ -n "$why" ] && touch $T/stop-trc; fi
done
echo "$L DONE"
