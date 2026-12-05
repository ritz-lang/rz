# CPython 3.15.2 Lib/test/test_sys_settrace.py,
# TraceTests.test_break_through_finally. The function body is copied
# unchanged from that method.
def func():
    a, c, d, i = 1, 1, 1, 99
    try:
        for i in range(3):
            try:
                a = 5
                if i > 0:
                    break                   # line 7
                a = 8
            finally:
                c = 10
    except:
        d = 12                              # line 12
    assert a == 5 and c == 10 and d == 1    # line 13

func()
print("settrace-finally-ok")
