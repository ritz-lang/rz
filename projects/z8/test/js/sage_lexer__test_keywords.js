// sage: projects/sage/test/test_lexer.ritz::test_keywords
function f(n) {
  if (n) {
    return 'yes';
  } else {
    return 'no';
  }
}
let i = 0;
while (i < 2) {
  i++;
}
for (let j = 0; j < 1; j++) {
}
console.log(f(1), i, f(0));
