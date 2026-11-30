@dec
@dec.attr(1)
def f(a, b: int = 1, /, c=2, *args: str, d, e=3, **kw) -> None:
    "doc"
    return
def g():
    return a, b
def h(*, a):
    yield
    yield from x
    x = yield 1
async def i():
    await j
    nonlocal_ = 1
def k():
    def m():
        nonlocal n
    return m
