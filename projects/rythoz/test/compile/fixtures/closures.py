counter = 0
def outer(start):
    total = start
    def bump(step):
        nonlocal total
        total += step
        return total
    def peek():
        return total + counter
    return bump
def tick():
    global counter
    counter = counter + 1
class Holder:
    def make(self, seed):
        def inner():
            return seed
        return inner
