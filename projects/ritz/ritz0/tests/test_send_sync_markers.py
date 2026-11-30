#!/usr/bin/env python3
"""`Send` and `Sync` are opt-in marker traits (AGAST #5280).

A bound is the thread boundary: `fn transfer<T: Send>(x: T)` may move `x`
across a thread, so every argument needs `impl Send`.  A scalar has it
already; every other type must say so itself, because Ritz has no `unsafe`
for the compiler to verify an inferred claim against.  `Rc<T>` and `Weak<T>`
deliberately do not opt in, so a program cannot move one to another thread.

Each refusing row runs on ritz0, ritz1 and ritz1_selfhosted and all three
must report the same `line:col: message`.  The type argument is written out
(`transfer<Rc<i64>>`) because ritz1 does not infer `T` from a generic
struct argument; the bound is what this file is about.
"""

import pytest

from test_ref_into_value import COMPILERS, _assert_refused, _run

pytestmark = pytest.mark.integration

MOVE = """\
import ritzlib.rc

fn transfer<T: Send>(x: T) -> T
    x

pub fn main() -> i32
    match rc_new<i64>(7)
        Ok(r) => transfer<{ty}>(r).strong_count() as i32
        Err(_) => 1
"""

SHARE = """\
import ritzlib.rc

fn share<T: Sync>(x: T) -> T
    x

pub fn main() -> i32
    match rc_new<i64>(7)
        Ok(r) => share<{ty}>(r).strong_count() as i32
        Err(_) => 1
"""

UNMARKED = """\
struct Job
    n: i64

fn transfer<T: Send>(x: T) -> T
    x

pub fn main() -> i32
    let j = Job { n: 7 }
    transfer<{ty}>(j).n as i32
"""


def _refuses(template, ty, name, trait):
    marked = template.replace("{ty}", "^" + ty)
    return marked, f"`{ty}` doesn't implement `{trait}`, which `T` of `{name}` requires"


@pytest.mark.parametrize("compiler", COMPILERS)
@pytest.mark.parametrize("ty", ["Rc<i64>", "Weak<i64>"])
def test_moving_rc_or_weak_across_a_boundary_is_refused(tmp_path, compiler, ty):
    marked, message = _refuses(MOVE, ty, "transfer", "Send")
    _assert_refused(compiler, tmp_path, f"move_{ty}", marked, message)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_sharing_rc_across_a_boundary_is_refused(tmp_path, compiler):
    marked, message = _refuses(SHARE, "Rc<i64>", "share", "Sync")
    _assert_refused(compiler, tmp_path, "share_rc", marked, message)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_type_is_not_send_until_it_opts_in(tmp_path, compiler):
    marked, message = _refuses(UNMARKED, "Job", "transfer", "Send")
    _assert_refused(compiler, tmp_path, "unmarked", marked, message)


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_scalar_crosses_a_boundary_without_an_impl(tmp_path, compiler):
    src = """\
fn transfer<T: Send>(x: T) -> T
    x

fn share<T: Sync>(x: T) -> T
    x

pub fn main() -> i32
    transfer<i64>(7) as i32
"""
    assert _run(compiler, tmp_path, "scalar", src) == 7


@pytest.mark.parametrize("compiler", COMPILERS)
def test_a_marker_impl_admits_a_user_type(tmp_path, compiler):
    src = """\
struct Job
    n: i64

impl Send for Job

fn transfer<T: Send>(x: T) -> T
    x

pub fn main() -> i32
    let j = Job { n: 7 }
    transfer<Job>(j).n as i32
"""
    assert _run(compiler, tmp_path, "optin_job", src) == 7


@pytest.mark.parametrize("compiler", COMPILERS)
def test_send_is_separate_from_sync(tmp_path, compiler):
    src = """\
struct Job
    n: i64

impl Sync for Job

fn transfer<T: Send>(x: T) -> T
    x

pub fn main() -> i32
    let j = Job { n: 7 }
    transfer<{ty}>(j).n as i32
"""
    marked, message = _refuses(src, "Job", "transfer", "Send")
    # The same program opts Job into Sync but not Send.
    _assert_refused(compiler, tmp_path, "sync_only", marked, message)
