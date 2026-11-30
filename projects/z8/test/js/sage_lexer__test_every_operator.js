// sage: projects/sage/test/test_lexer.ritz::test_every_operator
let a = 1, b = 2;
console.log(1 + 2, 5 - 3, 2 * 3, 8 / 2, 7 % 3, 2 ** 3);
console.log(1 == '1', 1 === 1, !true, 1 != 2, 1 !== '1');
console.log(1 < 2, 2 <= 2, 3 > 2, 3 >= 3);
console.log(1 && 2, 0 || 3, null ?? 4);
console.log(5 & 3, 5 | 3, 5 ^ 3, ~5, 1 << 3, 8 >> 2, -1 >>> 28);
let c = 4;
c += 1;
c -= 1;
c *= 2;
c /= 2;
c %= 3;
c = 6;
c &= 3;
c |= 8;
c ^= 1;
c <<= 1;
c >>= 1;
c >>>= 1;
c **= 2;
let d = 1;
d &&= 5;
let e = 0;
e ||= 6;
let g = null;
g ??= 7;
let h = 1;
h++;
++h;
h--;
--h;
let arr = [1, 2, 3];
let obj = { k: 1 };
arr[0];
obj.k;
let cond = true ? 1 : 2;
function fn() {
  return 8;
}
let arrow = (v) => v;
let rest = [4, 5];
console.log(c, d, e, g, h, arr[0], obj.k, cond, fn(), arrow(9),
            ...rest, ({ x: 1 }).x, a, b);
