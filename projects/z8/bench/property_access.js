// Property access: monomorphic loads and stores on same-shaped objects,
// plus a method call per iteration.
function Point(x, y) {
    this.x = x;
    this.y = y;
}
Point.prototype.norm1 = function () {
    return this.x + this.y;
};
var points = [];
for (var i = 0; i < 100; i++) {
    points.push(new Point(i, i * 2));
}
var sum = 0;
for (var round = 0; round < 1000; round++) {
    for (var j = 0; j < points.length; j++) {
        var p = points[j];
        p.x = p.x + 1;
        sum = sum + p.norm1();
    }
}
console.log(sum);
