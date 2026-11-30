total = 0
total += 1
first = second = total
x, (y, z) = pair
values = [1, 2.5, "text", None, True, -3, +4, ~5]
grid[1][2] = values[1:2:3]
merged = {"k": 1, **base}
call(1, *values, key=2, **merged)
del merged["k"], values
def update(box, key):
    box.count += 1
    box[key] -= 2
    box.items[key] *= 3
    if (n := len(box)) > 1:
        return n
