@trace
@cache(size=2)
def greet(who, greeting="hello", *rest, loud=False, **extra):
    return greeting
def plain(a, b, /, c):
    return a
class Point(Base, metaclass=Meta):
    origin = 0
    def norm(self):
        return self.x * self.x
square = lambda v, k=2: v ** k
