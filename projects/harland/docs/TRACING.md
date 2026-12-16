# Tracing

Two host-tested records of what the machine just did, beside the `/sys`
counters in [`SYS.md`](SYS.md). The counters stay totals. These are the
events.

The ring, the allow-or-deny decision, the attach text and the pcap bytes
live in `trace_abi/` and `pcap/`. The kernel, `strace` and netd call those
units. dash does not: it reads one number per process.

## Syscall trace

One ring per process-table slot (`trace_abi.book`, `TRACE_SLOTS` 128,
`TRACE_CAP` 16 events). A dispatch that returns is one event, in call
order: the native syscall number and the value returned to the caller
(a negative value is the failure). The kernel records it from the syscall
path (`kernel/src/trace/log.ritz`) for the process that made the call.

A full ring does not overwrite. The new event is dropped, `dropped`
increases by one, and every event already stored stays whole. A read
reports that count and then clears it, so the loss is visible once. The
per-process total still counts the dropped call.

Reading the events takes the trace capability (`CAP_TYPE_TRACE` with
`CAP_RIGHT_READ`, `TraceRead` 0xB12). The holder may attach to any live
pid, including one it did not spawn. Without the capability the read
fails, writes no event, and leaves the ring as it was. The capability is
not ambient.

`/bin/strace -p PID` prints that pid's events and nothing else's, one line
per event, then a loss line when the read reported drops:

```text
<pid> <nr> <result>
<pid> lost <dropped>
```

`strace_report` is the function that text comes from. The lines are the
syscall's number and its result, in the order the ring stored them.

`/sys/proc/<pid>/syscalls` is the total, not the ring. It counts every
recorded dispatch, including ones the ring dropped. Reading it is the
same `/sys` read as the other per-process files. The forwarding counters
(`/sys/cpu/<n>/forwards`, `/sys/proc/<pid>/forwards`,
`/sys/syscall/<nr>/count`, `/sys/syscall/<nr>/forwarded`) are unchanged.

## Dash syscalls column

dash draws one more column, `SYSCALLS`, after `NET` and before `COMMAND`.
The cell is that process's `/sys/proc/<pid>/syscalls` figure from the
snapshot it already takes: the decimal total, or `-` when the file is
missing or not a number. It is not a rate, and dash does not read the
ring or hold the trace capability.

`PID`, `USER`, `STATE`, `CPU`, `MEM`, `I/O`, `NET` and `COMMAND` stay, in
that order. A narrow table drops `SYSCALLS` first.

## Packet capture

netd copies a frame into a bounded channel at intake, then delivers the
same bytes on the existing path (`rx_frame` and the RX burst). The copy
does not change the frame the stack parses. The channel holds
`CAPTURE_SLOTS` (8) frames of at most `CAPTURE_SNAPLEN` (256) bytes. A
longer frame keeps its first 256 bytes; `orig_len` stays the full length.
A full channel drops the new copy, counts it, and delivery still runs.

`pcap-write` and the capture tool write a classic libpcap savefile, not
pcapng:

| Offset | Width | Value |
|--------|-------|-------|
| 0 | u32 | magic `0xa1b2c3d4` (microseconds; the file is little-endian) |
| 4 | u16 | version major 2 |
| 6 | u16 | version minor 4 |
| 8 | i32 | thiszone 0 |
| 12 | u32 | sigfigs 0 |
| 16 | u32 | snaplen |
| 20 | u32 | network 1 (`LINKTYPE_ETHERNET`) |

Then one 16-byte record per packet: `ts_sec`, `ts_usec`, `incl_len`,
`orig_len`, then `incl_len` bytes. `incl_len` is the copied prefix:
`incl_len` ≤ `orig_len` and `incl_len` ≤ snaplen. `orig_len` is the full
frame. Timestamps come from the caller, so the same frames and timestamps
write the same bytes. A libpcap reader on the host opens the file.
