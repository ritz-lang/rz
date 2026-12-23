def edit(p,rs):
    s=open(p).read()
    for a,b in rs:
        assert s.count(a)==1,(p,s.count(a),a)
        s=s.replace(a,b)
    open(p,'w').write(s)
S='src/'
edit(S+'gen.ritz',[
("    calls: i64              # calls and inline asm blocks so far\n","    calls: i64              # calls and inline asm blocks so far\n    flags: Option<Flags>    # what the last instruction left in the flags\n"),
("        calls: 0,\n","        calls: 0,\n        flags: None,\n"),
("pub struct Gen\n","""# The flags `test %reg, %reg` would set at `size`, as a logical operation
# left them. They hold at offset `at`, until more code or a label.
struct Flags
    reg: i64
    size: OpSize
    at: i64

pub struct Gen
"""),
("        self.define(name.as_view(), self.sec, at)\n\n    # jmp / jcc","        # Another path may arrive here with other flags.\n        self.flags = None\n        self.define(name.as_view(), self.sec, at)\n\n    # jmp / jcc"),
("""    # The flags of `r` against $k. `test` sets the ones `cmp $0` does.
    pub fn compare_imm(self: @&Gen, r: i64, k: i64, size: OpSize) -> Result<(), Fail>
        if k == 0
            return""","""    # `name $k, %r`, for and, or and xor.
    pub fn logic_imm(self: @&Gen, name: StrView, size: OpSize, k: i64, r: i64) -> Result<(), Fail>
        self.op2(name, size, self.imm(k), reg_op(r, size))?
        self.flags = Some(Flags { reg: r, size: size, at: self.here() })
        Ok(())

    # Do the flags say what `test %r, %r` would at `size`?
    fn is_tested(self: @Gen, r: i64, size: OpSize) -> bool
        match self.flags
            Some(f) => f.reg == r and f.size == size and f.at == self.here()
            None => false

    # The flags of `r` against $k. `test` sets the ones `cmp $0` does.
    pub fn compare_imm(self: @&Gen, r: i64, k: i64, size: OpSize) -> Result<(), Fail>
        if k == 0 and self.is_tested(r, size)
            return Ok(())
        if k == 0
            return"""),
])
edit(S+'lower.ritz',[
# flags
("""            return g.op2("and", OpSize.Long, g.imm(1), r32(r))
""","""            return g.logic_imm("and", OpSize.Long, 1, r)
"""),
("""            None =>
                g.copy_reg(ra, rr)?
                g.op2(name, osz, g.imm(k), reg_op(rr, osz))?
""","""            None =>
                g.copy_reg(ra, rr)?
                if inst.op == Opcode.Add or inst.op == Opcode.Sub
                    g.op2(name, osz, g.imm(k), reg_op(rr, osz))?
                else
                    g.logic_imm(name, osz, k, rr)?
"""),
("""                if self.is_i1(pt.ty)
                    let one: Operand = g.imm(1)
                    g.op2("and", OpSize.Long, one, r32(pt.num))?
                match held""","""                if self.is_i1(pt.ty)
                    g.logic_imm("and", OpSize.Long, 1, pt.num)?
                match held"""),
("""        let c: i64 = self.get_reg(g, cvid)?
        g.op2("test", OpSize.Long, r32(c), r32(c))?
        # As""","""        let c: i64 = self.get_reg(g, cvid)?
        g.compare_imm(c, 0, OpSize.Long)?
        # As"""),
("""    # The flags of icmp `ci`, whose operands are `bits` wide. An i32 compares
    # at its own width. A narrower one compares at 64 bits, where a signed
    # predicate sign-extends copies, never a whole-range register that a
    # later use still reads zero-extended.
""","""    # The flags of icmp `ci`, whose operands are `bits` wide. An i32 or a
    # narrower one compares at 32 bits. For a signed predicate a narrower one
    # sign-extends copies, never a whole-range register that a later use
    # still reads zero-extended.
"""),
("        let size: OpSize = if bits == 32 then OpSize.Long else OpSize.Quad\n        let extends","        let size: OpSize = if bits > 32 then OpSize.Quad else OpSize.Long\n        let extends"),
# back edge
("""    fn branch_to(self: @&FnLower, g: @&Gen, target: i64) -> Result<(), Fail>
        self.phi_copies(g, target)?
        g.jump("jmp", self.first_label + target)
""","""    fn branch_to(self: @&FnLower, g: @&Gen, target: i64) -> Result<(), Fail>
        self.phi_copies(g, target)?
        match self.loop_test(target)
            Some(ci) => self.branch_back(g, @ci, target)
            None => g.jump("jmp", self.first_label + target)

    # The compare a loop's header `target` consists of, when this block jumps
    # back to it: after phis that live in registers, an icmp of registers
    # that only the header's branch reads, into a body laid out next.
    fn loop_test(self: @FnLower, target: i64) -> Option<Inst>
        let blk: Block = self.m.blocks.get(self.f.first_block + target)
        if target > self.block or blk.count < 2
            return None
        let term: Inst = self.m.insts.get(blk.first + blk.count - 1)
        let ci: Inst = self.m.insts.get(blk.first + blk.count - 2)
        if term.op != Opcode.Br or term.count != 3 or not self.tests_registers(@ci)
            return None
        let cond: StrView = sigil_name(self.value(self.operand(@term, 0)).text)
        if not cond.eq(sigil_name(ci.name)) or self.konst_of(cond).is_some()
            return None
        for k in 0..(blk.count - 2)
            let phi: Inst = self.m.insts.get(blk.first + k)
            if phi.op != Opcode.Phi or self.result_assign(@phi).is_none()
                return None
        Some(ci)

    # Can icmp `ci` be made again from the registers its operands live in,
    # with no scratch register?
    fn tests_registers(self: @FnLower, ci: @Inst) -> bool
        if ci.op != Opcode.ICmp or self.branch_cond.get(sigil_name(ci.name)).is_none()
            return false
        let bits: i64 = int_width(self.m, self.value(self.operand(ci, 0)).ty)
        if bits < 32 and ci.pred.starts_with("s")
            return false
        let b: i64 = self.operand(ci, 1)
        self.vid_assigned(self.operand(ci, 0)) and (self.vid_assigned(b) or self.cmp_immediate(b, bits, ci.pred).is_some())

    # From the end of a loop's body, its header's test: back into the body,
    # or out by the header's other edge.
    fn branch_back(self: @&FnLower, g: @&Gen, ci: @Inst, head: i64) -> Result<(), Fail>
        let blk: Block = self.m.blocks.get(self.f.first_block + head)
        let term: Inst = self.m.insts.get(blk.first + blk.count - 1)
        let t: i64 = self.block_index(self.value(self.operand(@term, 1)).text, term.line)?
        let f: i64 = self.block_index(self.value(self.operand(@term, 2)).text, term.line)?
        let body: i64 = head + 1
        if (t != body and f != body) or t == f or self.has_phis(body)
            return g.jump("jmp", self.first_label + head)
        self.set_flags(g, ci, int_width(self.m, self.value(self.operand(ci, 0)).ty))?
        let again: String = jump_cc(ci.pred, t != body)
        g.jump(again.as_view(), self.first_label + body)?
        let out: i64 = if t == body then f else t
        let here: i64 = self.block
        self.block = head
        self.phi_copies(g, out)?
        self.block = here
        if out == here + 1
            return Ok(())
        g.jump("jmp", self.first_label + out)
"""),
# rotate
("        self.fold_aggregate_loads()\n        self.fold_address_geps()\n","        self.fold_aggregate_loads()\n        self.fold_address_geps()\n        self.fold_rotates()\n"),
("    # A pointer operand that fold_address_geps turned into a sum","""    # Fold `shl %x, n` and `lshr %x, width - n` into the `or` that is the one
    # reader of both: a rotate of %x (rotate_part).
    fn fold_rotates(self: @&FnLower)
        var reads: HashMap<StrView, i64> = hashmap_new<StrView, i64>()
        var parts: HashMap<StrView, Fold> = hashmap_new<StrView, Fold>()
        for b in 0..self.f.nblocks
            let blk: Block = self.m.blocks.get(self.f.first_block + b)
            for k in 0..blk.count
                let inst: Inst = self.m.insts.get(blk.first + k)
                for j in 0..inst.count
                    let name: StrView = local_bare(self.m, self.operand(@inst, j))
                    reads.insert(name, reads.get(name).unwrap_or(0) + 1)
                match self.rotate_part(@inst)
                    Some(part) => parts.insert(sigil_name(inst.name), part)
                    None => pass
        for b in 0..self.f.nblocks
            let blk: Block = self.m.blocks.get(self.f.first_block + b)
            for k in 0..blk.count
                let inst: Inst = self.m.insts.get(blk.first + k)
                if inst.op == Opcode.Or
                    self.fold_rotate(@inst, @reads, @parts)

    # A shift by a constant as its part of a rotate: the value it shifts and
    # how far left, which for a right shift is below zero.
    fn rotate_part(self: @FnLower, inst: @Inst) -> Option<Fold>
        if inst.op != Opcode.Shl and inst.op != Opcode.LShr
            return None
        let x: i64 = self.operand(inst, 0)
        let bits: i64 = int_width(self.m, self.value(x).ty)
        let by: IrValue = self.value(self.operand(inst, 1))
        if (bits != 32 and bits != 64) or by.kind != ValueKind.Int
            return None
        let n: i64 = int_value(by.text)
        if not (0 < n < bits)
            return None
        Some(Fold { ptr: x, offset: if inst.op == Opcode.Shl then n else 0 - n, index: None })

    fn fold_rotate(self: @&FnLower, inst: @Inst, reads: @HashMap<StrView, i64>, parts: @HashMap<StrView, Fold>)
        let l: StrView = local_bare(self.m, self.operand(inst, 0))
        let r: StrView = local_bare(self.m, self.operand(inst, 1))
        let one: Fold = match parts.get(l)
            Some(p) => p
            None => return
        let two: Fold = match parts.get(r)
            Some(p) => p
            None => return
        if reads.get(l).unwrap_or(0) != 1 or reads.get(r).unwrap_or(0) != 1
            return
        let bits: i64 = int_width(self.m, self.value(one.ptr).ty)
        let apart: i64 = one.offset - two.offset
        if (apart == bits or apart == 0 - bits) and self.same_value(one.ptr, two.ptr)
            self.folded.insert(l, one)
            self.folded.insert(r, two)

    # A pointer operand that fold_address_geps turned into a sum"""),
("""        # An icmp that only a branch reads is emitted with that branch.
""","""        # A shift that is part of a rotate is emitted with the `or`.
        if (inst.op == Opcode.Shl or inst.op == Opcode.LShr) and self.folded.get(sigil_name(inst.name)).is_some()
            return Ok(())
        # An icmp that only a branch reads is emitted with that branch.
"""),
("""        # Divide and a shift by a runtime count need the fixed accumulator
""","""        if inst.op == Opcode.Or
            match self.folded.get(local_bare(self.m, self.operand(inst, 0)))
                Some(part) => return self.lower_rotate(g, inst, @part, bits)
                None => pass
        # Divide and a shift by a runtime count need the fixed accumulator
"""),
("    # The fixed-register binary forms (divide,","""    fn lower_rotate(self: @&FnLower, g: @&Gen, inst: @Inst, part: @Fold, bits: i64) -> Result<(), Fail>
        let size: OpSize = if bits == 64 then OpSize.Quad else OpSize.Long
        let left: i64 = if part.offset > 0 then part.offset else part.offset + bits
        let x: i64 = self.get_reg(g, part.ptr)?
        let r: i64 = self.result_reg(g, inst, part.ptr, x)?
        g.op2("rol", size, g.imm(left), reg_op(r, size))?
        self.define_result(g, inst, r)

    # The fixed-register binary forms (divide,"""),
])
edit(S+'opt_overflow.ritz',[
("# The sum `a op b` and its overflow flag, appended to `keep`.\n","""# Compare the sum instead of building a 64-bit bound: `x > max - c` beside
# `x + c` says the sum wrapped below %x. Run last: the passes that prove a
# check dead read the bound.
pub fn compare_sums(m: @&Module)
    for fi in 0..m.funcs.len
        let f: Function = m.funcs.get(fi)
        for b in 0..f.nblocks
            let blk: Block = m.blocks.get(f.first_block + b)
            for k in 0..blk.count
                match past_bound(m, @blk, k)
                    Some(sum) => compare_sum(m, blk.first + k, sum)
                    None => pass

# The constant that instruction `inst` adds to its left operand.
fn step_of(m: @Module, inst: @Inst) -> Option<i64>
    if inst.op != Opcode.Add and inst.op != Opcode.Sub
        return None
    match int_of(m, operand(m, inst, 1))
        Some(n) => Some(if inst.op == Opcode.Sub then 0 -% n else n)
        None => None

# When instruction `k` of `blk` is an i64 compare of %x with the last value
# %x + c does not overflow from, for a sum made ahead of it in `blk`: the
# sum, as an instruction index.
fn past_bound(m: @Module, blk: @Block, k: i64) -> Option<i64>
    let ci: Inst = m.insts.get(blk.first + k)
    if ci.op != Opcode.ICmp or not (ci.pred.eq("sgt") or ci.pred.eq("slt"))
        return None
    let x: i64 = operand(m, @ci, 0)
    let bound: i64 = match int_of(m, operand(m, @ci, 1))
        Some(n) => n
        None => return None
    if value_bits(m, x) != 64 or local_bare(m, x).len == 0
        return None
    let up: bool = ci.pred.eq("sgt")
    let step: i64 = if up then signed_max(64) -% bound else (0 - signed_max(64) - 1) -% bound
    if step == 0 or (step > 0) != up
        return None
    for j in 0..k
        let inst: Inst = m.insts.get(blk.first + j)
        match step_of(m, @inst)
            Some(c) =>
                if c == step and local_bare(m, operand(m, @inst, 0)).eq(local_bare(m, x))
                    return Some(blk.first + j)
            None => pass
    None

# Icmp `at` becomes `sum < x`, or `sum > x` when the step was down.
fn compare_sum(m: @&Module, at: i64, sum: i64)
    var ci: Inst = m.insts.get(at)
    let x: i64 = operand(m, @ci, 0)
    ci.pred = if ci.pred.eq("sgt") then "slt" else "sgt"
    m.insts.set(at, ci)
    var ops: Vec<i64> = vec_new<i64>()
    ops.push(add_local(m, TY_I64, m.insts.get(sum).name))
    ops.push(x)
    set_ops(m, at, @ops)

# The sum `a op b` and its overflow flag, appended to `keep`.
"""),
])
edit(S+'opt.ritz',[
("import rllvm.opt_overflow { expand_overflow }","import rllvm.opt_overflow { compare_sums, expand_overflow }"),
("        round += 1\n    shrink(m)\n\nfn cleanup","        round += 1\n    shrink(m)\n    compare_sums(m)\n\nfn cleanup"),
])
