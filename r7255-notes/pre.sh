r(){ n=$1; shift; "$@" > $TMPDIR/pre-$n.log 2>&1; echo "$n rc=$?"; }
r docs make -C projects/ritz check-doc-examples
r ratchets make -C projects/ritz tools-ratchets
r suite make -C projects/ritz suite-count
r harland ./rz test harland
r ritzlib ./rz test ritz/ritzlib/tests
r unit make -C projects/ritz unit
r authd1 ./rz build authd --compiler ritz1
r authdb ./rz test authd --compiler ritz1_bootstrap
r harlandb ./rz test harland --compiler ritz1_bootstrap
r prism ./rz test prism
echo pre done
