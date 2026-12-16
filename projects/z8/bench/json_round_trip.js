// JSON round-trip: build a nested object graph, stringify and parse it back.
function make(i) {
    return { id: i, name: "node" + i, tags: ["a", "b", "c"], nested: { depth: i % 7, ok: i % 2 === 0 } };
}
var total = 0;
for (var round = 0; round < 20; round++) {
    var list = [];
    for (var i = 0; i < 200; i++) {
        list.push(make(i));
    }
    var text = JSON.stringify(list);
    var back = JSON.parse(text);
    total = total + text.length + back.length;
}
console.log(total);
