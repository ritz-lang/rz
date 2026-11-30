// sage: projects/sage/test/test_lexer.ritz::test_every_keyword
var a = 1;
let b = 2;
const c = 3;
function f(n) {
  if (n) {
    return 'yes';
  } else {
    return 'no';
  }
}
let i = 0;
while (i < 3) {
  i++;
  if (i === 2) {
    continue;
  }
}
let j = 0;
do {
  j++;
} while (j < 1);
let s = 0;
for (let k = 0; k < 3; k++) {
  s += k;
}
let keys = [];
for (let x of [1, 2]) {
  keys.push(x);
}
for (let key in { q: 1 }) {
  keys.push(key);
}
let loop = 0;
while (true) {
  loop++;
  break;
}
let sw = 0;
switch (1) {
  case 1:
    sw = 1;
    break;
  default:
    sw = 0;
}
function C() {
  this.v = 4;
}
let inst = new C();
let d = { p: 1 };
delete d.p;
class Base {
  constructor() {
    this.x = 1;
  }
  m() {
    return 'base';
  }
  static st() {
    return 'static';
  }
  get g() {
    return this._g;
  }
  set g(v) {
    this._g = v;
  }
}
class Sub extends Base {
  constructor() {
    super();
  }
  m() {
    return 'sub';
  }
}
let sub = new Sub();
sub.g = 9;
function* gen() {
  yield 1;
}
async function af() {
  return await 5;
}
let caught = '';
try {
  throw 't';
} catch (e) {
  caught = e;
} finally {
  caught += 'f';
}
debugger;
let withv = 0;
with ({ wv: 5 }) {
  withv = wv;
}
let reserved = '';
try {
  eval('var import = 1');
} catch (e) {
  reserved = e.name;
}
try {
  eval('var export = 1');
} catch (e) {
  reserved += ' ' + e.name;
}
console.log(a, b, c, f(1), f(0), i, j, s, keys.join(','), loop, sw,
            inst.v, typeof inst, inst instanceof C, 'p' in d, d.p,
            Base.st(), sub.m(), sub.g, gen().next().value, caught,
            withv, reserved);
