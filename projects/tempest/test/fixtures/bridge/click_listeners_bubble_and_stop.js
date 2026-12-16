var b = document.getElementById('go');
b.addEventListener('click', function (e) {
  console.log('button', e.type, e.target === b, this === b);
});
document.body.addEventListener('click', function (e) {
  console.log('body', e.currentTarget === document.body);
  e.stopPropagation();
});
document.addEventListener('click', function () {
  console.log('never');
});
b.click();
