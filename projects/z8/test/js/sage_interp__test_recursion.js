// sage: projects/sage/test/test_interp.ritz::test_recursion
function fib(n) { if (n < 2) return n; return fib(n - 1) + fib(n - 2); }
console.log(fib(15))
