a = [x for x in y]
b = {x for x in y if x if not z}
c = {k: v for k, v in d.items()}
d = (x for x in y)
e = [x for y in z for x in y]
async def f():
    return [x async for x in y]
