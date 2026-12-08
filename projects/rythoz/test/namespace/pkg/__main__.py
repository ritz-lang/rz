suffix = "/test/namespace/pkg/__main__.py"
print(__name__, __package__, __file__[-len(suffix):] == suffix)
