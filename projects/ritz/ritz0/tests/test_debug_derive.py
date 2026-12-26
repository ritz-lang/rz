#!/usr/bin/env python3
"""`{x:?}` derives Debug from a type's shape (LANGUAGE_SPEC §2.6).

A type with no `impl Debug` prints as the source would build it: a struct
with its fields, an enum as its variant and payload, `Option` and `Result`
likewise, a `Vec`, a span and an array as `[a, b]`, a tuple as `(a, b)`. An
impl anywhere inside wins over the derive, and a type with no form is refused
by name, with the path from the printed type to it.

test_display_dispatch.py has the scalars, the one-level struct and the impl on
the printed type itself. The rows here run on all three compilers, each a
program whose printed lines are pinned. SCALAR rows import nothing; LIBRARY
rows need ritzlib, so they are gathered into few programs (each is a package
build).
"""

import re
import subprocess
from pathlib import Path

import pytest

from test_display_dispatch import DEBUG_TRAIT, SHAPE, _compile_only, _run
from test_format_into import _build
from test_ref_into_value import COMPILERS

pytestmark = [pytest.mark.integration]


# name -> (declarations, main's body, the lines it prints)
SCALAR = {
    "unit_enum": ("""\
enum Mode
    Off
    One
    All

struct Deck
    mode: Mode
    next: Mode
""", """\
    let m: Mode = Mode.One
    let d: Deck = Deck { mode: Mode.All, next: Mode.Off }
    print("{m:?}\\n{d:?}\\n")
""", ["One", "Deck { mode: All, next: Off }"]),

    "payload_enum": ("""\
struct Point
    x: i32
    y: i32

enum Msg
    Quit
    Seek(i64)
    Pair(u8, bool)
    At(Point)
    Band
        band: i16
        db: i64
""", """\
    let ms: [5]Msg = [Msg.Quit, Msg.Seek(-4), Msg.Pair(200, true),
        Msg.At(Point { x: 1, y: -2 }), Msg.Band { band: -3, db: 6 }]
    for i in 0..5
        let m: Msg = ms[i]
        print("{m:?}\\n")
""", ["Quit", "Seek(-4)", "Pair(200, true)", "At(Point { x: 1, y: -2 })",
      "Band { band: -3, db: 6 }"]),

    # A repr enum's value from outside may name no variant.
    "repr_enum": ("""\
enum Code: u16
    Fine = 200
    Gone = 410

struct Reply
    code: Code

enum Low: i8
    Under = -5
    Over = 5
""", """\
    let r: Reply = Reply { code: Code.Gone }
    let u: Low = Low.Under
    var raw: u16 = 404
    let odd: Code = *(@raw as *Code)
    print("{r:?} {u:?} {odd:?}\\n")
""", ["Reply { code: Gone } Under Code(404)"]),

    "array": ("""\
enum Bit
    Lo
    Hi

struct Board
    cells: [3]Bit
    grid: [2][2]u8

""", """\
    var b: Board = Board {}
    b.cells = [Bit.Hi, Bit.Lo, Bit.Hi]
    for i in 0..4
        b.grid[i / 2][i % 2] = (252 + i) as u8
    let row: [2]i32 = [-1, 7]
    print("{b:?}\\n{row:?}\\n")
""", ["Board { cells: [Hi, Lo, Hi], grid: [[252, 253], [254, 255]] }", "[-1, 7]"]),

    "reference": ("""\
enum Mode
    Off
    On(i64)

struct Held
    mode: Mode

struct Lends
    held: @Held

fn show(h: @Held, m: @&Mode)
    print("{h:?} {m:?} {h.mode:?}\\n")
""", """\
    let h: Held = Held { mode: Mode.On(3) }
    var m: Mode = Mode.Off
    show(@h, @&m)
    let l: Lends = Lends { held: @h }
    print("{l:?}\\n")
""", ["Held { mode: On(3) } Off On(3)", "Lends { held: Held { mode: On(3) } }"]),

    "tuple": ("""\
enum Mode
    Off
    On

struct Row
    pair: (i64, Mode)
    one: (u8,)
""", """\
    let r: Row = Row { pair: (4, Mode.On), one: (9,) }
    print("{r:?}\\n")
""", ["Row { pair: (4, On), one: (9,) }"]),

    "generic": ("""\
enum Slot<T>
    Vacant
    Full(T)

struct Cell<T>
    slot: Slot<T>
    spare: T

struct Pair
    a: Cell<i32>
    b: Cell<bool>
""", """\
    let p: Pair = Pair {
        a: Cell<i32> { slot: Full(5), spare: -1 },
        b: Cell<bool> { slot: Vacant, spare: true },
    }
    print("{p:?}\\n")
""", ["Pair { a: Cell<i32> { slot: Full(5), spare: -1 }, "
      "b: Cell<bool> { slot: Vacant, spare: true } }"]),

    # Every way a program names a value.
    "expression": ("""\
enum Mode
    Off
    On(i64)

struct Deck
    mode: Mode
    past: [2]Mode
    pair: (bool, u8)

impl Deck
    fn show(self: @Deck)
        print("{self:?}\\n{self.mode:?} {self.past:?} {self.past[1]:?} {self.pair:?}\\n")

    fn now(self: @Deck) -> Mode
        self.mode

enum Slot
    Vacant
    Holds(Deck)

fn make(n: i64) -> Mode
    Mode.On(n)

fn lent(a: @[2]Mode, d: *Deck)
    print("{a:?} {*d:?} {d.mode:?}\\n")

fn unpack(s: @Slot)
    match s
        Holds(d) => print("{d:?}\\n{d.mode:?}\\n")
        Vacant => print("{s:?}\\n")

const START: Mode = Mode.Off
var g_deck: Deck
""", """\
    var d: Deck = Deck { mode: make(1), past: [Mode.Off, make(2)], pair: (true, 7) }
    d.show()
    lent(@d.past, @d)
    let held: Slot = Slot.Holds(d)
    let vacant: Slot = Slot.Vacant
    unpack(@held)
    unpack(@vacant)
    g_deck = d
    let grid: [2][2]i16 = [ [1, 2], [3, -4]]
    let pair: (Mode, i64) = (make(3), 4)
    print("{make(5):?} {d.now():?} {START:?} {g_deck.mode:?} {pair:?} {pair.0:?}\\n")
    print("{grid:?} {grid[1]:?} {grid[1][1]:?} {if d.pair.0 then make(6) else START:?}\\n")
""", ["Deck { mode: On(1), past: [Off, On(2)], pair: (true, 7) }",
      "On(1) [Off, On(2)] On(2) (true, 7)",
      "[Off, On(2)] Deck { mode: On(1), past: [Off, On(2)], pair: (true, 7) } On(1)",
      "Deck { mode: On(1), past: [Off, On(2)], pair: (true, 7) }", "On(1)",
      "Vacant",
      "On(5) On(1) Off On(1) (On(3), 4) On(3)",
      "[[1, 2], [3, -4]] [3, -4] -4 On(6)"]),

    # The impl inside a derived struct, enum and array wins, and the Writer it
    # takes is there whichever variant ran first.
    "impl_inside": (DEBUG_TRAIT + """\
struct Secret
    key: i64

impl Debug for Secret
    fn show_debug(self: @Secret, w: @&Writer) -> i64
        raw_write(w, "<secret>")

enum Login
    Out
    With(Secret)
    Many([2]Secret)

struct Session
    first: Login
    next: Login
    last: Login
""", """\
    let s: Session = Session {
        first: Login.Out,
        next: Login.With(Secret { key: 1 }),
        last: Login.Many([Secret { key: 2 }, Secret { key: 3 }]),
    }
    print("{s:?}\\n")
""", ["Session { first: Out, next: With(<secret>), last: Many([<secret>, <secret>]) }"]),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_shape_derives_debug(tmp_path, compiler):
    printed = {}
    for shape, (decls, body, _) in SCALAR.items():
        program = f"{SHAPE}{decls}\npub fn main() -> i32\n{body}    0\n"
        out, err = _run(compiler, tmp_path, f"derive_{shape}", program)
        printed[shape] = (out.decode().splitlines(), err)
    assert printed == {shape: (lines, b"") for shape, (_, _, lines) in SCALAR.items()}


LIBRARY = {
    "containers": ("""\
import ritzlib.fmt
import ritzlib.gvec
import ritzlib.option
import ritzlib.result
import ritzlib.span
import ritzlib.string

enum Mode
    Off
    Named(String)

struct Track
    path: String
    gain: f64

struct Player
    tracks: Vec<Track>
    order: Vec<i64>
    current: Option<i64>
    mode: Mode
    nested: Vec<Option<Mode>>

fn show(p: @Player, seen: Option<Result<u8, Mode>>)
    print("{p:?}\\n{p.tracks:?}\\n{p.current:?}\\n{seen:?}\\n")

fn find(ok: bool) -> Result<(), Mode>
    if ok then Ok(()) else Err(Mode.Off)

pub fn main() -> i32
    var p: Player = Player {
        tracks: vec_new<Track>(), order: vec_new<i64>(), current: None,
        mode: Mode.Named(string_from("a\\"b")), nested: vec_new<Option<Mode>>(),
    }
    show(@p, None)
    p.tracks.push(Track { path: string_from("x.wav"), gain: 0.5 })
    p.tracks.push(Track { path: string_from("y"), gain: -2.0 })
    p.order.push(1)
    p.order.push(0)
    p.current = Some(1)
    p.nested.push(None)
    p.nested.push(Some(Mode.Named(string_from("n"))))
    show(@p, Some(Err(Mode.Off)))
    let words: [2]StrView = ["hi", "ho"]
    let run: Span<StrView> = @words
    let bytes: Vec<u8> = vec_new<u8>()
    print("{run:?} {bytes:?} {find(true):?} {find(false):?} {p.order[0]:?}\\n")
    var out: String = string_new()
    var w: Writer = string_writer(@&out)
    match write(@&w, "{p.nested:?}")
        Ok(_) => pass
        Err(_) => return 1
    print("{out.as_view()}\\n")
    0
""", [
        'Player { tracks: [], order: [], current: None, mode: Named("a\\"b"), nested: [] }',
        "[]",
        "None",
        "None",
        'Player { tracks: [Track { path: "x.wav", gain: 0.5 }, Track { path: "y", gain: -2 }], '
        'order: [1, 0], current: Some(1), mode: Named("a\\"b"), nested: [None, Some(Named("n"))] }',
        '[Track { path: "x.wav", gain: 0.5 }, Track { path: "y", gain: -2 }]',
        "Some(1)",
        "Some(Err(Off))",
        '["hi", "ho"] [] Ok(()) Err(Off) 1',
        '[None, Some(Named("n"))]',
    ]),

    # An element reached by value and through a reference, with its own impls
    # and without.
    "elements": ("""\
import ritzlib.fmt
import ritzlib.gvec
import ritzlib.option

enum Mode
    Off
    On

impl Display for Mode
    fn show(self: @Mode, w: @&Writer) -> Result<i64, FmtError>
        fmt_show_strview("shown", w)

impl Debug for Mode
    fn show_debug(self: @Mode, w: @&Writer) -> Result<i64, FmtError>
        fmt_show_strview("debug", w)

enum Tone
    Hiss
    Hz(f64)

fn lent(modes: @Vec<Mode>, seen: @Vec<Option<Mode>>, tones: [Tone], rows: @Vec<Vec<i64>>)
    print("{modes[0]} {modes[0]:?} {seen[0]:?} {tones[1]:?} {rows[0]:?}\\n")
    print("{*modes:?} {seen:?} {tones:?} {*rows:?}\\n")
    for tone in tones
        print("{tone:?}\\n")

pub fn main() -> i32
    var modes: Vec<Mode> = vec_new<Mode>()
    modes.push(Mode.On)
    var seen: Vec<Option<Mode>> = vec_new<Option<Mode>>()
    seen.push(Some(Mode.On))
    var row: Vec<i64> = vec_new<i64>()
    row.push(4)
    var rows: Vec<Vec<i64>> = vec_new<Vec<i64>>()
    rows.push(row)
    lent(@modes, @seen, [Tone.Hiss, Tone.Hz(1.5)], @rows)
    print("{modes[0]} {modes[0]:?} {seen[0]:?} {rows[0]:?} {modes.len() > 0:?}\\n")
    0
""", ["shown debug Some(debug) Hz(1.5) [4]",
      "[debug] [Some(debug)] [Hiss, Hz(1.5)] [[4]]", "Hiss", "Hz(1.5)",
      "shown debug Some(debug) [4] true"]),

    # A type that contains itself has no derived form, but its own impl may
    # print the Vec of it; a generic type's impl prints each instance.
    "impls": ("""\
import ritzlib.fmt
import ritzlib.gvec
import ritzlib.option

struct Dir
    id: i64
    kids: Vec<Dir>

impl Debug for Dir
    fn show_debug(self: @Dir, w: @&Writer) -> Result<i64, FmtError>
        let start: i64 = w.len()
        match write(w, "{self.id}{self.kids:?}")
            Ok(_) => Ok(w.len() - start)
            Err(e) => Err(FmtError.Io(e))

struct Tagged<T>
    value: T

impl<T> Debug for Tagged<T>
    fn show_debug(self: @Tagged<T>, w: @&Writer) -> Result<i64, FmtError>
        fmt_show_strview("tagged", w)

struct Top
    root: Dir
    tag: Option<Tagged<i32>>

pub fn main() -> i32
    var root: Dir = Dir { id: 1, kids: vec_new<Dir>() }
    root.kids.push(Dir { id: 2, kids: vec_new<Dir>() })
    root.kids.push(Dir { id: 3, kids: vec_new<Dir>() })
    let top: Top = Top { root: root, tag: Some(Tagged<i32> { value: 4 }) }
    print("{top:?}\\n")
    0
""", ["Top { root: 1[2[], 3[]], tag: Some(tagged) }"]),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_ritzlib_shape_derives_debug(tmp_path, compiler):
    printed = {}
    for shape, (program, _) in LIBRARY.items():
        proc, exe = _build(compiler, tmp_path, f"derive_{shape}", program)
        assert proc.returncode == 0 and exe.exists(), (
            f"{shape} failed to build:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
        run = subprocess.run([str(exe)], capture_output=True, timeout=60, check=False)
        printed[shape] = (run.returncode, run.stdout.decode().splitlines(), run.stderr)
    assert printed == {shape: (0, lines, b"") for shape, (_, lines) in LIBRARY.items()}


# name -> (declarations, a parameter `x`'s type, the refusal)
REFUSED = {
    "field": ("""\
enum Port
    Closed
    Open(*i32)

struct Device
    port: Port

struct App
    title: i64
    device: Device
""", "@App",
              "type `*i32` doesn't implement Debug, needed for `App.device.port.Open.0`; "
              "add `impl Debug for Port`"),
    "element": ("""\
struct Tap
    call: fn(i32) -> i32

struct App
    taps: [2]Tap
""", "@App",
                "type `fn(i32) -> i32` doesn't implement Debug, needed for `App.taps[].call`; "
                "add `impl Debug for Tap`"),
    "text": ("""\
struct App
    title: StrView
""", "@App",
             "type `StrView` doesn't implement Debug, needed for `App.title`; "
             "add `impl Debug for StrView`"),
    # A String declared as a struct would derive as a record.
    "owned_text": ("""\
struct String
    len: i64

struct App
    title: String
""", "@App",
                   "type `String` doesn't implement Debug, needed for `App.title`; "
                   "add `impl Debug for String`"),
    "itself": ("""\
struct Node
    next: @Node

struct List
    head: Node
""", "@List",
               "type `Node` contains itself, so Debug can't be derived for `List.head.next`; "
               "add `impl Debug for Node`"),
}


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_type_with_no_form_is_refused_by_its_path(tmp_path, compiler):
    sep = "" if compiler == "ritz0" else "error: "
    for why, (decls, ty, message) in REFUSED.items():
        program = f"{SHAPE}{decls}\nfn show(x: {ty})\n    print(\"{{x:?}}\\n\")\n\n" \
                  "pub fn main() -> i32\n    0\n"
        comp = _compile_only(compiler, tmp_path, f"refused_{why}", program)
        text = comp.stdout + comp.stderr
        assert comp.returncode != 0, f"derived Debug for {why}"
        line = program[:program.index('    print("{x:?}')].count("\n") + 1
        assert re.search(rf"main\.ritz:{line}:\d+: {sep}{re.escape(message)}", text), (
            f"{why}: {text}")
        assert "Traceback" not in text and "cannot emit" not in text, f"{why}: {text}"


def test_a_type_never_printed_costs_nothing(tmp_path):
    """The derive is lowered where a print asks for it, nowhere else."""
    decls = "enum Mode\n    Zanzibar\n    Quagmire(i64)\n\nstruct Deck\n    wombat: Mode\n\n"
    main = "pub fn main() -> i32\n    let d: Deck = Deck {{ wombat: Mode.Quagmire(1) }}\n    {use}\n    0\n"

    def data(compiler: str, name: str, use: str) -> str:
        comp = _compile_only(compiler, tmp_path, name, SHAPE + decls + main.format(use=use))
        assert comp.returncode == 0, comp.stdout + comp.stderr
        ll = Path(tmp_path / f"{name}_{compiler}" / "main.ll").read_text()
        return "\n".join(ln for ln in ll.splitlines() if "constant [" in ln)

    for compiler in COMPILERS:
        printed = data(compiler, "printed", 'print("{d:?}\\n")')
        silent = data(compiler, "silent", 'print("hi\\n")')
        for text in ("Zanzibar", "Quagmire", "wombat"):
            assert text in printed, f"{compiler}: {printed}"
            assert text not in silent, f"{compiler}: {silent}"
