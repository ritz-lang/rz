low = 0 <= value < 10
pick = left and middle or right
def check(a, b, c):
    if a < b <= c != a:
        return a and b
    while not a:
        a = b if c else a
    return a is not None
