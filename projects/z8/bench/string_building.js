// String building: concatenation, number-to-string and a join.
var parts = [];
var s = "";
for (var i = 0; i < 20000; i++) {
    s = s + "x";
    if (i % 100 === 0) {
        parts.push("item" + i);
    }
}
console.log(s.length, parts.join(",").length);
