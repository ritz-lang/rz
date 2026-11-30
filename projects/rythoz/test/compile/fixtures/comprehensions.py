squares = [n * n for n in range(10) if n % 2]
pairs = {k: v for k, v in items}
cells = {c for row in grid for c in row if c}
def lazy(data, limit):
    return sum(x for x in data if x < limit)
