if (n := 10) > 5:
    print(n)

def f(a: int, *args, b: str = "x", **kw) -> list[int]:
    return [a]

@decorator
@property
def g():
    ...

x = ...
y = a[1:2, ::-1]
z = a if b else c
