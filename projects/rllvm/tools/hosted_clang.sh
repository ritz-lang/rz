#!/bin/sh
# `clang` for hosted_suites.py: an optimized hosted .ll goes to rllvm, and any
# other command, or a module rllvm refuses, to the real clang. The module's
# fate goes to the log. Not Python: rz's tests count the Python processes a
# build starts.
#
# HOSTED_SUITES_RLLVM, HOSTED_SUITES_CLANG: the two compilers.
# HOSTED_SUITES_LOG: `built <module>` or `refused <module>: <why>`, one a line.

compile=no optimized=no hosted=yes module=
for arg in "$@"; do
    case $arg in
        -c) compile=yes ;;
        -O1 | -O2 | -O3 | -Os | -Oz) optimized=yes ;;
        --target=x86_64-unknown-linux-gnu) ;;
        --target=*) hosted=no ;;
        *.ll) module=$arg ;;
    esac
done
if [ "$compile$optimized$hosted" != yesyesyes ] || [ -z "$module" ]; then
    exec "$HOSTED_SUITES_CLANG" "$@"
fi

# The same command without the section flags, which rllvm does not have.
try_rllvm() {
    for arg in "$@"; do
        shift
        case $arg in
            -ffunction-sections | -fdata-sections) ;;
            *) set -- "$@" "$arg" ;;
        esac
    done
    "$HOSTED_SUITES_RLLVM" "$@" 2>&1
}

if why=$(try_rllvm "$@"); then
    echo "built $module" >>"$HOSTED_SUITES_LOG"
    exit 0
fi
echo "refused $module: $(echo "$why" | tr '\n' ' ')" >>"$HOSTED_SUITES_LOG"
exec "$HOSTED_SUITES_CLANG" "$@"
