def decorate(name, value):
    def label():
        return f"{name}={value!r}"
    return label


def pad(width):
    def field(value):
        return f"{value:>{width}}"
    return field
