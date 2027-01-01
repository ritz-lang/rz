import sys
src,out,root=sys.argv[1:]; x=open(src).read()
def rep(a,b):
    global x
    assert x.count(a)==1,(x.count(a),a); x=x.replace(a,b)
rep('SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"',f'SCRIPT_DIR="{root}/projects/harland/tools"')
rep('install|reboot|net|storm|serve|prism) ;;','install|reboot|net|storm|serve|prism|bench) ;;')
rep('    --dir "$WORK/authd:/etc/authd" \\\n','    --dir "$WORK/authd:/etc/authd" --dir "$BENCH_DIR:/share/bench" \\\n')
rep('-o size=512M','-o size=16G')
rep('WORK="$(mktemp -d)"\n','WORK="$(mktemp -d)"\nHOME_DISK="$WORK/none"\n')
rep('HOME_DISK="$WORK/home.qcow2"','HOME_DISK="/dev/shm/r7559-home-$$.qcow2"')
rep('    rm -rf "$WORK"\n','    rm -rf "$WORK" "$HOME_DISK"\n')
rep('"${ACCEL_ARGS[@]}" -smp "$cpus" -m 2G','"${ACCEL_ARGS[@]}" -smp "$cpus" -m 4G')
rep('if wants reboot; then\n','if wants bench; then\n    boot bench bench 4; exit $?\nfi\nif wants reboot; then\n')
open(out,'w').write(x)
