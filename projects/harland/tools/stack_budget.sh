#!/bin/bash
# stack_budget.sh LOG PERCENT: fail a boot whose syscall stack peak is over
# PERCENT (1-100) of the stack, or whose serial log has no peak at all.
#
# init's exit reports how deep any kernel stack went over the boot
# (`[exit] syscall stack peak N of M bytes`, kernel/src/syscall/runtime/
# process.ritz); the last such line is the boot that ran last. A budget
# under the stack's size fails a syscall path that grew deeper while it
# still fits, before a deeper one runs off the stack into kernel memory.
#
# Prints the peak and its share; exits 0 within the budget, 1 over it or
# with no peak line, 2 on a bad PERCENT.
log="$1"
percent="$2"
if ! [[ "$percent" =~ ^[0-9]+$ ]] || [ "$percent" -lt 1 ] || [ "$percent" -gt 100 ]; then
    echo "usage: stack_budget.sh LOG PERCENT (1-100)" >&2
    exit 2
fi
line=""
[ -f "$log" ] && line="$(tr -d '\r' < "$log" | grep -aoE 'syscall stack peak [0-9]+ of [0-9]+ bytes' | tail -1)"
if [ -z "$line" ]; then
    echo "FAIL: no syscall stack peak on the serial log (init's exit prints it)"
    exit 1
fi
read -r used size <<< "$(sed -E 's/syscall stack peak ([0-9]+) of ([0-9]+) bytes/\1 \2/' <<< "$line")"
share=$((used * 100 / size))
if [ $((used * 100)) -gt $((size * percent)) ]; then
    echo "FAIL: $line is over ${percent}% of the stack (${share}%)"
    exit 1
fi
echo "$line (${share}%, budget ${percent}%)"
exit 0
