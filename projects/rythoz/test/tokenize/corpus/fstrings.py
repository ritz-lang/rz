name = "world"
width = 10
a = f"hello {name}"
b = f"{name!r:>10}"
c = f"{name=}"
d = f"{{literal}}"
e = f"{ 1 + 2 }"
f = f"{name:{width}}"
g = f"{f'{name}'}"
h = f"""multi
{name}"""
i = f"{name:>{width}.{2}f}"
j = rf"raw {name}\n"
