# Comprehensions: list, set, dict and a generator expression, with a filter
# and a nested loop; each has its own scope.
squares = [x * x for x in range(6) if x % 2 == 0]
pairs = [(a, b) for a in range(3) for b in range(a)]
print(squares, pairs)
print(sorted({c for c in "mississippi"}))
print({k: len(k) for k in ["a", "bb", "ccc"]})
print(sum(n for n in range(101)))
