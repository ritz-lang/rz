cd /home/aaron/dev/ritz-lang/rz-task-7455
rm -f $TMPDIR/qmp.sock
BOOTER=$TMPDIR/prof_boot2.sh bash $TMPDIR/boot.sh spw > $TMPDIR/spw.out 2>&1 &
for i in $(seq 1 600); do grep -aqs "src is read-only" /dev/shm/r7455/*/selfbuild.log && break; sleep .2; done
timeout 80 python3 $TMPDIR/sampw.py ${1:-out/ritz1/debug/harland.elf} 0 35 > $TMPDIR/sampw2.out 2>&1
wait
