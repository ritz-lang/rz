#!/bin/sh
# A steven that closes its output and is still exiting when that end is
# read: the report must wait for it to be collected, not stop it unheard.
exec >&-
echo "steven: cannot read the account file" >&2
sleep 0.3
exit 3
