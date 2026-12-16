var b = document.getElementById('go');
b.setAttribute('data-n', 3);
console.log(b.getAttribute('data-n'), b.getAttribute('nope'), b.id, b === document.querySelector('button'), document.body.childNodes.length, document.documentElement.tagName);
