# Freeze the compilers and the generator so a batch never sees a rebuild.
R=/home/aaron/dev/ritz-lang/rz-task-7657/projects/ritz; S=$TMPDIR/snap/ritz
rm -rf $TMPDIR/snap; mkdir -p $S/ritz1/build; cp -r $R/ritz0 $R/runtime $R/tools $R/ritzlib $R/grammars $S/; cp $R/ritz1/build/ritz1 $R/ritz1/build/ritz1_bootstrap $S/ritz1/build/; cp $R/*.py $S/
