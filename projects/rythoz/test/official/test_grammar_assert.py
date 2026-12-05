# CPython 3.15.2 Lib/test/test_grammar.py, GrammarTests.test_assert.
# The assert statements are copied unchanged from that method.
assert 1
assert 1, 1
assert lambda x:x
assert 1, lambda x:x+1
assert True
assert True, 'this should always pass'
print("grammar-assert-ok")
