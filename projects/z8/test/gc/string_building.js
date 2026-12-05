// GC stress: strings concatenated, sliced and joined, the pieces discarded.
(function () {
    let s = "";
    for (let i = 0; i < 300; i++) {
        s += String.fromCharCode(97 + (i % 26));
        if (s.length > 40) s = s.slice(20);
    }
    const parts = [];
    for (let i = 0; i < 100; i++) parts.push("p" + i);
    const joined = parts.join("-");
    const words = joined.split("-").filter(w => w.length === 3);
    console.log(s.length, s, words.length, joined.slice(0, 11));
})();
