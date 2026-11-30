class Base:
    pass
class Point(Base):
    kind = 1
    def __init__(self, x, y):
        self.x = x
        self.y = y
    def move(self, dx):
        return super().move(dx)
    class Inner:
        pass
def scoped(x):
    class Inner:
        x = 1
        def method(self):
            return x
    return Inner
