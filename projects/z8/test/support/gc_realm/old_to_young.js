// Old objects, made before a collection promotes them, written with young
// values afterwards: only the write barrier keeps those values alive
// through a minor collection.
var holder = { list: [], byName: {}, last: null };
var proto = { tag: "old" };
var counter = 0;
function bump() {
    counter = counter + 1;
    return counter;
}
for (var i = 0; i < 40; i++) {
    holder.list.push({ n: i });
    holder.byName["k" + i] = [i, "v" + i];
    holder.last = { n: i * 2 };
    proto.tag = "tag" + i;
    bump();
}
var child = Object.create(proto);
var sum = 0;
for (var j = 0; j < holder.list.length; j++) {
    sum = sum + holder.list[j].n + holder.byName["k" + j][0];
}
console.log(sum, holder.last.n, child.tag, holder.byName.k39[1], counter);
