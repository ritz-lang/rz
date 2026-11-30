values = [i * 2 for i in range(4) if i]
mapping = {k: k * k for k in range(3)}
unique = {v for v in values}
pairs = [(a, b) for a in values for b in values]
generator = (n + 1 for n in values)
def scaled(factor):
    squares = [factor * n for n in values]
    nested = [[x + factor for x in row] for row in squares]
    return [factor + n for n in nested]
def walrus():
    squares = [w := q for q in range(3)]
    return squares
