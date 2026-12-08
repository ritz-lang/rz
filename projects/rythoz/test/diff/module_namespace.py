"""A program's module starts with the names CPython's module object gives it."""
print(__name__)
print(__doc__)
print(__package__, __spec__)
suffix = "/test/diff/module_namespace.py"
print(__file__[:1], __file__[-len(suffix):] == suffix)
print(__builtins__, type(__builtins__).__name__)
print(__builtins__.len("abc"), __builtins__.len is len)
if __name__ == "__main__":
    print("run as a program")
