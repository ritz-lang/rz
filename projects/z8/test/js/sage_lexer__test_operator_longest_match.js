// sage: projects/sage/test/test_lexer.ritz::test_operator_longest_match
let a = 16;
a >>>= 2;
let b = 8;
b >>= 1;
let c = { d: { e: 7 } };
console.log(a, b, c?.d?.e, ...[1, 2, 3]);
