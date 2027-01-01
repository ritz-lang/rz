#!/bin/bash
# The tip's ritz1, then the two images: wt-clock (#7708's commit), wt-base (with the clock fix reverted).
set -eu; cd "$TMPDIR"
run() { nice -n 19 taskset -c 88-95 "$@"; }
(cd wt-clock && run make -C projects/ritz ritz1-bootstrap) > b7708-ritz1.log 2>&1 || { echo "ritz1 FAILED"; tail -5 b7708-ritz1.log; exit 1; }
cp -p wt-clock/projects/ritz/ritz1/build/ritz1{,_bootstrap} wt-base/projects/ritz/ritz1/build/
rc=0
for a in clock base; do
  (cd wt-$a && run bash projects/indium/tools/build_os.sh ritz1) > b7708-$a.log 2>&1 || { rc=1; echo "$a FAILED"; grep -E 'error' b7708-$a.log | head; }
  echo "$a: $(tail -1 b7708-$a.log)"
done
exit $rc
