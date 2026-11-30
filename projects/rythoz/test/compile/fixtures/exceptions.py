def guarded(path):
    with open(path) as handle, lock:
        data = handle.read()
    try:
        value = parse(data)
    except (ValueError, TypeError) as err:
        value = err
    except Exception:
        raise
    else:
        value = value + 1
    finally:
        close()
    try:
        risky()
    finally:
        cleanup()
    raise RuntimeError("bad") from None
