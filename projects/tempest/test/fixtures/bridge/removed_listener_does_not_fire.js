function f() {
  console.log('f');
} var b = document.getElementById('go');
b.addEventListener('click', f);
b.removeEventListener('click', f);
b.dispatchEvent(new Event('click'));
console.log('done');
