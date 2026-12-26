# A listener on 127.0.0.1 and a client in the same guest: the ticket's nc
# alone first, then three served clients, the port binding again after its
# nc exits and after one is killed listening. Each step says on stderr what
# it starts and how it ended, and no wait lasts more than a few seconds.
# Prints loopback-lo-1lo-2lo-3 when every client reached its listener.

say() { echo "loopback: $*" >&2; }

# Wait for job $1, named $2, for $3 seconds; then TERM it, and KILL it two
# seconds later. Leaves its status in rc.
reap() {
    say "$2: wait, pid $1"
    (
        sleep "$3" < /dev/null > /dev/null 2>&1
        say "$2: still running after $3 s, sending TERM"
        kill "$1" 2> /dev/null
        sleep 2 < /dev/null > /dev/null 2>&1
        say "$2: still running after TERM, sending KILL"
        kill -9 "$1" 2> /dev/null
    ) > /dev/null &
    dog=$!
    wait "$1"
    rc=$?
    kill "$dog" 2> /dev/null
    wait "$dog" 2> /dev/null
    say "$2: exited $rc"
}

# Listen on 127.0.0.1:5000 for one client, which sends lo-$1, into
# /tmp/lo.$1. The client tries again while the listener starts.
serve() {
    say "serve $1: listen"
    nc -l -p 5000 -s 127.0.0.1 > /tmp/lo.$1 &
    listener=$!
    tries=0
    while :; do
        tries=$((tries + 1))
        say "serve $1: client try $tries"
        (echo lo-$1 | nc -w 2 127.0.0.1 5000) &
        reap $! "serve $1 client" 5
        [ $rc -ne 0 ] || break
        [ $tries -lt 10 ] || break
        sleep 1
    done
    reap $listener "serve $1 listener" 5
    say "serve $1: got '$(cat /tmp/lo.$1)'"
}

# Stopped with kill while it waits in accept, as Ctrl-C would stop it.
listen_killed() {
    say "$1: nc -l -p 5000 -s 127.0.0.1"
    nc -l -p 5000 -s 127.0.0.1 > /dev/null &
    killed=$!
    sleep 2
    if kill -0 $killed 2> /dev/null; then
        say "$1: listening after 2 s"
    else
        say "$1: gone after 2 s"
    fi
    kill $killed
    say "$1: kill sent, status $?"
    reap $killed "$1" 5
}

listen_killed ticket
serve 1
serve 2
listen_killed killed
serve 3
echo "loopback-$(cat /tmp/lo.1)$(cat /tmp/lo.2)$(cat /tmp/lo.3)"
