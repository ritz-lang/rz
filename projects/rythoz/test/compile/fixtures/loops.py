def scan(items):
    for item in items:
        if item:
            break
        continue
    else:
        item = None
    while item:
        item = item.next
    return item
def unwind(path, items):
    with open(path) as handle:
        for item in items:
            try:
                if item:
                    return handle
                continue
            finally:
                handle.flush()
    return None
