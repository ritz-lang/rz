def capture(xs):
    return [(lambda: x) for x in xs]
