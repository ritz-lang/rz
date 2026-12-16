var p = document.querySelector('p.note');
console.log(p.parentNode === document.body);
p.parentNode.removeChild(p);
console.log(document.querySelector('.note'));
