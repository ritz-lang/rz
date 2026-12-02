"""A method called on an indexed `Vec<E>` element, E a user enum.

    v[0].size()        # v: Vec<Shape> or @Vec<Shape>
    ips[i].equals(@x)  # ips: @Vec<IpAddr>

ritz0 compiles these; ritz1 refused them with "Cannot call method 'size' on
unknown type".  It reads `v[i]` as `*(v.data + i)` and named the element's
type for a struct only, so an enum element left the receiver nameless.  The
same call on a `Vec<String>` element always worked.

Each row's exit code is what the method returned, so a receiver at the wrong
address shows.
"""

import pytest

import test_table_rows as table_rows
from test_table_rows import ALL, Row, Run

pytestmark = pytest.mark.integration

SHAPE = """\
import ritzlib.gvec { Vec, vec_new }

enum Shape
    Dot
    Line(i64)

impl Shape
    fn size(self: @Shape) -> i64
        match *self
            Dot => 0
            Line(n) => n

fn shapes() -> Vec<Shape>
    var v: Vec<Shape> = vec_new<Shape>()
    v.push(Shape.Dot)
    v.push(Shape.Line(4))
    v
"""

IPS = """\
import ritzlib.gvec { Vec, vec_new }
import ritzlib.net_addr { IpAddr, Ipv4Addr }

fn v4(last: u8) -> IpAddr
    IpAddr.V4(Ipv4Addr.from_octets([10, 0, 0, last]))

fn position(ips: @Vec<IpAddr>, x: IpAddr) -> i64
    for i in 0..ips.len
        if ips[i].equals(@x)
            return i
    -1
"""

# name -> (program, expected exit status)
PROGRAMS = {
    "local": (SHAPE + """
pub fn main() -> i32
    var v: Vec<Shape> = shapes()
    (v[1].size() * 10 + v[0].size()) as i32
""", 40),
    "ref_param": (SHAPE + """
fn second(v: @Vec<Shape>) -> i64
    v[1].size()

pub fn main() -> i32
    var v: Vec<Shape> = shapes()
    second(@v) as i32
""", 4),
    "ipaddr_ref_param": (IPS + """
pub fn main() -> i32
    var ips: Vec<IpAddr> = vec_new<IpAddr>()
    ips.push(v4(1))
    ips.push(v4(2))
    ips.push(v4(3))
    position(@ips, v4(3)) as i32
""", 2),
}

ROWS = [Row(f"vec_enum_elem_method[{name}]", ALL, Run(src, want))
        for name, (src, want) in sorted(PROGRAMS.items())]


@pytest.mark.parametrize("compiler,chunk", table_rows.chunks(ROWS),
                         ids=[f"{c}-{i}" for c, i in table_rows.chunks(ROWS)])
def test_every_row(ritz1_bin, tmp_path, compiler, chunk):
    table_rows.assert_ritzlib_rows(compiler, table_rows.chunk(ROWS, compiler, chunk), ritz1_bin, tmp_path)
