// sage: projects/sage/test/test_parser.ritz::test_for_in_loop
let obj = { k: 1 };
let out = '';
for (let k in obj) out += k;
console.log(out)
