# mq_timedreceive_5-3 loop: a caught signal lost in lx's mq rerun loop

Linux (debian:trixie, glibc 2.41): 0 of 40 fail. lx (Open POSIX boot on
e4514e7a3, TCG): 16 of 40 end ETIMEDOUT at the 5 s deadline, never EINTR.

Build (glibc, like the suite):
    docker run --rm -v "$PWD:/r" debian:trixie sh -c \
        'apt-get -qq update && apt-get -qq install -y gcc && gcc -O1 -march=x86-64 -o /r/mq53 /r/mq53.c'

Run under lx: put the binary in place of a case of a built Open POSIX suite
copy (cp -al the suite, then replace
conformance/interfaces/mq_timedreceive/mq_timedreceive_5-3.run-test) and
    python3 projects/harland/tools/lx_posix.py <suite-copy> <new-out-dir> --only mq_timedreceive_5-3
The serial log (<out>/0/lx_l9_boot.log) prints "iter N: ..." per failure and
"loop53 fails=K of 40".
