counter = 0
def outer(a, b=1, *rest, key, flag=True, **options):
    total = a + b
    def inner():
        nonlocal total
        total += 1
        return total + a
    handler = lambda value: value + total
    def bump():
        global counter
        counter = counter + 1
        return counter
    return inner
