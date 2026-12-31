D=$TMPDIR/prof; cp ${2:-$TMPDIR/bench1/home.qcow2} $D/home.qcow2; rm -f /tmp/r7565-qmp.sock; mapfile -t A < ${3:-$D/argv}
exec python3 $D/probe.py $1 $D/s.log 3000 $D/s.json bench x -- "${A[@]}"
