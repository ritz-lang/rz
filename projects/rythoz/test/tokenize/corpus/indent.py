def f(a, b):
    if a:
        return b
    elif b:
        for i in range(3):
            while i < 2:
                i += 1
    else:
        pass
    return 0


class C:
    x = 1

    def m(self):
        return self.x
