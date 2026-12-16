// Mostly garbage: one object in a thousand is kept, the rest die young.
var keep = [];
for (var i = 0; i < 30000; i++) {
    var o = { n: i };
    if (i % 1000 === 0) keep.push(o);
}
console.log(keep.length);
