# A closure keeps its captured cell.
def adder(n):
    def add(x):
        return x + n
    return add

print(adder(5)(37))
