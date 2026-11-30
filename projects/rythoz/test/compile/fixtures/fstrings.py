name = "world"
count = 3
plain = f"hello"
greeting = f"hello {name}"
padded = f"{count:04d}"
shown = f"{name!r} and {count!s}"
nested = f"{count:>{count}}"
mixed = "prefix " f"{name}" f" suffix"


def bracket(word):
    def show():
        return f"[{word}]"
    return show
