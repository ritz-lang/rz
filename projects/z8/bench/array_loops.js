// Array loops: fill, sum and rewrite a dense array of numbers.
var n = 10000;
var a = [];
for (var i = 0; i < n; i++) {
    a.push(i);
}
var total = 0;
for (var round = 0; round < 20; round++) {
    for (var k = 0; k < n; k++) {
        a[k] = a[k] + round;
        total = total + a[k];
    }
}
console.log(total);
