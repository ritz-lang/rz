cd /home/aaron/dev/ritz-lang/rz-task-7455
rm -f $TMPDIR/qmp.sock; T=$TMPDIR
( TMPDIR=/dev/shm/r7455 LOAD=projects/harland/tools/load_jobs/six.txt SMP=16 GUEST_MEM=12G REQUIRE_KVM=1 SKIP_BUILD=1 bash $T/prof_boot2.sh > $T/six_s.log 2>&1 ) &
for i in $(seq 1 1500); do grep -aqs "jobs at once" /dev/shm/r7455/*/selfbuild.log && break; sleep .2; done
sleep 15
timeout 60 python3 $T/samp0.py out/ritz1/debug/harland.elf 0 25 > $T/samp0.out 2>&1
wait
