for i in 1 2 3; do for b in 0 4; do for a in base clock; do bash $TMPDIR/lane.sh $TMPDIR/wt-$a thr$a$((i+2)) 88-93 5:$b; done; done; done; echo d > $TMPDIR/runs/thr2.done
