# ritz-task-7570 handoff (delete this directory and test_shoot7570.ritz before REAP)

State at 2026-12-31 22:55Z, from the 20:46Z run (`t2.log.txt`): test_greeter 38 passed, 1 failed:
`test_greeter_explains_the_phrase_above_the_field_at_every_size`,
test_greeter.ritz:741 "all of them above the field".

Next:
1. The field prompt "choose your personal phrase" (27) exceeds `FIELD_COLS` (24) and is
   clipped: make it "your personal phrase", test first.
2. Fix the explanation panel at the small sizes (the failing test), then look at the shots.
3. `./rz test prism`, /ritz-review, remove the scaffolding, squash, gates, REAP.

Shots: test_shoot7570.ritz writes `s<W>x<H>.rgba`; `png.py` turns them into PNG. `keep.ritz` is
a saved copy of a greeter test file from 19:56Z.
Read ONE small shot per turn, scaled down: reading several PNGs at once overflowed the 1 MiB
message buffer and appears to be what killed the turns at 20:46Z, 21:16Z and 21:32Z.

The shot test hard-codes `/home/aaron/.cache/adele-tmp/ritz-task-7570/` and reads `indium.xrgb` there.
Regenerate it on a new box (checked byte-identical):
`python3 projects/indium/tools/prism_art.py xrgb projects/indium/assets/indium.png $TMPDIR/indium.xrgb`
