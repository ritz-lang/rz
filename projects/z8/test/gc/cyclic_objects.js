// GC stress: reference cycles that become unreachable together.
(function () {
    let survivors = 0;
    for (let i = 0; i < 300; i++) {
        const a = { name: "a" + i };
        const b = { name: "b" + i, peer: a };
        a.peer = b;
        a.self = a;
        if (i % 100 === 0) survivors += a.peer.peer.self === a ? 1 : 0;
    }
    const ring = [];
    for (let i = 0; i < 4; i++) ring.push({ id: i });
    for (let i = 0; i < 4; i++) ring[i].next = ring[(i + 1) % 4];
    let walk = ring[0];
    for (let i = 0; i < 10; i++) walk = walk.next;
    console.log(survivors, walk.id);
})();
