match = 1
case = 2
type = 3
_ = 4
lazy = 5

match x:
    case [a, b]:
        pass
    case {"k": v}:
        pass
    case _:
        pass

type Alias = int
