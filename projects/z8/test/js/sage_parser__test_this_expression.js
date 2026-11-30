// sage: projects/sage/test/test_parser.ritz::test_this_expression
let o = { v: 5, m() { return this.v; } };
console.log(o.m())
