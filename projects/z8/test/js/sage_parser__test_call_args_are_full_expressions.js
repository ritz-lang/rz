// sage: projects/sage/test/test_parser.ritz::test_call_args_are_full_expressions
function f(a, b, c) { return [a, b, c]; }
function g(x) { return x * 2; }
let x = 2;
let i = 0;
console.log(f(6 * 7, g(x), function (a) { return a; })[i + 1]);
