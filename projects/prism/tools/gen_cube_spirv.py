#!/usr/bin/env python3
"""Generate the cube's SPIR-V modules.

The vertex shader is:

    layout(location = 0) in vec3 in_pos;
    layout(location = 1) in vec3 in_color;
    layout(location = 0) out vec3 v_color;
    layout(push_constant) uniform Block { mat4 mvp; } pc;
    void main() {
        v_color = in_color;
        gl_Position = pc.mvp * vec4(in_pos, 1.0);
    }

The fragment shader is:

    layout(location = 0) in vec3 v_color;
    layout(location = 0) out vec4 out_color;
    void main() { out_color = vec4(v_color, 1.0); }

SPIR-V 1.0, Logical / GLSL450. The fragment entry uses OriginUpperLeft.
No glslang: the words are the shader. Rewrite src/gpu/shaders.ritz.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

OP_CAPABILITY = 17
OP_MEMORY_MODEL = 14
OP_ENTRY = 15
OP_EXEC_MODE = 16
OP_TYPE_VOID = 19
OP_TYPE_INT = 21
OP_TYPE_FLOAT = 22
OP_TYPE_VECTOR = 23
OP_TYPE_MATRIX = 24
OP_TYPE_STRUCT = 30
OP_TYPE_POINTER = 32
OP_TYPE_FUNCTION = 33
OP_CONSTANT = 43
OP_FUNCTION = 54
OP_FUNCTION_END = 56
OP_VARIABLE = 59
OP_LOAD = 61
OP_STORE = 62
OP_ACCESS_CHAIN = 65
OP_DECORATE = 71
OP_MEMBER_DECORATE = 72
OP_COMPOSITE_CONSTRUCT = 80
OP_COMPOSITE_EXTRACT = 81
OP_MATRIX_TIMES_VECTOR = 145
OP_LABEL = 248
OP_RETURN = 253

CAP_MATRIX = 0
CAP_SHADER = 1
MODEL_LOGICAL = 0
MODEL_GLSL450 = 1
EXEC_VERTEX = 0
EXEC_FRAGMENT = 4
MODE_ORIGIN_UPPER_LEFT = 7
SC_INPUT = 1
SC_OUTPUT = 3
SC_PUSH_CONSTANT = 9
DEC_BLOCK = 2
DEC_COL_MAJOR = 5
DEC_MATRIX_STRIDE = 7
DEC_BUILTIN = 11
DEC_LOCATION = 30
DEC_OFFSET = 35
BUILTIN_POSITION = 0
NAME_MAIN = (0x6E69616D, 0)


class Mod:
    def __init__(self) -> None:
        self.ops: list[tuple[int, tuple[int, ...]]] = []
        self.next_id = 1

    def fresh(self) -> int:
        i = self.next_id
        self.next_id += 1
        return i

    def op(self, opcode: int, *operands: int) -> None:
        self.ops.append((opcode, operands))

    def words(self) -> list[int]:
        body: list[int] = []
        for opcode, operands in self.ops:
            body.append(((len(operands) + 1) << 16) | opcode)
            body.extend(operands)
        return [0x07230203, 0x00010000, 0, self.next_id, 0, *body]


def f32_bits(value: float) -> int:
    return struct.unpack("<I", struct.pack("<f", value))[0]


def vertex_words() -> list[int]:
    m = Mod()
    m.op(OP_CAPABILITY, CAP_SHADER)
    m.op(OP_CAPABILITY, CAP_MATRIX)
    m.op(OP_MEMORY_MODEL, MODEL_LOGICAL, MODEL_GLSL450)
    void, fn, f32, v3, v4, mat4, i32 = (m.fresh() for _ in range(7))
    i0, one = m.fresh(), m.fresh()
    p_in, p_out4, p_out3 = m.fresh(), m.fresh(), m.fresh()
    block, p_pc, p_mat = m.fresh(), m.fresh(), m.fresh()
    pos, color, gl_pos, v_color, mvp, main = (m.fresh() for _ in range(6))
    m.op(OP_ENTRY, EXEC_VERTEX, main, *NAME_MAIN, pos, color, gl_pos, v_color)
    m.op(OP_DECORATE, gl_pos, DEC_BUILTIN, BUILTIN_POSITION)
    m.op(OP_DECORATE, pos, DEC_LOCATION, 0)
    m.op(OP_DECORATE, color, DEC_LOCATION, 1)
    m.op(OP_DECORATE, v_color, DEC_LOCATION, 0)
    m.op(OP_DECORATE, block, DEC_BLOCK)
    m.op(OP_MEMBER_DECORATE, block, 0, DEC_COL_MAJOR)
    m.op(OP_MEMBER_DECORATE, block, 0, DEC_MATRIX_STRIDE, 16)
    m.op(OP_MEMBER_DECORATE, block, 0, DEC_OFFSET, 0)
    m.op(OP_TYPE_VOID, void)
    m.op(OP_TYPE_FUNCTION, fn, void)
    m.op(OP_TYPE_FLOAT, f32, 32)
    m.op(OP_TYPE_VECTOR, v3, f32, 3)
    m.op(OP_TYPE_VECTOR, v4, f32, 4)
    m.op(OP_TYPE_MATRIX, mat4, v4, 4)
    m.op(OP_TYPE_INT, i32, 32, 1)
    m.op(OP_CONSTANT, i32, i0, 0)
    m.op(OP_CONSTANT, f32, one, f32_bits(1.0))
    m.op(OP_TYPE_POINTER, p_in, SC_INPUT, v3)
    m.op(OP_TYPE_POINTER, p_out4, SC_OUTPUT, v4)
    m.op(OP_TYPE_POINTER, p_out3, SC_OUTPUT, v3)
    m.op(OP_TYPE_STRUCT, block, mat4)
    m.op(OP_TYPE_POINTER, p_pc, SC_PUSH_CONSTANT, block)
    m.op(OP_TYPE_POINTER, p_mat, SC_PUSH_CONSTANT, mat4)
    m.op(OP_VARIABLE, p_in, pos, SC_INPUT)
    m.op(OP_VARIABLE, p_in, color, SC_INPUT)
    m.op(OP_VARIABLE, p_out4, gl_pos, SC_OUTPUT)
    m.op(OP_VARIABLE, p_out3, v_color, SC_OUTPUT)
    m.op(OP_VARIABLE, p_pc, mvp, SC_PUSH_CONSTANT)
    m.op(OP_FUNCTION, void, main, 0, fn)
    label = m.fresh()
    m.op(OP_LABEL, label)
    loaded_p, loaded_c = m.fresh(), m.fresh()
    m.op(OP_LOAD, v3, loaded_p, pos)
    m.op(OP_LOAD, v3, loaded_c, color)
    m.op(OP_STORE, v_color, loaded_c)
    px, py, pz = m.fresh(), m.fresh(), m.fresh()
    m.op(OP_COMPOSITE_EXTRACT, f32, px, loaded_p, 0)
    m.op(OP_COMPOSITE_EXTRACT, f32, py, loaded_p, 1)
    m.op(OP_COMPOSITE_EXTRACT, f32, pz, loaded_p, 2)
    p4 = m.fresh()
    m.op(OP_COMPOSITE_CONSTRUCT, v4, p4, px, py, pz, one)
    mat_ptr, mat, clip = m.fresh(), m.fresh(), m.fresh()
    m.op(OP_ACCESS_CHAIN, p_mat, mat_ptr, mvp, i0)
    m.op(OP_LOAD, mat4, mat, mat_ptr)
    m.op(OP_MATRIX_TIMES_VECTOR, v4, clip, mat, p4)
    m.op(OP_STORE, gl_pos, clip)
    m.op(OP_RETURN)
    m.op(OP_FUNCTION_END)
    return m.words()


def fragment_words() -> list[int]:
    m = Mod()
    m.op(OP_CAPABILITY, CAP_SHADER)
    m.op(OP_MEMORY_MODEL, MODEL_LOGICAL, MODEL_GLSL450)
    void, fn, f32, v3, v4, one = (m.fresh() for _ in range(6))
    p_in, p_out = m.fresh(), m.fresh()
    color, out, main = m.fresh(), m.fresh(), m.fresh()
    m.op(OP_ENTRY, EXEC_FRAGMENT, main, *NAME_MAIN, color, out)
    m.op(OP_EXEC_MODE, main, MODE_ORIGIN_UPPER_LEFT)
    m.op(OP_DECORATE, color, DEC_LOCATION, 0)
    m.op(OP_DECORATE, out, DEC_LOCATION, 0)
    m.op(OP_TYPE_VOID, void)
    m.op(OP_TYPE_FUNCTION, fn, void)
    m.op(OP_TYPE_FLOAT, f32, 32)
    m.op(OP_TYPE_VECTOR, v3, f32, 3)
    m.op(OP_TYPE_VECTOR, v4, f32, 4)
    m.op(OP_CONSTANT, f32, one, f32_bits(1.0))
    m.op(OP_TYPE_POINTER, p_in, SC_INPUT, v3)
    m.op(OP_TYPE_POINTER, p_out, SC_OUTPUT, v4)
    m.op(OP_VARIABLE, p_in, color, SC_INPUT)
    m.op(OP_VARIABLE, p_out, out, SC_OUTPUT)
    m.op(OP_FUNCTION, void, main, 0, fn)
    label = m.fresh()
    m.op(OP_LABEL, label)
    loaded = m.fresh()
    m.op(OP_LOAD, v3, loaded, color)
    x, y, z = m.fresh(), m.fresh(), m.fresh()
    m.op(OP_COMPOSITE_EXTRACT, f32, x, loaded, 0)
    m.op(OP_COMPOSITE_EXTRACT, f32, y, loaded, 1)
    m.op(OP_COMPOSITE_EXTRACT, f32, z, loaded, 2)
    rgba = m.fresh()
    m.op(OP_COMPOSITE_CONSTRUCT, v4, rgba, x, y, z, one)
    m.op(OP_STORE, out, rgba)
    m.op(OP_RETURN)
    m.op(OP_FUNCTION_END)
    return m.words()


def check(words: list[int], name: str) -> None:
    if words[0] != 0x07230203:
        raise SystemExit(f"{name}: bad magic")
    if len(words) < 5 or words[3] < 1:
        raise SystemExit(f"{name}: bad header")
    i = 5
    while i < len(words):
        count = words[i] >> 16
        if count < 1 or i + count > len(words):
            raise SystemExit(f"{name}: instruction at {i} overruns")
        i += count
    if i != len(words):
        raise SystemExit(f"{name}: trailing words")


def emit_array(name: str, words: list[int]) -> str:
    lines = [f"pub const {name}: [{len(words)}]u32 = ["]
    for i in range(0, len(words), 8):
        chunk = ", ".join(f"0x{w:08X}" for w in words[i:i + 8])
        lines.append(f"    {chunk},")
    lines.append("]")
    return "\n".join(lines)


def main() -> None:
    vertex = vertex_words()
    fragment = fragment_words()
    check(vertex, "vertex")
    check(fragment, "fragment")
    if len(vertex) <= len(fragment):
        raise SystemExit("vertex module is not longer than the fragment module")
    root = Path(__file__).resolve().parents[1]
    out = root / "src" / "gpu" / "shaders.ritz"
    out.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join([
        "# shaders: SPIR-V for the cube's one vertex shader and one fragment shader.",
        "#",
        "# The vertex shader multiplies a vec3 position by a push-constant",
        "# column-major mat4 and passes a vec3 color through. The fragment",
        "# shader writes that color with alpha 1 and OriginUpperLeft.",
        "# Regenerate with tools/gen_cube_spirv.py. The words are the shader.",
        "",
        emit_array("VERTEX_SPIRV", vertex),
        "",
        emit_array("FRAGMENT_SPIRV", fragment),
        "",
    ])
    out.write_text(text)
    scratch = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if scratch is not None:
        scratch.mkdir(parents=True, exist_ok=True)
        (scratch / "cube.vert.spv").write_bytes(struct.pack(f"<{len(vertex)}I", *vertex))
        (scratch / "cube.frag.spv").write_bytes(struct.pack(f"<{len(fragment)}I", *fragment))
    print(f"vertex {len(vertex)} words, fragment {len(fragment)} words -> {out}")


if __name__ == "__main__":
    main()
