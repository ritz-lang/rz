; ModuleID = 'hexfloat'
target triple = "x86_64-unknown-linux-gnu"

; A hexadecimal floating-point literal is a double bit pattern, at whichever
; type it is written (LLVM's rule; clang lowers 1.0f to
; `float 0x3FF0000000000000`). ritz0 emits ritz's f32 literals this way, and
; the truncation path is the one a ritz `f32 = 1.0` store takes.
;
; The status names which literals read correctly: 127 the float 1.0, 254 the
; double 0.5, their sum's low byte 125 both. 0 is neither.
define i32 @main() alignstack(16) "no-builtins" {
entry:
  %.p = getelementptr [12 x i8], ptr @.str.0, i64 0, i64 0
  %.q = ptrtoint ptr %.p to i64
  %.r = call i64 @rt_write(i64 %.q, i64 11)
  %.f = bitcast float 0x3FF0000000000000 to i32
  %.a = lshr i32 %.f, 23
  %.d = bitcast double 0x3FE0000000000000 to i64
  %.t = lshr i64 %.d, 52
  %.c = trunc i64 %.t to i32
  %.b = and i32 %.c, 255
  %.s = add i32 %.a, %.b
  %.w = and i32 %.s, 255
  ret i32 %.w
}

@.str.0 = private constant [12 x i8] c"hexfloat ok\00"
declare i64 @rt_write(...) "no-builtins"
