// sage: projects/sage/test/test_interp.ritz::test_object_assign_is_freeze
{ let o = {a: 1, b: 'x'};
  let t = {};
  console.log(Object.assign(t, o, {c: 3}), t); }
{ console.log(Object.is(NaN, NaN), Object.is(0, -0), Object.is(1, 1),
              Object.is('a', 'a')); }
{ let fr = {x: 1};
  console.log(Object.freeze(fr) === fr, fr.x, Object.isFrozen(fr)); }
