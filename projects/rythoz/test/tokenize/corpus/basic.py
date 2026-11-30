import os, sys
from collections import OrderedDict

x = 1 + 2 * 3 // 4 % 5 ** 2 - 6 / 7
y = 0x_FF + 0b1010_1010 + 0o777 + 1_000 + 1.5e-3 + 2j
s = "double" + 'single'
flag = x != y and x <= y or not lock
a = b = c = None
del a; pass
d = {'k': [1, 2], (3,): {4}}
e = x @ y
