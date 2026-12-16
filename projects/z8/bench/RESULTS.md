# z8 ZM4 benchmark results

The fixed set of docs/DESIGN.md §10 (ZM4): recursion, property access, array
loops, string building and a JSON round-trip, one file each in this
directory, run by `bench/run.sh` against the pinned Node (`node.lock`,
v22.11.0). Every z8 output is checked against Node's before a time counts.

Recorded on an Intel Xeon 6975P-C (48 threads, shared with other work),
release z8 built with ritz0, best CPU time (user + system) of 5 runs.

## Factor over Node

At these sizes Node finishes each script in its own start-up time (10 to 20
ms at the 10 ms resolution of CPU time), so the factor is a floor: z8's
slowdown per unit of work is larger by an amount these sizes cannot show.
Open decision 13's bar (a factor per benchmark, for example 5x) is not met
by any of the five; the interpreter's dispatch loop, frame allocation per
call and copying string concatenation dominate what remains.

## The ZM4 first cards against the base build

`bench/run.sh --runs 5 --baseline <base z8>`, with the base the release z8
of the commit before them, run alternately in the same session. GC is the
default, `GcMode.Generational`; the base never collected at all outside
`--gc-stress`.

| benchmark | z8 CPU ms | node CPU ms | factor | z8 peak RSS KB | z8 heap | baseline CPU ms | speed-up |
|---|---:|---:|---:|---:|---|---:|---:|
| array_loops | 1300 | 20 | 65.0x | 5820 | minor=0 major=12 allocated=527 live=527 live_bytes=114712 peak_bytes=114712 | 3119 | 2.40x |
| json_round_trip | 229 | 20 | 11.4x | 22652 | minor=5 major=0 allocated=44619 live=18559 live_bytes=4186550 peak_bytes=5565803 | 240 | 1.05x |
| property_access | 900 | 10 | 90.0x | 7368 | minor=0 major=18 allocated=637 live=637 live_bytes=160492 peak_bytes=160492 | 2020 | 2.24x |
| recursion | 820 | 10 | 82.0x | 8900 | minor=0 major=29 allocated=525 live=525 live_bytes=115149 peak_bytes=115149 | 1140 | 1.39x |
| string_building | 2090 | 20 | 104.5x | 14268 | minor=47 major=1 allocated=20729 live=824 live_bytes=1956840 peak_bytes=4972265 | 2100 | 1.00x |

What moved the time: interning each constant property name once per
function rather than at every access (the base converted the name to UTF-16
and looked it up again each time), inline caches on named loads and stores,
global variable loads and stores (the global object is a fast object whose
shape chain was walked for every access), the call-site callee cache, and a
collection check that costs two reads when nothing was allocated. The JSON
and string benchmarks are bound by the JSON codec and string concatenation,
which these cards do not touch.

## Generational against mark-sweep only

`bench/run.sh --runs 5 --engine-option --gc-mark-sweep`: the same build,
major collections only.

| benchmark | z8 CPU ms | node CPU ms | factor | z8 peak RSS KB | z8 heap |
|---|---:|---:|---:|---:|---|
| array_loops | 1280 | 10 | 128.0x | 5864 | minor=0 major=12 allocated=527 live=527 live_bytes=114712 peak_bytes=114712 |
| json_round_trip | 220 | 20 | 11.0x | 38052 | minor=0 major=0 allocated=44619 live=44619 live_bytes=11082815 peak_bytes=11082815 |
| property_access | 890 | 20 | 44.5x | 7404 | minor=0 major=18 allocated=637 live=637 live_bytes=160492 peak_bytes=160492 |
| recursion | 770 | 10 | 77.0x | 8944 | minor=0 major=29 allocated=525 live=525 live_bytes=115149 peak_bytes=115149 |
| string_building | 2040 | 10 | 204.0x | 161696 | minor=0 major=1 allocated=20729 live=4512 live_bytes=68624638 peak_bytes=131635941 |

Time is the same within this host's noise: the live heaps here are small,
so a full collection is as cheap as a minor one. Memory is not: on
`string_building` the nursery keeps the peak at 4.9 MB of heap (14 MB
RSS) where whole-heap collection on doubling lets 131 MB accumulate (162 MB
RSS), and `json_round_trip` peaks at 5.6 MB against 11 MB. The scope
records every call makes are reclaimed only by a major collection, which is
why `recursion` and the loops run majors and no minors.
