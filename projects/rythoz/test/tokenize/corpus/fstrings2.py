d = {"k": 1}
items = ["a", "b"]
a = f"{d["k"]}"
b = f"{'nested'}"
c = f"{items[0]!r:>{len(items)}}"
e = f"""{ f"{a}" }"""
