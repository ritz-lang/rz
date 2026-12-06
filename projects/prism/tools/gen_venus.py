#!/usr/bin/env python3
# gen_venus.py: read vk.xml, the Venus protocol XML and the command
# serialisation XML, and write the Ritz encoder and decoder for the
# triangle subset. The wire rules are Mesa's: a command is its type, a
# zero flags word, then each argument; a pointer is a presence word; an
# array is a count then its elements; a static array is counted too;
# a struct with sType writes that constant and a null pNext.

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
XML_DIR = HERE / "venus"
OUT = HERE.parent / "src" / "gpu" / "venus_cs.ritz"

COMMANDS = [
    "vkCreateInstance",
    "vkEnumeratePhysicalDevices",
    "vkGetPhysicalDeviceFeatures",
    "vkGetPhysicalDeviceQueueFamilyProperties",
    "vkGetPhysicalDeviceMemoryProperties",
    "vkCreateDevice",
    "vkGetDeviceQueue",
    "vkDestroyDevice",
    "vkAllocateMemory",
    "vkFreeMemory",
    "vkMapMemory",
    "vkUnmapMemory",
    "vkBindBufferMemory",
    "vkBindImageMemory",
    "vkCreateBuffer",
    "vkDestroyBuffer",
    "vkCreateImage",
    "vkDestroyImage",
    "vkCreateImageView",
    "vkDestroyImageView",
    "vkCreateShaderModule",
    "vkDestroyShaderModule",
    "vkCreatePipelineLayout",
    "vkDestroyPipelineLayout",
    "vkCreateGraphicsPipelines",
    "vkDestroyPipeline",
    "vkCreateRenderPass",
    "vkDestroyRenderPass",
    "vkCreateFramebuffer",
    "vkDestroyFramebuffer",
    "vkCreateCommandPool",
    "vkDestroyCommandPool",
    "vkAllocateCommandBuffers",
    "vkFreeCommandBuffers",
    "vkBeginCommandBuffer",
    "vkEndCommandBuffer",
    "vkCmdBeginRenderPass",
    "vkCmdEndRenderPass",
    "vkCmdBindPipeline",
    "vkCmdBindVertexBuffers",
    "vkCmdDraw",
    "vkQueueSubmit",
    "vkCreateFence",
    "vkWaitForFences",
    "vkDestroyFence",
    "vkCreateRingMESA",
    "vkNotifyRingMESA",
]

UNION_TAG = {
    "VkClearColorValue": 2,
    "VkClearValue": 0,
}

KEYWORDS = {
    "type", "fn", "let", "var", "if", "else", "match", "for", "while",
    "loop", "return", "struct", "enum", "impl", "pub", "import", "const",
    "true", "false", "self", "as", "in", "mod", "trait", "box", "null",
    "pass", "and", "or", "not", "where", "break", "continue",
}

MAX_ARRAY = 1048576


def snake(name):
    out = []
    for i, ch in enumerate(name):
        if ch.isupper() and i > 0:
            prev = name[i - 1]
            nxt = name[i + 1] if i + 1 < len(name) else ""
            if prev.islower() or prev.isdigit() or (nxt.islower() and nxt != ""):
                out.append("_")
        if ch.isdigit() and i > 0 and name[i - 1].isalpha():
            out.append("_")
        out.append(ch.lower())
    text = "".join(out).replace("__", "_")
    if text in KEYWORDS:
        text += "_field"
    return text


def field_ident(raw):
    s = raw
    if s.startswith("pp") and len(s) > 2 and s[2].isupper():
        s = s[2:]
    elif s.startswith("p") and len(s) > 1 and s[1].isupper():
        s = s[1:]
    return snake(s)


def local_text(el):
    parts = []
    if el.text:
        parts.append(el.text)
    for child in el:
        if child.tag == "comment":
            pass
        elif child.tag == "name":
            parts.append(" ")
        else:
            if child.text:
                parts.append(child.text)
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def child_text(el, tag):
    node = el.find(tag)
    if node is None or node.text is None:
        return ""
    return node.text.strip()


class Registry:
    def __init__(self):
        self.types = {}
        self.constants = {}
        self.enums = {}
        self.commands = {}
        self.enum_width = {}

    def add_tree(self, root, ext_number=None):
        for enums in root.iter("enums"):
            name = enums.get("name")
            for enum in enums.findall("enum"):
                self.add_enum(enum, name, ext_number)
        for ext in root.iter("extension"):
            number = ext.get("number")
            number = int(number) if number else ext_number
            for enum in ext.iter("enum"):
                self.add_enum(enum, enum.get("extends"), number)
        for ty in root.iter("type"):
            cat = ty.get("category")
            name = ty.get("name") or child_text(ty, "name")
            if not name or cat is None or not for_vulkan(ty):
                continue
            if cat in ("struct", "union"):
                self.types[name] = ("struct" if cat == "struct" else "union", ty)
            elif cat == "handle":
                self.types[name] = ("handle", ty)
            elif cat == "bitmask":
                self.types[name] = ("bitmask", ty)
            elif cat == "basetype":
                self.types[name] = ("basetype", ty)
            elif cat == "enum":
                self.types[name] = ("enum", ty)
                if ty.get("bitwidth"):
                    self.enum_width[name] = int(ty.get("bitwidth"))
            elif cat == "funcpointer":
                self.types[name] = ("funcpointer", ty)
        for cmd in root.iter("command"):
            if cmd.get("alias") or not for_vulkan(cmd):
                continue
            cname = child_text(cmd, "proto/name") if cmd.find("proto") is not None else ""
            if not cname:
                cname = child_text(cmd.find("proto"), "name") if cmd.find("proto") is not None else ""
            if cname and cmd.find("proto") is not None:
                self.commands[cname] = cmd

    def add_enum(self, enum, group, ext_number):
        name = enum.get("name")
        if not name:
            return
        if enum.get("alias"):
            self.constants[name] = ("alias", enum.get("alias"))
            return
        if enum.get("value") and not enum.get("value").startswith('"'):
            raw = enum.get("value").replace("U", "").replace("L", "")
            try:
                self.constants[name] = ("num", int(raw, 0))
            except ValueError:
                return
            return
        if enum.get("offset") is not None:
            number = enum.get("extnumber")
            number = int(number) if number else ext_number
            if number is None:
                return
            value = 1000000000 + (int(number) - 1) * 1000 + int(enum.get("offset"))
            if enum.get("dir") == "-":
                value = -value
            self.constants[name] = ("num", value)
            return
        if enum.get("bitpos") is not None:
            self.constants[name] = ("num", 1 << int(enum.get("bitpos")))

    def resolve_const(self, name, seen=None):
        seen = seen or set()
        if name in seen or name not in self.constants:
            return None
        kind, val = self.constants[name]
        if kind == "num":
            return val
        seen.add(name)
        return self.resolve_const(val, seen)


def parse_array(member):
    sizes = []
    seen_name = False
    for child in member:
        if child.tag == "name":
            seen_name = True
            if child.tail:
                for piece in child.tail.replace("]", "[").split("["):
                    piece = piece.strip()
                    if piece.isdigit():
                        sizes.append(int(piece))
        elif child.tag == "enum" and seen_name and child.text:
            sizes.append(child.text.strip())
        elif seen_name and child.tail:
            for piece in child.tail.replace("]", "[").split("["):
                piece = piece.strip()
                if piece.isdigit():
                    sizes.append(int(piece))
    return sizes


def pointer_depth(member):
    return local_text(member).count("*")


def is_const_ptr(member):
    return "const" in local_text(member)


# vk.xml carries a Vulkan SC twin of many members. Venus encodes the
# Vulkan one. A missing api attribute means both.
def for_vulkan(el):
    api = el.get("api")
    if not api:
        return True
    return "vulkan" in [part.strip() for part in api.split(",")]


class Field:
    def __init__(self):
        self.raw = ""
        self.ident = ""
        self.type_name = ""
        self.pointer = 0
        self.const = False
        self.sizes = []
        self.len_expr = ""
        self.altlen = ""
        self.optional = False
        self.kind = ""
        self.elem = ""
        self.width = 4
        self.null_only = False
        self.static_n = None


class Gen:
    def __init__(self, reg):
        self.reg = reg
        self.structs = {}
        self.order = []
        self.lines = []
        self.needs_partial = set()
        self.failed = False

    def log(self, msg):
        print(msg, file=sys.stderr)

    def die(self, msg):
        self.log("error: " + msg)
        self.failed = True

    def primitive(self, name, seen=None):
        seen = seen or set()
        if name in seen:
            return None
        if name in ("uint8_t", "uint16_t", "char"):
            return ("u8", 1)
        if name in ("uint32_t", "int32_t", "float"):
            return ("u32" if name != "int32_t" else "i32", 4)
        if name == "int32_t":
            return ("i32", 4)
        if name in ("uint64_t", "int64_t", "double", "size_t"):
            return ("u64" if name != "int64_t" else "i64", 8)
        if name == "void":
            return ("void", 0)
        info = self.reg.types.get(name)
        if not info:
            if name == "size_t":
                return ("u64", 8)
            return None
        kind, node = info
        if kind == "basetype":
            inner = child_text(node, "type")
            return self.primitive(inner, seen | {name})
        if kind == "bitmask":
            inner = child_text(node, "type")
            prim = self.primitive(inner, seen | {name})
            if prim:
                return prim
            return ("u32", 4)
        if kind == "enum":
            width = self.reg.enum_width.get(name, 32)
            if width == 64:
                return ("u64", 8)
            return ("u32", 4)
        if kind == "handle":
            return ("u64", 8)
        if kind == "funcpointer":
            return ("fn", 0)
        if kind in ("struct", "union"):
            return (kind, 0)
        return None

    def classify(self, member):
        f = Field()
        f.raw = child_text(member, "name")
        f.ident = field_ident(f.raw)
        f.type_name = child_text(member, "type")
        f.pointer = pointer_depth(member)
        f.const = is_const_ptr(member)
        f.sizes = parse_array(member)
        f.len_expr = member.get("len") or ""
        f.altlen = member.get("altlen") or ""
        f.optional = member.get("optional") in ("true", "true,true", "true,false")
        if f.raw in ("sType", "pNext"):
            f.kind = f.raw
            return f
        if f.type_name == "VkAllocationCallbacks":
            f.kind = "allocator"
            return f
        prim = self.primitive(f.type_name)
        if prim is None:
            self.die("unknown type %s on %s" % (f.type_name, f.raw))
            f.kind = "bad"
            return f
        ritz, width = prim
        f.width = width
        if ritz == "fn":
            f.kind = "allocator"
            return f
        if ritz == "void":
            f.kind = "blob" if f.len_expr else "void_ptr"
            return f
        if ritz in ("struct", "union"):
            counted = bool(f.sizes) or (bool(f.len_expr) and "null-terminated" not in f.len_expr)
            if counted:
                f.kind = "struct_array"
            elif f.pointer >= 1:
                f.kind = "struct_ptr"
            else:
                f.kind = "struct_value"
            f.elem = f.type_name
            return f
        if ritz == "u64" and self.reg.types.get(f.type_name, ("", None))[0] == "handle":
            if f.pointer >= 1 and (f.len_expr or f.sizes):
                f.kind = "handle_array"
            elif f.pointer >= 1:
                f.kind = "handle_ptr"
            else:
                f.kind = "handle"
            return f
        scalar = "u64" if width == 8 else ("i32" if ritz == "i32" else ("i64" if ritz == "i64" else "u32"))
        if width == 1:
            scalar = "u8"
        f.elem = scalar
        if f.type_name == "char" and "null-terminated" in f.len_expr and f.pointer == 1 and not f.sizes:
            f.kind = "string"
            return f
        if f.type_name == "char" and f.pointer >= 2:
            f.kind = "string_array"
            return f
        if f.sizes or (f.pointer >= 1 and f.len_expr):
            if scalar == "u8":
                f.kind = "bytes"
            elif scalar in ("u64", "i64"):
                f.kind = "u64_array"
            else:
                f.kind = "u32_array"
            if len(f.sizes) == 1 and isinstance(f.sizes[0], int):
                f.static_n = f.sizes[0]
            elif len(f.sizes) == 1 and isinstance(f.sizes[0], str):
                f.static_n = self.reg.resolve_const(f.sizes[0])
            elif len(f.sizes) > 1:
                n = 1
                for size in f.sizes:
                    got = size if isinstance(size, int) else self.reg.resolve_const(size)
                    if not got:
                        self.die("bad array bound on %s" % f.raw)
                        got = 1
                    n *= got
                f.static_n = n
            return f
        if f.pointer >= 1:
            f.kind = "scalar_ptr"
            return f
        f.kind = "scalar"
        return f

    def struct_fields(self, name):
        if name in self.structs:
            return self.structs[name]
        info = self.reg.types.get(name)
        if not info or info[0] not in ("struct", "union"):
            self.die("not a struct: " + name)
            self.structs[name] = []
            return []
        if info[0] == "union":
            self.structs[name] = self.union_fields(name, info[1])
            return self.structs[name]
        fields = []
        seen = set()
        for member in info[1].findall("member"):
            if not for_vulkan(member):
                continue
            raw = child_text(member, "name")
            if raw in seen:
                continue
            seen.add(raw)
            fields.append(self.classify(member))
        self.structs[name] = fields
        return fields

    def union_fields(self, name, node):
        tag = UNION_TAG.get(name)
        members = node.findall("member")
        if tag is None or tag >= len(members) or not for_vulkan(members[tag]):
            self.die("no union tag for " + name)
            return []
        chosen = self.classify(members[tag])
        chosen.kind = "union_arm"
        chosen.union_tag = tag
        chosen.union_name = name
        return [chosen]

    def depend(self, name, stack):
        if name in self.order:
            return
        if name in stack:
            return
        stack.add(name)
        for field in self.struct_fields(name):
            if field.elem and field.elem.startswith("Vk") and field.kind in ("struct_ptr", "struct_array", "struct_value", "union_arm"):
                if field.elem in stack:
                    field.null_only = True
                else:
                    self.depend(field.elem, stack)
        stack.remove(name)
        if name not in self.order:
            self.order.append(name)

    def emit(self, line=""):
        self.lines.append(line)

    def ritz_type(self, field):
        if field.null_only:
            return None
        if field.kind == "union_arm":
            if field.static_n:
                return "Span<u32>"
            if self.reg.types.get(field.type_name, ("", None))[0] in ("struct", "union"):
                return self.type_ident(field.type_name)
            return "u32"
        if field.kind == "scalar":
            if field.elem == "i32":
                return "i32"
            if field.elem in ("u64", "i64") or field.width == 8:
                return "u64"
            if field.elem == "u8" or field.width == 1:
                return "u32"
            return "u32"
        if field.kind == "handle":
            return "u64"
        if field.kind in ("u32_array",):
            return "Span<u32>"
        if field.kind == "u64_array":
            return "Span<u64>"
        if field.kind in ("bytes", "string", "blob"):
            return "Span<u8>"
        if field.kind == "string_array":
            return "Span<Span<u8>>"
        if field.kind == "handle_array":
            return "Span<u64>"
        if field.kind == "struct_array":
            return "Span<%s>" % self.type_ident(field.elem)
        if field.kind in ("struct_ptr", "struct_value"):
            return self.type_ident(field.elem)
        if field.kind in ("scalar_ptr", "void_ptr", "blob", "handle_ptr", "allocator"):
            return None
        return "u32"

    def type_ident(self, vk_name):
        if vk_name.startswith("Vk"):
            return snake(vk_name[2:])
        return snake(vk_name)

    def stype_of(self, name):
        for field in self.struct_fields(name):
            if field.raw == "sType":
                info = self.reg.types[name][1]
                for member in info.findall("member"):
                    if child_text(member, "name") == "sType":
                        return member.get("values")
        return None

    def stored_fields(self, name):
        out = []
        for field in self.struct_fields(name):
            if field.kind in ("sType", "pNext", "allocator"):
                continue
            if field.null_only or field.kind in ("void_ptr", "scalar_ptr"):
                out.append((field, "has_" + field.ident, "bool"))
                continue
            if field.kind in ("struct_ptr", "handle_ptr"):
                out.append((field, "has_" + field.ident, "bool"))
            ritz = self.ritz_type(field)
            if ritz:
                out.append((field, field.ident, ritz))
        return out

    def length_names(self, fields):
        names = set()
        for field in fields:
            for part in (field.len_expr or "").replace(" ", "").split(","):
                if part and part != "null-terminated" and "->" not in part and "/" not in part:
                    names.add(part)
        return names

    def gen_struct(self, name):
        ident = self.type_ident(name)
        fields = self.stored_fields(name)
        self.emit("# `%s` as the Venus encoder sees it. pNext is not stored." % name)
        self.emit("pub struct %s" % ident)
        if not fields:
            self.emit("    marker: u32")
        else:
            for _field, fname, ritz in fields:
                self.emit("    %s: %s" % (fname, ritz))
        self.emit("")
        self.emit("fn empty_%s() -> %s" % (ident, ident))
        if not fields:
            self.emit("    %s { marker: 0 }" % ident)
        else:
            self.emit("    %s {" % ident)
            for _field, fname, ritz in fields:
                self.emit("        %s: %s," % (fname, self.zero_of(ritz)))
            self.emit("    }")
        self.emit("")

    def zero_of(self, ritz):
        if ritz == "bool":
            return "false"
        if ritz == "i32":
            return "0"
        if ritz == "u64":
            return "0"
        if ritz == "u32":
            return "0"
        if ritz.startswith("Span<"):
            inner = ritz[len("Span<"):-1]
            return "span_empty<%s>()" % inner
        return "empty_%s()" % ritz

    def write_scalar(self, expr, field, dst):
        if field.elem == "i32" or field.kind == "scalar" and field.elem == "i32":
            dst.append("    cs.write_u32(%s as u32)" % expr)
            return
        if field.width == 8 or field.elem in ("u64", "i64"):
            dst.append("    cs.write_u64(%s)" % expr)
            return
        if field.width == 1 or field.elem == "u8":
            dst.append("    cs.write_u32(%s as u32)" % expr)
            return
        dst.append("    cs.write_u32(%s)" % expr)

    def gen_encode_fields(self, name, partial, dst, val):
        fields = self.struct_fields(name)
        if name in UNION_TAG and fields:
            arm = fields[0]
            dst.append("    cs.write_u32(%d)" % arm.union_tag)
            self.gen_encode_field(arm, partial, dst, val, fields)
            return
        stype = self.stype_of(name)
        if stype:
            value = self.reg.resolve_const(stype)
            if value is None:
                self.die("no sType value " + stype)
                value = 0
            const = "STYPE_" + stype.replace("VK_STRUCTURE_TYPE_", "")
            dst.append("    cs.write_u32(%s)" % const)
            dst.append("    cs.write_u32(0)")
        lengths = self.length_names(fields)
        for field in fields:
            if field.kind in ("sType", "pNext"):
                continue
            if partial and field.kind == "scalar" and field.raw not in lengths:
                continue
            if partial and field.kind in ("u32_array", "u64_array", "bytes", "string", "string_array") and field.raw not in lengths:
                if field.static_n is None:
                    dst.append("    cs.write_u32(0)")
                    continue
            self.gen_encode_field(field, partial, dst, val, fields)

    def gen_encode_field(self, field, partial, dst, val, siblings):
        if field.kind == "allocator" or (field.null_only and field.kind != "struct_ptr"):
            dst.append("    cs.write_u32(0)")
            return
        if field.null_only and field.kind == "struct_ptr":
            dst.append("    cs.write_u32(0)")
            return
        if field.kind == "void_ptr":
            dst.append("    cs.write_u32(if %s.has_%s then 1 else 0)" % (val, field.ident))
            return
        if field.kind == "scalar":
            self.write_scalar("%s.%s" % (val, field.ident), field, dst)
            return
        if field.kind == "handle":
            dst.append("    cs.write_u64(%s.%s)" % (val, field.ident))
            return
        if field.kind == "scalar_ptr":
            dst.append("    cs.write_u32(if %s.has_%s then 1 else 0)" % (val, field.ident))
            if not partial:
                dst.append("    if %s.has_%s" % (val, field.ident))
                self.write_scalar("0", field, dst)
            return
        if field.kind == "handle_ptr":
            dst.append("    cs.write_u32(if %s.has_%s then 1 else 0)" % (val, field.ident))
            dst.append("    if %s.has_%s" % (val, field.ident))
            dst.append("        cs.write_u64(%s.%s)" % (val, field.ident))
            return
        if field.kind == "struct_value":
            fn = "encode_%s" % self.type_ident(field.elem)
            if partial:
                fn += "_partial"
                self.needs_partial.add(field.elem)
            dst.append("    %s(cs, @%s.%s)" % (fn, val, field.ident))
            return
        if field.kind == "struct_ptr":
            dst.append("    cs.write_u32(if %s.has_%s then 1 else 0)" % (val, field.ident))
            dst.append("    if %s.has_%s" % (val, field.ident))
            fn = "encode_%s" % self.type_ident(field.elem)
            if partial:
                fn += "_partial"
                self.needs_partial.add(field.elem)
            dst.append("        %s(cs, @%s.%s)" % (fn, val, field.ident))
            return
        if field.kind == "union_arm":
            if field.static_n and field.elem in ("u32", "i32", "u8"):
                saved = field.kind
                field.kind = "u32_array"
                self.gen_counted_words(field, dst, val, partial)
                field.kind = saved
            elif self.reg.types.get(field.type_name, ("", None))[0] in ("struct", "union"):
                fn = "encode_%s" % self.type_ident(field.type_name)
                dst.append("    %s(cs, @%s.%s)" % (fn, val, field.ident))
            else:
                saved = field.kind
                field.kind = "u32_array"
                self.gen_counted_words(field, dst, val, partial)
                field.kind = saved
            return
        if field.kind in ("u32_array", "u64_array", "bytes", "handle_array", "struct_array", "string_array"):
            self.gen_counted_words(field, dst, val, partial)
            return
        if field.kind == "string":
            dst.append("    cs.write_string(%s.%s)" % (val, field.ident))
            return
        if field.kind == "blob":
            self.gen_counted_words(field, dst, val, partial)
            return
        self.die("cannot encode %s kind %s" % (field.raw, field.kind))

    def gen_counted_words(self, field, dst, val, partial):
        span = "%s.%s" % (val, field.ident)
        if field.kind == "struct_array":
            dst.append("    let n_%s: i64 = %s.len()" % (field.ident, span))
            if field.static_n:
                dst.append("    if n_%s != %d" % (field.ident, field.static_n))
                dst.append("        cs.mark_bad()")
            dst.append("    if not write_count(cs, n_%s)" % field.ident)
            dst.append("        return")
            fn = "encode_%s" % self.type_ident(field.elem)
            if partial:
                fn += "_partial"
                self.needs_partial.add(field.elem)
            dst.append("    for i_%s in 0..n_%s" % (field.ident, field.ident))
            dst.append("        let elem_%s: %s = %s.get(i_%s)" % (field.ident, self.type_ident(field.elem), span, field.ident))
            dst.append("        %s(cs, @elem_%s)" % (fn, field.ident))
            return
        if field.kind == "string_array":
            dst.append("    let n_%s: i64 = %s.len()" % (field.ident, span))
            dst.append("    if not write_count(cs, n_%s)" % field.ident)
            dst.append("        return")
            dst.append("    for i_%s in 0..n_%s" % (field.ident, field.ident))
            dst.append("        cs.write_string(%s.get(i_%s))" % (span, field.ident))
            return
        if partial and field.kind in ("u32_array", "u64_array", "bytes"):
            dst.append("    cs.write_u32(0)")
            return
        if field.kind == "u32_array":
            dst.append("    let n_%s: i64 = %s.len()" % (field.ident, span))
            if field.static_n:
                dst.append("    if n_%s != %d" % (field.ident, field.static_n))
                dst.append("        cs.mark_bad()")
            dst.append("    if not write_count(cs, n_%s)" % field.ident)
            dst.append("        return")
            dst.append("    cs.write_raw(%s.as_bytes())" % span)
            return
        if field.kind == "u64_array" or field.kind == "handle_array":
            dst.append("    let n_%s: i64 = %s.len()" % (field.ident, span))
            dst.append("    if not write_count(cs, n_%s)" % field.ident)
            dst.append("        return")
            dst.append("    cs.write_raw(%s.as_bytes())" % span)
            return
        if field.kind in ("bytes", "blob"):
            dst.append("    let n_%s: i64 = %s.len()" % (field.ident, span))
            if field.static_n:
                dst.append("    if n_%s != %d" % (field.ident, field.static_n))
                dst.append("        cs.mark_bad()")
            dst.append("    if not write_count(cs, n_%s)" % field.ident)
            dst.append("        return")
            dst.append("    cs.write_raw(%s)" % span)
            return
        self.die("bad array " + field.raw)

    def gen_encode_fn(self, name, partial):
        ident = self.type_ident(name)
        fn = "encode_%s" % ident
        if partial:
            fn += "_partial"
        self.emit("# Encode `%s`%s." % (name, ", skipping scalars the reply owns" if partial else ""))
        self.emit("pub fn %s(cs: @&Cs, val: @%s)" % (fn, ident))
        body = []
        self.gen_encode_fields(name, partial, body, "val")
        if not body:
            body.append("    if cs.failed()")
            body.append("        return")
        # A partial that never reads val still has to mention it.
        mentions = "\n".join(body)
        if "val" not in mentions:
            stored = self.stored_fields(name)
            if not stored:
                body.append("    if val.marker != 0 and false")
                body.append("        cs.mark_bad()")
            else:
                fname, ritz = stored[0][1], stored[0][2]
                body.append("    let _touch: %s = val.%s" % (ritz, fname))
                body.append("    if false")
                body.append("        cs.mark_bad()")
        for line in body:
            self.emit(line)
        self.emit("")

    def gen_decode_fn(self, name):
        ident = self.type_ident(name)
        self.emit("# Decode `%s`. A short buffer is None. Array storage is consumed and not returned." % name)
        self.emit("pub fn decode_%s(dec: @&Dec) -> Option<%s>" % (ident, ident))
        self.emit("    var out: %s = empty_%s()" % (ident, ident))
        body = []
        self.gen_decode_fields(name, body)
        for line in body:
            self.emit(line)
        self.emit("    if not dec.alive()")
        self.emit("        return None")
        self.emit("    Some(out)")
        self.emit("")

    def gen_decode_fields(self, name, dst):
        fields = self.struct_fields(name)
        if name in UNION_TAG and fields:
            arm = fields[0]
            dst.append("    let tag_%s: u32 = dec.read_u32()" % arm.ident)
            dst.append("    if tag_%s != %d" % (arm.ident, arm.union_tag))
            dst.append("        dec.mark_bad()")
            dst.append("        return None")
            self.gen_decode_field(arm, dst)
            return
        if self.stype_of(name):
            stype = self.stype_of(name)
            const = "STYPE_" + stype.replace("VK_STRUCTURE_TYPE_", "")
            dst.append("    let stype_%s: u32 = dec.read_u32()" % snake(name))
            dst.append("    let pnext_%s: u32 = dec.read_u32()" % snake(name))
            dst.append("    if stype_%s != %s or pnext_%s != 0" % (snake(name), const, snake(name)))
            dst.append("        dec.mark_bad()")
            dst.append("        return None")
        for field in fields:
            if field.kind in ("sType", "pNext"):
                continue
            self.gen_decode_field(field, dst)

    def gen_decode_field(self, field, dst):
        if field.kind in ("allocator",) or field.null_only:
            dst.append("    let skip_%s: u32 = dec.read_u32()" % field.ident)
            dst.append("    if skip_%s != 0" % field.ident)
            dst.append("        dec.mark_bad()")
            dst.append("        return None")
            return
        if field.kind == "void_ptr":
            dst.append("    out.has_%s = dec.read_u32() != 0" % field.ident)
            return
        if field.kind == "scalar":
            if field.width == 8 or field.elem in ("u64", "i64"):
                dst.append("    out.%s = dec.read_u64()" % field.ident)
            elif field.elem == "i32":
                dst.append("    out.%s = dec.read_u32() as i32" % field.ident)
            else:
                dst.append("    out.%s = dec.read_u32()" % field.ident)
            return
        if field.kind == "handle":
            dst.append("    out.%s = dec.read_u64()" % field.ident)
            return
        if field.kind == "scalar_ptr":
            dst.append("    let has_%s: u32 = dec.read_u32()" % field.ident)
            dst.append("    out.has_%s = has_%s != 0" % (field.ident, field.ident))
            dst.append("    if out.has_%s" % field.ident)
            dst.append("        let _drop_%s: u32 = dec.read_u32()" % field.ident)
            return
        if field.kind == "handle_ptr":
            dst.append("    let has_%s: u32 = dec.read_u32()" % field.ident)
            dst.append("    out.has_%s = has_%s != 0" % (field.ident, field.ident))
            dst.append("    if out.has_%s" % field.ident)
            dst.append("        out.%s = dec.read_u64()" % field.ident)
            return
        if field.kind == "struct_value":
            dst.append("    match decode_%s(dec)" % self.type_ident(field.elem))
            dst.append("        Some(parsed_%s) => out.%s = parsed_%s" % (field.ident, field.ident, field.ident))
            dst.append("        None => return None")
            return
        if field.kind == "struct_ptr":
            dst.append("    let has_%s: u32 = dec.read_u32()" % field.ident)
            dst.append("    out.has_%s = has_%s != 0" % (field.ident, field.ident))
            dst.append("    if out.has_%s" % field.ident)
            dst.append("        match decode_%s(dec)" % self.type_ident(field.elem))
            dst.append("            Some(parsed_%s) => out.%s = parsed_%s" % (field.ident, field.ident, field.ident))
            dst.append("            None => return None")
            return
        if field.kind == "string":
            dst.append("    if not dec.consume_string()")
            dst.append("        return None")
            return
        if field.kind in ("u32_array", "u64_array", "bytes", "handle_array", "struct_array", "string_array", "blob", "union_arm"):
            self.gen_decode_array(field, dst)
            return
        self.die("cannot decode %s kind %s" % (field.raw, field.kind))

    def gen_decode_array(self, field, dst):
        limit = str(field.static_n) if field.static_n else str(MAX_ARRAY)
        if field.static_n:
            dst.append("    let n_%s: i64 = read_count(dec, %s)" % (field.ident, limit))
            dst.append("    if n_%s != %d" % (field.ident, field.static_n))
            dst.append("        dec.mark_bad()")
            dst.append("        return None")
        else:
            dst.append("    let n_%s: i64 = read_count(dec, %s)" % (field.ident, limit))
        if field.kind == "struct_array":
            dst.append("    for j_%s in 0..n_%s" % (field.ident, field.ident))
            dst.append("        match decode_%s(dec)" % self.type_ident(field.elem))
            dst.append("            Some(_) => pass")
            dst.append("            None => return None")
            return
        if field.kind == "string_array":
            dst.append("    for j_%s in 0..n_%s" % (field.ident, field.ident))
            dst.append("        if not dec.consume_string()")
            dst.append("            return None")
            return
        if field.kind == "union_arm":
            if field.static_n:
                dst.append("    if not dec.skip(n_%s * 4)" % field.ident)
                dst.append("        return None")
            else:
                dst.append("    match decode_%s(dec)" % self.type_ident(field.type_name))
                dst.append("        Some(_) => pass")
                dst.append("        None => return None")
            return
        mult = 8 if field.kind in ("u64_array", "handle_array") else 4
        if field.kind in ("bytes", "blob"):
            dst.append("    if not dec.consume_bytes(n_%s)" % field.ident)
            dst.append("        return None")
            return
        dst.append("    if not dec.skip(n_%s * %d)" % (field.ident, mult))
        dst.append("        return None")

    def command_params(self, cmd):
        params = []
        seen = set()
        for param in cmd.findall("param"):
            if not for_vulkan(param):
                continue
            raw = child_text(param, "name")
            if raw in seen:
                continue
            seen.add(raw)
            params.append(self.classify(param))
        return params

    def param_mode(self, param, params):
        if param.kind == "allocator" or param.type_name == "VkAllocationCallbacks":
            return "null"
        is_length = False
        for other in params:
            for part in (other.len_expr or "").split(","):
                part = part.strip()
                if not part or part == "null-terminated" or "->" in part:
                    continue
                base = part.split("/")[0].strip()
                if base == param.raw:
                    is_length = True
        is_out = param.pointer > 0 and not param.const
        if is_length and is_out:
            return "inout"
        if not is_out:
            return "full"
        if param.kind in ("handle_ptr", "handle_array", "struct_ptr", "struct_array", "struct_value"):
            return "partial"
        return "invalid"

    def gen_command(self, cname):
        cmd = self.reg.commands.get(cname)
        if cmd is None:
            self.die("missing command " + cname)
            return
        ctype = self.reg.resolve_const("VK_COMMAND_TYPE_%s_EXT" % cname)
        if ctype is None:
            self.die("missing command type " + cname)
            return
        params = self.command_params(cmd)
        for param in params:
            if param.elem and param.elem.startswith("Vk") and param.kind in ("struct_ptr", "struct_array", "struct_value", "union_arm"):
                self.depend(param.elem, set())
        ident = "encode_" + snake(cname)
        args = ["cs: @&Cs"]
        for param in params:
            mode = self.param_mode(param, params)
            if mode == "null":
                continue
            self.add_param_args(param, mode, args)
        self.emit("# Encode `%s` (command type %d)." % (cname, ctype))
        self.emit("pub fn %s(%s)" % (ident, ", ".join(args)))
        self.emit("    cs.write_u32(%d)" % ctype)
        self.emit("    cs.write_u32(0)")
        for param in params:
            self.gen_command_encode_param(param, params)
        self.emit("")
        dident = "decode_" + snake(cname)
        result = "Decoded" + snake(cname)
        self.decoded_commands.append((cname, result, params, ctype))
        self.emit("# Decode `%s`. None when the type disagrees or the buffer ends early." % cname)
        self.emit("pub fn %s(dec: @&Dec) -> Option<%s>" % (dident, result))
        self.emit("    let got_type: u32 = dec.read_u32()")
        self.emit("    let got_flags: u32 = dec.read_u32()")
        self.emit("    if got_type != %d" % ctype)
        self.emit("        dec.mark_bad()")
        self.emit("        return None")
        self.emit("    var decoded: %s = empty_%s()" % (result, result))
        self.emit("    decoded.cmd_flags = got_flags")
        for param in params:
            self.gen_command_decode_param(param, params)
        self.emit("    if not dec.alive()")
        self.emit("        return None")
        self.emit("    Some(decoded)")
        self.emit("")

    def add_param_args(self, param, mode, args):
        if mode == "invalid" and param.kind in ("u32_array", "u64_array", "bytes", "string_array", "blob"):
            args.append("n_%s: i64" % param.ident)
            return
        if mode == "invalid" and param.kind in ("scalar_ptr", "void_ptr"):
            args.append("has_%s: bool" % param.ident)
            return
        if mode == "partial" and param.kind == "struct_ptr":
            args.append("has_%s: bool" % param.ident)
            args.append("%s: @%s" % (param.ident, self.type_ident(param.elem)))
            self.needs_partial.add(param.elem)
            return
        if mode == "partial" and param.kind == "struct_array":
            args.append("n_%s: i64" % param.ident)
            self.needs_partial.add(param.elem)
            return
        if mode in ("partial", "full") and param.kind == "handle_ptr":
            args.append("has_%s: bool" % param.ident)
            args.append("%s: u64" % param.ident)
            return
        if param.kind == "handle_array":
            args.append("%s: [u64]" % param.ident)
            return
        if param.kind in ("struct_ptr", "struct_value"):
            if param.optional or param.kind == "struct_ptr":
                args.append("has_%s: bool" % param.ident)
            args.append("%s: @%s" % (param.ident, self.type_ident(param.elem)))
            return
        if param.kind == "struct_array":
            args.append("%s: [%s]" % (param.ident, self.type_ident(param.elem)))
            return
        if param.kind == "u32_array":
            args.append("%s: [u32]" % param.ident)
            return
        if param.kind in ("u64_array",):
            args.append("%s: [u64]" % param.ident)
            return
        if param.kind in ("bytes", "string", "blob"):
            args.append("%s: [u8]" % param.ident)
            return
        if param.kind == "string_array":
            args.append("%s: [Span<u8>]" % param.ident)
            return
        if param.kind == "handle":
            args.append("%s: u64" % param.ident)
            return
        if param.kind == "scalar":
            if param.width == 8 or param.elem in ("u64", "i64"):
                args.append("%s: u64" % param.ident)
            elif param.elem == "i32":
                args.append("%s: i32" % param.ident)
            else:
                args.append("%s: u32" % param.ident)
            return
        if param.kind == "scalar_ptr":
            args.append("has_%s: bool" % param.ident)
            if mode != "invalid":
                args.append("%s: u32" % param.ident)
            return
        self.die("param %s kind %s" % (param.raw, param.kind))

    def gen_command_encode_param(self, param, params):
        mode = self.param_mode(param, params)
        if mode == "null":
            self.emit("    cs.write_u32(0)")
            return
        if mode == "invalid" and param.kind in ("scalar_ptr", "void_ptr"):
            self.emit("    cs.write_u32(if has_%s then 1 else 0)" % param.ident)
            return
        if mode == "invalid" and param.kind in ("u32_array", "u64_array", "bytes", "string_array", "blob"):
            self.emit("    if not write_count(cs, n_%s)" % param.ident)
            self.emit("        return")
            return
        if mode == "partial" and param.kind == "struct_ptr":
            self.needs_partial.add(param.elem)
            self.emit("    cs.write_u32(if has_%s then 1 else 0)" % param.ident)
            self.emit("    if has_%s" % param.ident)
            self.emit("        encode_%s_partial(cs, %s)" % (self.type_ident(param.elem), param.ident))
            return
        if mode == "partial" and param.kind == "struct_array":
            self.needs_partial.add(param.elem)
            self.emit("    if not write_count(cs, n_%s)" % param.ident)
            self.emit("        return")
            self.emit("    let blank_%s: %s = empty_%s()" % (param.ident, self.type_ident(param.elem), self.type_ident(param.elem)))
            self.emit("    for i_%s in 0..n_%s" % (param.ident, param.ident))
            self.emit("        encode_%s_partial(cs, @blank_%s)" % (self.type_ident(param.elem), param.ident))
            return
        if param.kind == "handle_ptr":
            self.emit("    cs.write_u32(if has_%s then 1 else 0)" % param.ident)
            self.emit("    if has_%s" % param.ident)
            self.emit("        cs.write_u64(%s)" % param.ident)
            return
        if param.kind == "struct_ptr":
            self.emit("    cs.write_u32(if has_%s then 1 else 0)" % param.ident)
            self.emit("    if has_%s" % param.ident)
            self.emit("        encode_%s(cs, %s)" % (self.type_ident(param.elem), param.ident))
            return
        if param.kind == "struct_value":
            self.emit("    encode_%s(cs, %s)" % (self.type_ident(param.elem), param.ident))
            return
        if param.kind == "struct_array":
            self.emit("    if not write_count(cs, %s.len())" % param.ident)
            self.emit("        return")
            self.emit("    for i_%s in 0..%s.len()" % (param.ident, param.ident))
            self.emit("        let elem_%s: %s = %s.get(i_%s)" % (param.ident, self.type_ident(param.elem), param.ident, param.ident))
            self.emit("        encode_%s(cs, @elem_%s)" % (self.type_ident(param.elem), param.ident))
            return
        if param.kind == "u32_array":
            self.emit("    if not write_count(cs, %s.len())" % param.ident)
            self.emit("        return")
            self.emit("    cs.write_raw(%s.as_bytes())" % param.ident)
            return
        if param.kind in ("u64_array", "handle_array"):
            self.emit("    if not write_count(cs, %s.len())" % param.ident)
            self.emit("        return")
            self.emit("    cs.write_raw(%s.as_bytes())" % param.ident)
            return
        if param.kind in ("bytes", "blob"):
            self.emit("    if not write_count(cs, %s.len())" % param.ident)
            self.emit("        return")
            self.emit("    cs.write_raw(%s)" % param.ident)
            return
        if param.kind == "string":
            self.emit("    cs.write_string(%s)" % param.ident)
            return
        if param.kind == "string_array":
            self.emit("    if not write_count(cs, %s.len())" % param.ident)
            self.emit("        return")
            self.emit("    for i_%s in 0..%s.len()" % (param.ident, param.ident))
            self.emit("        cs.write_string(%s.get(i_%s))" % (param.ident, param.ident))
            return
        if param.kind == "handle":
            self.emit("    cs.write_u64(%s)" % param.ident)
            return
        if param.kind == "scalar":
            if param.width == 8 or param.elem in ("u64", "i64"):
                self.emit("    cs.write_u64(%s)" % param.ident)
            elif param.elem == "i32":
                self.emit("    cs.write_u32(%s as u32)" % param.ident)
            else:
                self.emit("    cs.write_u32(%s)" % param.ident)
            return
        if param.kind == "scalar_ptr":
            self.emit("    cs.write_u32(if has_%s then 1 else 0)" % param.ident)
            if mode != "invalid":
                self.emit("    if has_%s" % param.ident)
                self.emit("        cs.write_u32(%s)" % param.ident)
            return
        self.die("encode param " + param.raw)

    def gen_command_decode_param(self, param, params):
        mode = self.param_mode(param, params)
        if mode == "null":
            self.emit("    if dec.read_u32() != 0")
            self.emit("        dec.mark_bad()")
            self.emit("        return None")
            return
        if mode == "invalid" and param.kind in ("scalar_ptr", "void_ptr"):
            self.emit("    decoded.has_%s = dec.read_u32() != 0" % param.ident)
            return
        if mode == "invalid" and param.kind in ("u32_array", "u64_array", "bytes", "string_array", "blob"):
            self.emit("    decoded.n_%s = read_count(dec, MAX_ARRAY)" % param.ident)
            return
        if param.kind == "struct_ptr" and mode == "partial":
            self.emit("    decoded.has_%s = dec.read_u32() != 0" % param.ident)
            self.emit("    if decoded.has_%s" % param.ident)
            self.emit("        if not consume_%s_partial(dec)" % self.type_ident(param.elem))
            self.emit("            return None")
            return
        if param.kind == "struct_array" and mode == "partial":
            self.emit("    let n_%s: i64 = read_count(dec, MAX_ARRAY)" % param.ident)
            self.emit("    decoded.n_%s = n_%s" % (param.ident, param.ident))
            self.emit("    for j_%s in 0..n_%s" % (param.ident, param.ident))
            self.emit("        if not consume_%s_partial(dec)" % self.type_ident(param.elem))
            self.emit("            return None")
            return
        if param.kind == "handle_ptr":
            self.emit("    decoded.has_%s = dec.read_u32() != 0" % param.ident)
            self.emit("    if decoded.has_%s" % param.ident)
            self.emit("        decoded.%s = dec.read_u64()" % param.ident)
            return
        if param.kind == "struct_ptr":
            self.emit("    let has_%s: u32 = dec.read_u32()" % param.ident)
            self.emit("    decoded.has_%s = has_%s != 0" % (param.ident, param.ident))
            self.emit("    if decoded.has_%s" % param.ident)
            self.emit("        match decode_%s(dec)" % self.type_ident(param.elem))
            self.emit("            Some(_) => pass")
            self.emit("            None => return None")
            return
        if param.kind == "struct_value":
            self.emit("    match decode_%s(dec)" % self.type_ident(param.elem))
            self.emit("        Some(_) => pass")
            self.emit("        None => return None")
            return
        if param.kind == "struct_array":
            self.emit("    let n_%s: i64 = read_count(dec, MAX_ARRAY)" % param.ident)
            self.emit("    decoded.n_%s = n_%s" % (param.ident, param.ident))
            self.emit("    for j_%s in 0..n_%s" % (param.ident, param.ident))
            self.emit("        match decode_%s(dec)" % self.type_ident(param.elem))
            self.emit("            Some(_) => pass")
            self.emit("            None => return None")
            return
        if param.kind in ("u32_array", "u64_array", "handle_array"):
            mult = 8 if param.kind != "u32_array" else 4
            self.emit("    let n_%s: i64 = read_count(dec, MAX_ARRAY)" % param.ident)
            self.emit("    decoded.n_%s = n_%s" % (param.ident, param.ident))
            self.emit("    if not dec.skip(n_%s * %d)" % (param.ident, mult))
            self.emit("        return None")
            return
        if param.kind in ("bytes", "blob", "string"):
            if param.kind == "string":
                self.emit("    if not dec.consume_string()")
                self.emit("        return None")
            else:
                self.emit("    let n_%s: i64 = read_count(dec, MAX_ARRAY)" % param.ident)
                self.emit("    decoded.n_%s = n_%s" % (param.ident, param.ident))
                self.emit("    if not dec.consume_bytes(n_%s)" % param.ident)
                self.emit("        return None")
            return
        if param.kind == "string_array":
            self.emit("    let n_%s: i64 = read_count(dec, MAX_ARRAY)" % param.ident)
            self.emit("    decoded.n_%s = n_%s" % (param.ident, param.ident))
            self.emit("    for j_%s in 0..n_%s" % (param.ident, param.ident))
            self.emit("        if not dec.consume_string()")
            self.emit("            return None")
            return
        if param.kind == "handle":
            self.emit("    decoded.%s = dec.read_u64()" % param.ident)
            return
        if param.kind == "scalar":
            if param.width == 8 or param.elem in ("u64", "i64"):
                self.emit("    decoded.%s = dec.read_u64()" % param.ident)
            elif param.elem == "i32":
                self.emit("    decoded.%s = dec.read_u32() as i32" % param.ident)
            else:
                self.emit("    decoded.%s = dec.read_u32()" % param.ident)
            return
        if param.kind == "scalar_ptr":
            self.emit("    decoded.has_%s = dec.read_u32() != 0" % param.ident)
            if mode != "invalid":
                self.emit("    if decoded.has_%s" % param.ident)
                self.emit("        decoded.%s = dec.read_u32()" % param.ident)
            return
        self.die("decode param " + param.raw)

    def decoded_fields(self, params):
        fields = [("cmd_flags", "u32")]
        for param in params:
            mode = self.param_mode(param, params)
            if mode == "null":
                continue
            if param.kind in ("struct_ptr", "struct_value") and mode == "full":
                fields.append(("has_" + param.ident, "bool"))
                continue
            if param.kind == "struct_ptr" and mode == "partial":
                fields.append(("has_" + param.ident, "bool"))
                continue
            if param.kind in ("struct_array", "u32_array", "u64_array", "handle_array", "bytes", "blob", "string_array"):
                fields.append(("n_" + param.ident, "i64"))
                continue
            if param.kind == "string":
                continue
            if param.kind in ("scalar_ptr", "void_ptr"):
                fields.append(("has_" + param.ident, "bool"))
                if mode != "invalid" and param.kind == "scalar_ptr":
                    fields.append((param.ident, "u32"))
                continue
            if param.kind == "handle_ptr":
                fields.append(("has_" + param.ident, "bool"))
                fields.append((param.ident, "u64"))
                continue
            if param.kind == "handle":
                fields.append((param.ident, "u64"))
                continue
            if param.kind == "scalar":
                if param.width == 8 or param.elem in ("u64", "i64"):
                    fields.append((param.ident, "u64"))
                elif param.elem == "i32":
                    fields.append((param.ident, "i32"))
                else:
                    fields.append((param.ident, "u32"))
        # unique
        seen = set()
        out = []
        for name, ritz in fields:
            if name in seen:
                continue
            seen.add(name)
            out.append((name, ritz))
        return out

    def gen_partial_consume(self, name):
        ident = self.type_ident(name)
        self.emit("fn consume_%s_partial(dec: @&Dec) -> bool" % ident)
        self.emit("    if not dec.alive()")
        self.emit("        return false")
        # Mirror partial encode: sType and pNext are still on the wire for a
        # present struct. Out structs are encoded partial AFTER the presence
        # word, and partial encode of a chain struct still writes sType and
        # pNext because gen_encode_fields does that before skipping scalars.
        if self.stype_of(name):
            stype = self.stype_of(name)
            const = "STYPE_" + stype.replace("VK_STRUCTURE_TYPE_", "")
            self.emit("    if dec.read_u32() != %s or dec.read_u32() != 0" % const)
            self.emit("        dec.mark_bad()")
            self.emit("        return false")
        fields = self.struct_fields(name)
        lengths = self.length_names(fields)
        for field in fields:
            if field.kind in ("sType", "pNext", "allocator"):
                continue
            if field.kind == "scalar" and field.raw not in lengths:
                continue
            if field.kind in ("u32_array", "u64_array", "bytes", "string", "string_array") and field.raw not in lengths:
                self.emit("    let _n_%s: i64 = read_count(dec, MAX_ARRAY)" % field.ident)
                continue
            if field.kind == "handle":
                self.emit("    let _h_%s: u64 = dec.read_u64()" % field.ident)
                continue
            if field.kind in ("struct_value", "struct_ptr"):
                if field.kind == "struct_ptr":
                    self.emit("    if dec.read_u32() != 0")
                    self.emit("        if not consume_%s_partial(dec)" % self.type_ident(field.elem))
                    self.emit("            return false")
                else:
                    self.emit("    if not consume_%s_partial(dec)" % self.type_ident(field.elem))
                    self.emit("        return false")
                continue
            if field.kind == "struct_array":
                self.emit("    let n_%s: i64 = read_count(dec, MAX_ARRAY)" % field.ident)
                self.emit("    for j_%s in 0..n_%s" % (field.ident, field.ident))
                self.emit("        if not consume_%s_partial(dec)" % self.type_ident(field.elem))
                self.emit("            return false")
                continue
            if field.kind in ("handle_ptr", "handle_array"):
                if field.kind == "handle_ptr":
                    self.emit("    if dec.read_u32() != 0")
                    self.emit("        let _id_%s: u64 = dec.read_u64()" % field.ident)
                else:
                    self.emit("    let n_%s: i64 = read_count(dec, MAX_ARRAY)" % field.ident)
                    self.emit("    if not dec.skip(n_%s * 8)" % field.ident)
                    self.emit("        return false")
                continue
            if field.kind == "scalar" and field.raw in lengths:
                if field.width == 8:
                    self.emit("    let _len_%s: u64 = dec.read_u64()" % field.ident)
                else:
                    self.emit("    let _len_%s: u32 = dec.read_u32()" % field.ident)
                continue
        self.emit("    dec.alive()")
        self.emit("")

    def preamble(self):
        self.emit("# venus_cs: encode and decode the Venus commands a triangle needs.")
        self.emit("#")
        self.emit("# Generated by tools/gen_venus.py from vk.xml, VK_MESA_venus_protocol.xml")
        self.emit("# and VK_EXT_command_serialization.xml. A command is a type word, a")
        self.emit("# flags word, then its arguments. Handles are guest-chosen ids. A")
        self.emit("# pointer is a presence word, an array is a count then its elements,")
        self.emit("# and a struct that has an sType writes that constant and a null pNext.")
        self.emit("# Floats travel as their IEEE-754 bits. The buffer is zeroed first, so")
        self.emit("# a short value in a 4-byte slot matches Mesa's memcpy into zeroed padding.")
        self.emit("import ritzlib.endian {")
        self.emit("    endian_read_u32_le, endian_read_u64_le,")
        self.emit("    endian_write_u32_le, endian_write_u64_le,")
        self.emit("}")
        self.emit("import ritzlib.option { Option }")
        self.emit("import ritzlib.span { Span, span_empty }")
        self.emit("")
        self.emit("const MAX_ARRAY: i64 = %d" % MAX_ARRAY)
        self.emit("")
        stypes = {}
        for name in self.order:
            stype = self.stype_of(name)
            if stype:
                value = self.reg.resolve_const(stype)
                if value is not None:
                    stypes[stype] = value
        for stype in sorted(stypes):
            const = "STYPE_" + stype.replace("VK_STRUCTURE_TYPE_", "")
            self.emit("pub const %s: u32 = %d" % (const, stypes[stype] & 0xFFFFFFFF))
        self.emit("")
        self.emit("# The cursor commands are written through. `new` zeroes `buf`.")
        self.emit("pub struct Cs")
        self.emit("    buf: Span<u8>")
        self.emit("    at: i64")
        self.emit("    ok: bool")
        self.emit("")
        self.emit("impl Cs")
        self.emit("    # A writer over `buf`, which is cleared.")
        self.emit("    pub fn new(buf: [u8]) -> Cs")
        self.emit("        buf.zero()")
        self.emit("        Cs { buf: buf, at: 0, ok: true }")
        self.emit("")
        self.emit("    # Bytes accepted so far.")
        self.emit("    pub fn written(self: @Cs) -> i64")
        self.emit("        self.at")
        self.emit("")
        self.emit("    # True once a write did not fit or a count was refused.")
        self.emit("    pub fn failed(self: @Cs) -> bool")
        self.emit("        not self.ok")
        self.emit("")
        self.emit("    pub fn mark_bad(self: @&Cs)")
        self.emit("        self.ok = false")
        self.emit("")
        self.emit("    fn fit(self: @&Cs, n: i64) -> bool")
        self.emit("        if not self.ok or n < 0 or self.at > self.buf.len() or n > self.buf.len() - self.at")
        self.emit("            self.ok = false")
        self.emit("            return false")
        self.emit("        true")
        self.emit("")
        self.emit("    # Four little-endian bytes.")
        self.emit("    pub fn write_u32(self: @&Cs, v: u32)")
        self.emit("        if not self.fit(4)")
        self.emit("            return")
        self.emit("        endian_write_u32_le(self.buf, self.at, v)")
        self.emit("        self.at += 4")
        self.emit("")
        self.emit("    # Eight little-endian bytes.")
        self.emit("    pub fn write_u64(self: @&Cs, v: u64)")
        self.emit("        if not self.fit(8)")
        self.emit("            return")
        self.emit("        endian_write_u64_le(self.buf, self.at, v)")
        self.emit("        self.at += 8")
        self.emit("")
        self.emit("    # `data`, then zeroes up to a multiple of four.")
        self.emit("    pub fn write_raw(self: @&Cs, data: [u8])")
        self.emit("        let n: i64 = data.len()")
        self.emit("        if n > MAX_ARRAY")
        self.emit("            self.ok = false")
        self.emit("            return")
        self.emit("        let padded: i64 = (n + 3) & ~3")
        self.emit("        if not self.fit(padded)")
        self.emit("            return")
        self.emit("        if n > 0")
        self.emit("            self.buf.slice(self.at, self.at + n).copy_from(data)")
        self.emit("        self.at += padded")
        self.emit("")
        self.emit("    # A C string: a null pointer when `text` is empty, otherwise")
        self.emit("    # the bytes, a NUL, and padding to four.")
        self.emit("    pub fn write_string(self: @&Cs, text: [u8])")
        self.emit("        if text.len() == 0")
        self.emit("            self.write_u32(0)")
        self.emit("            return")
        self.emit("        let n: i64 = text.len() + 1")
        self.emit("        if not write_count(self, n)")
        self.emit("            return")
        self.emit("        let padded: i64 = (n + 3) & ~3")
        self.emit("        if not self.fit(padded)")
        self.emit("            return")
        self.emit("        self.buf.slice(self.at, self.at + text.len()).copy_from(text)")
        self.emit("        self.at += padded")
        self.emit("")
        self.emit("# The cursor commands are read through.")
        self.emit("pub struct Dec")
        self.emit("    buf: Span<u8>")
        self.emit("    at: i64")
        self.emit("    ok: bool")
        self.emit("")
        self.emit("impl Dec")
        self.emit("    # A reader over `buf`.")
        self.emit("    pub fn new(buf: [u8]) -> Dec")
        self.emit("        Dec { buf: buf, at: 0, ok: true }")
        self.emit("")
        self.emit("    # Bytes consumed so far.")
        self.emit("    pub fn read_at(self: @Dec) -> i64")
        self.emit("        self.at")
        self.emit("")
        self.emit("    # True while every read has fitted.")
        self.emit("    pub fn alive(self: @Dec) -> bool")
        self.emit("        self.ok")
        self.emit("")
        self.emit("    pub fn mark_bad(self: @&Dec)")
        self.emit("        self.ok = false")
        self.emit("")
        self.emit("    fn fit(self: @&Dec, n: i64) -> bool")
        self.emit("        if not self.ok or n < 0 or self.at > self.buf.len() or n > self.buf.len() - self.at")
        self.emit("            self.ok = false")
        self.emit("            return false")
        self.emit("        true")
        self.emit("")
        self.emit("    # The next four bytes, or 0 once the reader has failed.")
        self.emit("    pub fn read_u32(self: @&Dec) -> u32")
        self.emit("        if not self.fit(4)")
        self.emit("            return 0")
        self.emit("        let v: u32 = endian_read_u32_le(self.buf, self.at)")
        self.emit("        self.at += 4")
        self.emit("        v")
        self.emit("")
        self.emit("    # The next eight bytes, or 0 once the reader has failed.")
        self.emit("    pub fn read_u64(self: @&Dec) -> u64")
        self.emit("        if not self.fit(8)")
        self.emit("            return 0")
        self.emit("        let v: u64 = endian_read_u64_le(self.buf, self.at)")
        self.emit("        self.at += 8")
        self.emit("        v")
        self.emit("")
        self.emit("    # Advance `n` bytes. False when they are not all there.")
        self.emit("    pub fn skip(self: @&Dec, n: i64) -> bool")
        self.emit("        if n < 0 or not self.fit(n)")
        self.emit("            return false")
        self.emit("        self.at += n")
        self.emit("        true")
        self.emit("")
        self.emit("    # A counted byte run, padded to four, consumed. False when it overruns.")
        self.emit("    pub fn consume_bytes(self: @&Dec, n: i64) -> bool")
        self.emit("        if n < 0 or n > MAX_ARRAY")
        self.emit("            self.ok = false")
        self.emit("            return false")
        self.emit("        let padded: i64 = (n + 3) & ~3")
        self.emit("        self.skip(padded)")
        self.emit("")
        self.emit("    # A counted C string, consumed. An empty count is a null pointer.")
        self.emit("    pub fn consume_string(self: @&Dec) -> bool")
        self.emit("        let n: i64 = read_count(self, MAX_ARRAY)")
        self.emit("        if not self.ok")
        self.emit("            return false")
        self.emit("        if n == 0")
        self.emit("            return true")
        self.emit("        self.consume_bytes(n)")
        self.emit("")
        self.emit("fn write_count(cs: @&Cs, n: i64) -> bool")
        self.emit("    if n < 0 or n > MAX_ARRAY")
        self.emit("        cs.mark_bad()")
        self.emit("        return false")
        self.emit("    cs.write_u32(n as u32)")
        self.emit("    cs.ok")
        self.emit("")
        self.emit("fn read_count(dec: @&Dec, limit: i64) -> i64")
        self.emit("    let n: i64 = dec.read_u32() as i64")
        self.emit("    if n < 0 or n > limit or n > MAX_ARRAY")
        self.emit("        dec.mark_bad()")
        self.emit("        return 0")
        self.emit("    n")
        self.emit("")

    def gen_decoded_structs(self):
        for cname, result, params, _ctype in self.decoded_commands:
            fields = self.decoded_fields(params)
            self.emit("# The scalars of `%s`. Arrays are consumed; their counts are kept." % cname)
            self.emit("pub struct %s" % result)
            for fname, ritz in fields:
                self.emit("    %s: %s" % (fname, ritz))
            self.emit("")
            self.emit("fn empty_%s() -> %s" % (result, result))
            self.emit("    %s {" % result)
            for fname, ritz in fields:
                zero = "false" if ritz == "bool" else "0"
                self.emit("        %s: %s," % (fname, zero))
            self.emit("    }")
            self.emit("")

    def run(self):
        self.decoded_commands = []
        for cname in COMMANDS:
            cmd = self.reg.commands.get(cname)
            if cmd is None:
                self.die("missing command " + cname)
                continue
            for param in self.command_params(cmd):
                if param.elem and param.elem.startswith("Vk") and param.kind in ("struct_ptr", "struct_array", "struct_value", "union_arm"):
                    self.depend(param.elem, set())
        self.preamble()
        for name in self.order:
            self.gen_struct(name)
        for name in self.order:
            self.gen_encode_fn(name, False)
            self.gen_decode_fn(name)
        for cname in COMMANDS:
            self.gen_command(cname)
        # partials discovered while emitting commands; emit until stable
        seen = set()
        while True:
            pending = sorted(n for n in self.needs_partial if n not in seen)
            if not pending:
                break
            for name in pending:
                seen.add(name)
                if name not in self.order:
                    self.depend(name, set())
                self.gen_encode_fn(name, True)
                self.gen_partial_consume(name)
        # Decoded command structs go first in a second pass: they were
        # referenced by decode functions already emitted. Ritz allows a
        # struct to be used before its declaration inside one module, but
        # emit them anyway at the end so a reader finds them.
        self.gen_decoded_structs()
        if self.failed:
            return 1
        text = "\n".join(self.lines) + "\n"
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(text)
        self.log("wrote %s (%d lines, %d structs, %d commands)" % (OUT, len(self.lines), len(self.order), len(COMMANDS)))
        return 0


def load():
    reg = Registry()
    reg.add_tree(ET.parse(XML_DIR / "vk.xml").getroot())
    reg.add_tree(ET.parse(XML_DIR / "VK_MESA_venus_protocol.xml").getroot())
    reg.add_tree(ET.parse(XML_DIR / "VK_EXT_command_serialization.xml").getroot())
    return reg


def main():
    reg = load()
    gen = Gen(reg)
    code = gen.run()
    if code != 0:
        sys.exit(code)


if __name__ == "__main__":
    main()
