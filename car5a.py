def edit(p,rs):
    s=open(p).read()
    for a,b in rs:
        assert s.count(a)==1,(p,s.count(a),a)
        s=s.replace(a,b)
    open(p,'w').write(s)
S='src/'
edit('tests/test_leaf.py',[
("""# `@stop` stores 16 bytes to a 16-aligned slot with a trapping `movaps`, as
# printf may: a caller that left %rsp eight off would fault.
""","""# `@stop` prints how far %rsp is from the 16-byte alignment every callee may
# rely on.
"""),
("""  %room = alloca [2 x i64], align 16
  call void asm sideeffect "movaps %xmm0, ($0)", "r,~{memory}"(ptr %room)
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %code)
""","""  %sp = call i64 asm sideeffect "movq %rsp, $0", "=r"()
  %off = and i64 %sp, 15
  %t = add i64 %code, %off
  %p = call i32 (ptr, ...) @printf(ptr @fmt, i64 %t)
"""),
("    before, _, after = at.partition(\"ret\")\n",""),
("""    "inline asm that pushes": ""","""    "inline asm": """),
("""  %r = call i64 asm "pushq $1\\\\0Apopq $0", "=r,r"(i64 %b)
""","""  %r = call i64 asm "movq $1, $0", "=r,r"(i64 %b)
"""),
])
edit(S+'cli.ritz',[
("            O1 | O2 | O3 | Os | Oz => true\n","""            O1 | O2 | O3 | Os | Oz => true

    # True when a function that needs no frame gets none. The kernel is built
    # at -O1, and its backtraces walk the saved %rbp of every function.
    pub fn drops_frames(self: OptLevel) -> bool
        match self
            O0 | O1 => false
            O2 | O3 | Os | Oz => true
"""),
])
edit(S+'main.ritz',[("compile_module(@m, profile, o.output.as_view())","compile_module(@m, profile, o.level, o.output.as_view())")])
edit(S+'spill.ritz',[
("    temps: BitSet     # callee-saved registers the prologue saves for scratch\n","    temps: BitSet     # callee-saved registers the prologue saves for scratch\n    frameless: bool   # nothing but a trap block's call uses the stack\n"),
("RegStay { barred: BitSet.new(), temps: BitSet.new() }","RegStay { barred: BitSet.new(), temps: BitSet.new(), frameless: false }"),
])
edit(S+'compile.ritz',[
("""        if trial.evicted.is_empty() and trial.claimed.is_empty()
            return Ok(stay)
""","""        if trial.evicted.is_empty() and trial.claimed.is_empty()
            stay.frameless = level.drops_frames() and not trial.uses_stack
            return Ok(stay)
"""),
("fn registers_that_stay(g: @Gen, m: @Module, f: Function)","fn registers_that_stay(g: @Gen, m: @Module, f: Function, level: OptLevel)"),
("registers_that_stay(g, m, f)?","registers_that_stay(g, m, f, level)?"),
("fn emit_function(g: @&Gen, m: @Module, f: Function)","fn emit_function(g: @&Gen, m: @Module, f: Function, level: OptLevel)"),
("emit_function(@&g, m, f)?","emit_function(@&g, m, f, level)?"),
("""# else ELF.
pub fn compile_module(m: @Module, profile: Profile, out: StrView)""","""# else ELF. `level` decides which functions get a frame.
pub fn compile_module(m: @Module, profile: Profile, level: OptLevel, out: StrView)"""),
("lowering is the run that evicts nothing and claims nothing new.\n","lowering is the run that evicts nothing and claims nothing new, so what it\n# used of the stack is what the emitted one will.\n"),
])
edit(S+'gen.ritz',[
("    line: i64               # the IR line being lowered, for errors\n","    line: i64               # the IR line being lowered, for errors\n    stack_uses: i64         # instructions so far that name %rsp or %rbp\n    calls: i64              # calls and inline asm blocks so far\n"),
("        line: 0,\n        locals:","        line: 0,\n        stack_uses: 0,\n        calls: 0,\n        locals:"),
("""        self.emit_encoded(@enc, got)?
        # Each instruction's""","""        self.emit_encoded(@enc, got)?
        if insn.name.eq("call")
            self.calls += 1
        for i in 0..insn.n_ops
            if names_stack(@insn.ops[i])
                self.stack_uses += 1
                break
        # Each instruction's"""),
("# Label `n`'s name.","""# Does `op` read or write %rsp or %rbp, or memory addressed by one?
fn names_stack(op: @Operand) -> bool
    match *op
        Operand.Register(r) => is_stack_reg(r)
        Operand.Memory(m) =>
            match m.base
                Some(r) => is_stack_reg(r)
                None => false
        _ => false

fn is_stack_reg(r: Reg) -> bool
    let num: i64 = r.num as i64
    r.class != RegClass.Xmm and (num == RSP or num == RBP)

# Label `n`'s name."""),
])
edit(S+'lower.ritz',[
("    discover: bool      # dry run:","    uses_stack: bool    # lower: something outside the trap blocks' calls did\n    discover: bool      # dry run:"),
("        discover: false,","        uses_stack: false,\n        discover: false,"),
# prologue / epilogue
("""        g.op1("push", OpSize.Quad, r64(RBP))?
        g.op2("mov", OpSize.Quad, r64(RSP), r64(RBP))?
        if self.frame > 0
            let n: Operand = g.imm(self.frame)
            g.op2("sub", OpSize.Quad, n, r64(RSP))?
        for i in 0..self.saved.len
            g.store(""","""        for i in 0..self.saved.len
            g.store("""),
("    fn prologue(self: @&FnLower, g: @&Gen) -> Result<(), Fail>\n","""    # `push %rbp`, `mov %rsp, %rbp`: %rsp is 16-aligned after it.
    fn link_frame(self: @FnLower, g: @&Gen) -> Result<(), Fail>
        g.op1("push", OpSize.Quad, r64(RBP))?
        g.op2("mov", OpSize.Quad, r64(RSP), r64(RBP))

    fn open_frame(self: @FnLower, g: @&Gen) -> Result<(), Fail>
        if self.stay.frameless
            return Ok(())
        self.link_frame(g)?
        if self.frame > 0
            let n: Operand = g.imm(self.frame)
            g.op2("sub", OpSize.Quad, n, r64(RSP))?
        Ok(())

    fn close_frame(self: @FnLower, g: @&Gen) -> Result<(), Fail>
        if self.stay.frameless
            return Ok(())
        let body: i64 = g.stack_uses
        g.op2("mov", OpSize.Quad, r64(RBP), r64(RSP))?
        g.op1("pop", OpSize.Quad, r64(RBP))?
        # What the frame costs is no use of it.
        g.stack_uses = body
        Ok(())

    fn prologue(self: @&FnLower, g: @&Gen) -> Result<(), Fail>
"""),
("""        g.op2("mov", OpSize.Quad, r64(RBP), r64(RSP))?
        g.op1("pop", OpSize.Quad, r64(RBP))?
        g.op0("ret", OpSize.Unsized)
""","""        self.close_frame(g)?
        g.op0("ret", OpSize.Unsized)
"""),
("        self.prologue(g)?\n        self.pos = 0\n","        self.open_frame(g)?\n        let opened: i64 = g.stack_uses\n        self.prologue(g)?\n        self.pos = 0\n"),
("""            if trap
                self.enter_trap()
            for k in 0..blk.count
""","""            let calls: i64 = g.calls
            if trap
                self.enter_trap()
                if self.stay.frameless and self.calls_in(@blk)
                    self.link_frame(g)?
            for k in 0..blk.count
"""),
("""            if trap
                self.leave_trap()
        if self.guard""","""            if trap
                self.leave_trap()
            else if g.calls != calls
                self.uses_stack = true
        if g.stack_uses != opened
            self.uses_stack = true
        if self.guard"""),
("    # A naked body is inline asm","""    fn calls_in(self: @FnLower, blk: @Block) -> bool
        for k in 0..blk.count
            if self.m.insts.get(blk.first + k).op == Opcode.Call
                return true
        false

    # A naked body is inline asm"""),
# al
("        let variadic: bool = if win64 then self.call_type_is_variadic(inst) else self.is_variadic_callee(inst, callee)\n","        let variadic: bool = self.call_type_is_variadic(inst)\n"),
("""        # Win64 lowers a call as variadic only when its own type says so, as
        # LLVM does: ritz1's `declare T @f(...)` called as `call T @f(args)`
        # is an ordinary call.
""","""        # The call's own type says whether it is variadic, not the callee's
        # declaration: ritz1's `declare T @f(...)` called as
        # `call T @f(args)` is an ordinary call.
"""),
("""    fn is_variadic_callee(self: @FnLower, inst: @Inst, callee: IrValue) -> bool
        let t: Type = self.m.types.get(inst.ty)
        if t.kind == TypeKind.Func and t.packed
            return true
        if callee.kind == ValueKind.Global
            for i in 0..self.m.funcs.len
                let f: Function = self.m.funcs.get(i)
                if f.name.eq(callee.text)
                    return f.variadic
        false

""",""),
# null
("""            return Some(int_value(v.text))
        if v.kind != ValueKind.Local
            return None
        match self.index.get(sigil_name(v.text))
            Some(i) => if self.is_konst(i)""","""            return Some(int_value(v.text))
        if v.kind == ValueKind.Null
            return Some(0)
        if v.kind != ValueKind.Local
            return None
        match self.index.get(sigil_name(v.text))
            Some(i) => if self.is_konst(i)"""),
("    # The constant a source operand stands for: a literal, or a named value\n","    # The constant a source operand stands for: a literal, null, or a named value\n"),
# i1 result
("""                match held
                    Some(r) =>
                        g.move_zext(pt.num, r, pt.size)?
                        continue
""","""                match held
                    Some(r) =>
                        # An i1 is whole after the `and`.
                        let from: i64 = if self.is_i1(pt.ty) then 8 else pt.size
                        g.move_zext(pt.num, r, from)?
                        continue
"""),
])
s=open(S+'lower.ritz').read()
a="g.op2(\"cmp\", OpSize.Quad, g.imm(k), r64(ra))?"
assert s.count(a)==2; s=s.replace(a,"g.compare_imm(ra, k)?")
open(S+'lower.ritz','w').write(s)
edit(S+'gen.ritz',[("    # $n into `r`, zero-extended from `bits`.\n","""    # The flags of `r` against $k. `test` sets the ones `cmp $0` does.
    pub fn compare_imm(self: @&Gen, r: i64, k: i64) -> Result<(), Fail>
        if k == 0
            return self.op2("test", OpSize.Quad, r64(r), r64(r))
        self.op2("cmp", OpSize.Quad, self.imm(k), r64(r))

    # $n into `r`, zero-extended from `bits`.
""")])