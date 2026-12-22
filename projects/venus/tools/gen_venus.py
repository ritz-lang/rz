#!/usr/bin/env python3
# gen_venus.py: read vk.xml, the Venus protocol XML and the command
# serialisation XML, and write src/venus_cs.ritz: an encoder for each of
# COMMANDS, and a decoder for each reply that carries more than a VkResult.
# src/wire.ritz has the wire rules. `--check` only says whether the module
# is current.

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
XML_DIR = HERE / "registry"
OUT = HERE.parent / "src" / "venus_cs.ritz"

# What Prism, the ring and the samples send.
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
    "vkGetDeviceQueue2",
    "vkSetReplyCommandStreamMESA",
    # The rest of what DXVK's first frame needs (harland/docs/VENUS_FEATURES.md).
    # Descriptor update templates are not here: they never reach the host, the
    # driver unpacks one into vkUpdateDescriptorSets.
    "vkAllocateDescriptorSets",
    "vkCmdBeginQuery",
    "vkCmdBeginRenderPass2",
    "vkCmdBeginRendering",
    "vkCmdBindDescriptorSets",
    "vkCmdBindDescriptorSets2KHR",
    "vkCmdBindIndexBuffer",
    "vkCmdBindIndexBuffer2KHR",
    "vkCmdBindVertexBuffers2",
    "vkCmdBlitImage",
    "vkCmdBlitImage2",
    "vkCmdClearAttachments",
    "vkCmdClearColorImage",
    "vkCmdClearDepthStencilImage",
    "vkCmdCopyBuffer",
    "vkCmdCopyBuffer2",
    "vkCmdCopyBufferToImage",
    "vkCmdCopyBufferToImage2",
    "vkCmdCopyImage",
    "vkCmdCopyImage2",
    "vkCmdCopyImageToBuffer",
    "vkCmdCopyImageToBuffer2",
    "vkCmdCopyQueryPoolResults",
    "vkCmdDispatch",
    "vkCmdDispatchIndirect",
    "vkCmdDrawIndexed",
    "vkCmdDrawIndexedIndirect",
    "vkCmdDrawIndexedIndirectCount",
    "vkCmdDrawIndirect",
    "vkCmdDrawIndirectCount",
    "vkCmdEndQuery",
    "vkCmdEndRenderPass2",
    "vkCmdEndRendering",
    "vkCmdExecuteCommands",
    "vkCmdFillBuffer",
    "vkCmdNextSubpass",
    "vkCmdNextSubpass2",
    "vkCmdPipelineBarrier",
    "vkCmdPipelineBarrier2",
    "vkCmdPushConstants",
    "vkCmdPushConstants2KHR",
    "vkCmdPushDescriptorSet2KHR",
    "vkCmdResetEvent",
    "vkCmdResetEvent2",
    "vkCmdResetQueryPool",
    "vkCmdResolveImage",
    "vkCmdResolveImage2",
    "vkCmdSetBlendConstants",
    "vkCmdSetCullMode",
    "vkCmdSetDepthBias",
    "vkCmdSetDepthBiasEnable",
    "vkCmdSetDepthBounds",
    "vkCmdSetDepthBoundsTestEnable",
    "vkCmdSetDepthCompareOp",
    "vkCmdSetDepthTestEnable",
    "vkCmdSetDepthWriteEnable",
    "vkCmdSetEvent",
    "vkCmdSetEvent2",
    "vkCmdSetFrontFace",
    "vkCmdSetLineWidth",
    "vkCmdSetPrimitiveRestartEnable",
    "vkCmdSetPrimitiveTopology",
    "vkCmdSetRasterizerDiscardEnable",
    "vkCmdSetScissor",
    "vkCmdSetScissorWithCount",
    "vkCmdSetStencilCompareMask",
    "vkCmdSetStencilOp",
    "vkCmdSetStencilReference",
    "vkCmdSetStencilTestEnable",
    "vkCmdSetStencilWriteMask",
    "vkCmdSetViewport",
    "vkCmdSetViewportWithCount",
    "vkCmdUpdateBuffer",
    "vkCmdWaitEvents",
    "vkCmdWaitEvents2",
    "vkCmdWriteTimestamp",
    "vkCmdWriteTimestamp2",
    "vkCreateBufferView",
    "vkCreateComputePipelines",
    "vkCreateDescriptorPool",
    "vkCreateDescriptorSetLayout",
    "vkCreateEvent",
    "vkCreatePipelineCache",
    "vkCreateQueryPool",
    "vkCreateRenderPass2",
    "vkCreateSampler",
    "vkCreateSemaphore",
    "vkDestroyBufferView",
    "vkDestroyDescriptorPool",
    "vkDestroyDescriptorSetLayout",
    "vkDestroyEvent",
    "vkDestroyInstance",
    "vkDestroyPipelineCache",
    "vkDestroyQueryPool",
    "vkDestroySampler",
    "vkDestroySemaphore",
    "vkDeviceWaitIdle",
    "vkEnumerateDeviceExtensionProperties",
    "vkEnumerateInstanceExtensionProperties",
    "vkEnumerateInstanceLayerProperties",
    "vkFlushMappedMemoryRanges",
    "vkFreeDescriptorSets",
    "vkGetBufferDeviceAddress",
    "vkGetBufferMemoryRequirements",
    "vkGetBufferMemoryRequirements2",
    "vkGetDeviceBufferMemoryRequirements",
    "vkGetDeviceImageMemoryRequirements",
    "vkGetDeviceImageSubresourceLayoutKHR",
    "vkGetDeviceMemoryCommitment",
    "vkGetEventStatus",
    "vkGetFenceStatus",
    "vkGetImageMemoryRequirements",
    "vkGetImageMemoryRequirements2",
    "vkGetImageSparseMemoryRequirements",
    "vkGetImageSparseMemoryRequirements2",
    "vkGetImageSubresourceLayout",
    "vkGetImageSubresourceLayout2KHR",
    "vkGetPhysicalDeviceExternalSemaphoreProperties",
    "vkGetPhysicalDeviceFeatures2",
    "vkGetPhysicalDeviceFormatProperties",
    "vkGetPhysicalDeviceFormatProperties2",
    "vkGetPhysicalDeviceImageFormatProperties",
    "vkGetPhysicalDeviceImageFormatProperties2",
    "vkGetPhysicalDeviceMemoryProperties2",
    "vkGetPhysicalDeviceProperties",
    "vkGetPhysicalDeviceProperties2",
    "vkGetPhysicalDeviceQueueFamilyProperties2",
    "vkGetPhysicalDeviceSparseImageFormatProperties",
    "vkGetPhysicalDeviceSparseImageFormatProperties2",
    "vkGetPipelineCacheData",
    "vkGetQueryPoolResults",
    "vkGetRenderAreaGranularity",
    "vkGetRenderingAreaGranularityKHR",
    "vkGetSemaphoreCounterValue",
    "vkInvalidateMappedMemoryRanges",
    "vkMergePipelineCaches",
    "vkQueueBindSparse",
    "vkQueueSubmit2",
    "vkQueueWaitIdle",
    "vkResetCommandBuffer",
    "vkResetCommandPool",
    "vkResetDescriptorPool",
    "vkResetEvent",
    "vkResetFences",
    "vkResetQueryPool",
    "vkSetEvent",
    "vkSignalSemaphore",
    "vkUpdateDescriptorSets",
    "vkWaitSemaphores",
]

# Structs a caller chains onto another's pNext and only sends.
CHAIN = [
    "VkDeviceQueueTimelineInfoMESA",
    "VkPipelineRenderingCreateInfo",
    "VkSemaphoreTypeCreateInfo",
    "VkTimelineSemaphoreSubmitInfo",
    "VkMemoryDedicatedAllocateInfo",
    "VkMemoryAllocateFlagsInfo",
    "VkDescriptorSetLayoutBindingFlagsCreateInfo",
    "VkImageFormatListCreateInfo",
    "VkImageViewUsageCreateInfo",
    "VkPipelineRasterizationDepthClipStateCreateInfoEXT",
]

# Structs a query chains for the host to fill in. The feature ones are also
# sent back in vkCreateDevice's chain.
QUERY_CHAIN = [
    "VkPhysicalDeviceVulkan11Features",
    "VkPhysicalDeviceVulkan12Features",
    "VkPhysicalDeviceVulkan13Features",
    "VkPhysicalDeviceVulkan11Properties",
    "VkPhysicalDeviceVulkan12Properties",
    "VkPhysicalDeviceVulkan13Properties",
    "VkPhysicalDeviceRobustness2FeaturesEXT",
    "VkPhysicalDeviceRobustness2PropertiesEXT",
    "VkPhysicalDeviceDepthClipEnableFeaturesEXT",
    "VkPhysicalDeviceMaintenance5FeaturesKHR",
    "VkPhysicalDeviceMaintenance6FeaturesKHR",
    "VkMemoryDedicatedRequirements",
]

# The members of each union the wire can carry, by index.
UNION_ARMS = {
    "VkClearColorValue": [2],
    "VkClearValue": [0, 1],
}

KEYWORDS = {
    "type", "fn", "let", "var", "if", "else", "match", "for", "while",
    "loop", "return", "struct", "enum", "impl", "pub", "import", "const",
    "true", "false", "self", "as", "in", "mod", "trait", "box", "null",
    "pass", "and", "or", "not", "where", "break", "continue",
}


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


# The longest line written.
LINE = 100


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
        for feature in root.iter("feature"):
            for enum in feature.iter("enum"):
                self.add_enum(enum, enum.get("extends"), ext_number)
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
        self.param = False


class Gen:
    def __init__(self, reg):
        self.reg = reg
        self.structs = {}
        self.lines = []
        self.failed = False
        self.command = ""
        self.command_types = []
        self.stypes = {}
        self.structs_used = set()
        self.partials = set()
        self.decoders = set()

    def log(self, msg):
        print(msg, file=sys.stderr)

    def die(self, msg):
        self.log("error: %s: %s" % (self.command, msg))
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
            if name not in UNION_ARMS:
                self.die("no union members chosen for " + name)
            self.structs[name] = []
            return []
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

    def emit(self, line=""):
        self.lines.append(line)

    def emit_fn(self, head, args, result=""):
        """A function's first line, its parameters wrapped at LINE columns."""
        line = "pub fn %s(" % head
        for i, arg in enumerate(args):
            piece = arg + (", " if i + 1 < len(args) else ")" + result)
            if len(line) + len(piece.rstrip()) > LINE:
                self.emit(line.rstrip())
                line = "        "
            line += piece
        self.emit(line)

    def type_ident(self, vk_name):
        return snake(vk_name[2:] if vk_name.startswith("Vk") else vk_name)

    def stype_of(self, name):
        for member in self.reg.types[name][1].findall("member"):
            if child_text(member, "name") == "sType":
                return member.get("values")
        return None

    def stype_const(self, name):
        stype = self.stype_of(name)
        if self.reg.resolve_const(stype) is None:
            self.die("no sType value " + stype)
        self.stypes[stype] = self.reg.resolve_const(stype)
        return "STYPE_" + stype.replace("VK_STRUCTURE_TYPE_", "")

    def static_len(self, field):
        """A fixed array's length, or None for a counted one."""
        total = 1
        for size in field.sizes:
            got = size if isinstance(size, int) else self.reg.resolve_const(size)
            if not got:
                self.die("bad array bound on %s" % field.raw)
                got = 1
            total *= got
        return total if field.sizes else None

    def scalar_type(self, field):
        if field.elem == "i32":
            return "i32"
        return "u64" if field.width == 8 else "u32"

    def elem_type(self, field):
        """The Ritz type of one element of an array field."""
        if field.kind == "struct_array":
            return self.type_ident(field.elem)
        if field.kind in ("handle_array", "u64_array"):
            return "u64"
        if field.kind == "string_array":
            return "Span<u8>"
        return "u32" if field.kind == "u32_array" else "u8"

    def is_array(self, field):
        return field.kind in ("struct_array", "handle_array", "u64_array", "u32_array", "bytes", "blob", "string_array")

    def field_type(self, field):
        if self.is_array(field):
            n = self.static_len(field)
            return "[%d]%s" % (n, self.elem_type(field)) if n else "Span<%s>" % self.elem_type(field)
        if field.kind == "string":
            return "Span<u8>"
        if field.kind in ("struct_ptr", "struct_value"):
            return self.type_ident(field.elem)
        if field.kind in ("handle", "handle_ptr"):
            return "u64"
        return self.scalar_type(field)

    def has_flag(self, field):
        """Whether the caller says if the pointer is null."""
        return field.kind in ("struct_ptr", "handle_ptr") and field.optional

    # Structs.

    def use(self, name):
        """Emit `name` and what it holds."""
        if name in self.structs_used:
            return
        self.structs_used.add(name)
        for field in self.struct_fields(name):
            if field.elem.startswith("Vk"):
                self.use(field.elem)
        self.gen_encode(name)

    def gen_union(self, name):
        ident = self.type_ident(name)
        node = self.reg.types[name][1]
        members = node.findall("member")
        self.emit("# `%s`: the members the wire carries." % name)
        self.emit("pub enum %s" % ident)
        arms = []
        for tag in UNION_ARMS[name]:
            field = self.classify(members[tag])
            variant = field.raw[0].upper() + field.raw[1:]
            self.emit("    %s(%s)" % (variant, self.field_type(field)))
            arms.append((tag, variant, field))
        self.emit()
        self.emit("# Encode `%s`: the member's index, then the member." % name)
        self.emit_fn("encode_" + ident, ["cs: @&Cs", "val: @" + ident])
        self.emit("    match *val")
        for tag, variant, field in arms:
            self.emit("        %s(%s) =>" % (variant, field.ident))
            self.emit("            cs.write_u32(%d)" % tag)
            for line in self.encode_value(field, field.ident):
                self.emit("            " + line)
        self.emit()
        for _tag, _variant, field in arms:
            if field.elem.startswith("Vk"):
                self.use(field.elem)

    def gen_encode(self, name):
        if self.reg.types[name][0] == "union":
            self.gen_union(name)
            return
        ident = self.type_ident(name)
        chained = self.stype_of(name) is not None
        fields = [f for f in self.struct_fields(name) if f.kind not in ("sType", "pNext")]
        stored = [f for f in fields if f.kind != "allocator"]
        self.emit("# `%s`." % name)
        if chained:
            self.emit("# `next` is its encoded pNext chain, empty for none.")
        self.emit("pub struct %s" % ident)
        if chained:
            self.emit("    next: Span<u8>")
        for field in stored:
            if self.has_flag(field):
                self.emit("    has_%s: bool" % field.ident)
            self.emit("    %s: %s" % (field.ident, self.field_type(field)))
        self.emit()
        self.emit("# Encode `%s`." % name)
        self.emit_fn("encode_" + ident, ["cs: @&Cs", "val: @" + ident])
        if chained:
            self.emit("    cs.write_u32(%s)" % self.stype_const(name))
            self.emit("    cs.write_next(val.next)")
        for field in fields:
            for line in self.encode_value(field, "val." + field.ident, "val.has_" + field.ident):
                self.emit("    " + line)
        self.emit()

    def encode_value(self, field, val, has="", borrowed=False):
        """The lines that encode one struct field or full command argument.
        `borrowed` is a struct the function already holds by reference."""
        kind = field.kind
        at = "" if borrowed else "@"
        if kind == "allocator":
            return ["cs.write_present(false)"]
        if kind == "scalar":
            cast = " as u32" if self.scalar_type(field) == "i32" else ""
            return ["cs.write_u%d(%s%s)" % (64 if self.scalar_type(field) == "u64" else 32, val, cast)]
        if kind == "handle":
            return ["cs.write_u64(%s)" % val]
        if kind == "struct_value":
            return ["encode_%s(cs, %s%s)" % (self.type_ident(field.elem), at, val)]
        if kind in ("struct_ptr", "handle_ptr"):
            write = ("encode_%s(cs, %s%s)" % (self.type_ident(field.elem), at, val)
                     if kind == "struct_ptr" else "cs.write_u64(%s)" % val)
            if self.has_flag(field):
                return ["cs.write_present(%s)" % has, "if %s" % has, "    " + write]
            return ["cs.write_present(true)", write]
        if kind == "string":
            return ["cs.write_string(%s)" % val]
        if self.is_array(field):
            return self.encode_array(field, val)
        self.die("cannot encode %s kind %s" % (field.raw, kind))
        return []

    def encode_array(self, field, val):
        fixed = self.static_len(field)
        if fixed and field.pointer == 0 and "." not in val and field.kind != "struct_array" and field.param:
            # A C array parameter is a pointer: the caller's slice may have any length.
            lines = ["if %s.len() != %d" % (val, fixed), "    cs.mark_bad()"]
        else:
            lines = []
        i = "i_" + field.ident
        count = str(fixed) if fixed else "%s.len()" % val
        if field.kind == "struct_array":
            item = "%s[%s]" % (val, i)
            return lines + ["if not cs.write_count(%s)" % count, "    return",
                            "for %s in 0..%s" % (i, count),
                            "    encode_%s(cs, @%s)" % (self.type_ident(field.elem), item)]
        if field.kind == "string_array":
            return lines + ["if not cs.write_count(%s)" % count, "    return",
                            "for %s in 0..%s" % (i, count),
                            "    cs.write_string(%s[%s])" % (val, i)]
        span = val
        if fixed and not field.param:
            span = "all_" + field.ident
            lines.append("let %s: [%s] = @%s" % (span, self.elem_type(field), val))
        if field.kind in ("bytes", "blob"):
            return lines + ["cs.write_blob(%s)" % span]
        return lines + ["if not cs.write_count(%s)" % count, "    return",
                        "cs.write_raw(%s.as_bytes())" % span]

    # What a query sends for a struct the host fills in: no values, but the
    # sType, the chain and the length of each fixed array of structs.

    def need_partial(self, name):
        if name not in self.partials:
            self.partials.add(name)
            self.gen_partial(name)
        return "encode_%s_partial" % self.type_ident(name)

    def gen_partial(self, name):
        chained = self.stype_of(name) is not None
        body = []
        if chained:
            body += ["cs.write_u32(%s)" % self.stype_const(name), "cs.write_next(next)"]
        for field in self.struct_fields(name):
            if field.kind in ("sType", "pNext", "scalar", "handle", "u32_array", "u64_array", "bytes") and (
                    not self.is_array(field) or self.static_len(field)):
                continue
            if field.kind == "struct_value":
                if self.partial_writes(field.elem):
                    body.append("%s(cs%s)" % (self.need_partial(field.elem), self.no_chain(field.elem)))
            elif field.kind == "struct_array" and self.static_len(field):
                n = self.static_len(field)
                body += ["if not cs.write_count(%d)" % n, "    return"]
                if self.partial_writes(field.elem):
                    body += ["for i_%s in 0..%d" % (field.ident, n),
                             "    %s(cs%s)" % (self.need_partial(field.elem), self.no_chain(field.elem))]
            else:
                self.die("cannot query %s.%s kind %s" % (name, field.raw, field.kind))
        self.emit("# Encode `%s` for the host to fill in." % name)
        if chained:
            self.emit("# `next` is the chain to fill, encoded the same way.")
        self.emit_fn("encode_%s_partial" % self.type_ident(name), ["cs: @&Cs"] + (["next: [u8]"] if chained else []))
        for line in body:
            self.emit("    " + line)
        self.emit()

    def no_chain(self, name):
        return ", span_empty<u8>()" if self.stype_of(name) else ""

    def partial_writes(self, name):
        """Whether a query writes anything at all for `name`."""
        for field in self.struct_fields(name):
            if field.kind in ("sType", "struct_ptr") or field.kind == "struct_array":
                return True
            if field.kind == "struct_value" and self.partial_writes(field.elem):
                return True
        return False

    # Replies.

    def need_decode(self, name):
        if name not in self.decoders:
            self.decoders.add(name)
            self.use(name)
            self.gen_decode(name)
        return "decode_%s" % self.type_ident(name)

    def gen_decode(self, name):
        ident = self.type_ident(name)
        chained = self.stype_of(name) is not None
        out = []
        if chained:
            out += ["dec.expect_u32(%s)" % self.stype_const(name), "out.next = read_next(dec)"]
        for field in self.struct_fields(name):
            if field.kind in ("sType", "pNext"):
                continue
            out += self.decode_value(field, "out." + field.ident)
        self.emit("# Decode `%s`. Check `dec.alive()` before using it." % name)
        if chained:
            self.emit("# `next` is the chain's bytes, for its own decoder. It borrows the reply.")
        self.emit_fn("decode_" + ident, ["dec: @&Dec"], " -> " + ident)
        self.emit("    var out: %s = %s {}" % (ident, ident))
        for line in out:
            self.emit("    " + line)
        self.emit("    out")
        self.emit()

    def read_scalar(self, field):
        kind = self.scalar_type(field)
        return {"u64": "dec.read_u64()", "u32": "dec.read_u32()", "i32": "dec.read_u32() as i32"}[kind]

    def decode_value(self, field, dst):
        if field.kind == "scalar":
            return ["%s = %s" % (dst, self.read_scalar(field))]
        if field.kind == "handle":
            return ["%s = dec.read_u64()" % dst]
        if field.kind == "struct_value":
            return ["%s = %s(dec)" % (dst, self.need_decode(field.elem))]
        n = self.static_len(field) if self.is_array(field) else None
        if n and field.kind == "bytes":
            return ["dec.expect_count(%d)" % n,
                    "let all_%s: [u8] = @&%s" % (field.ident, dst),
                    "all_%s.copy_from(dec.read_raw(%d))" % (field.ident, n)]
        if n:
            read = (self.need_decode(field.elem) + "(dec)" if field.kind == "struct_array"
                    else "dec.read_u64()" if self.elem_type(field) == "u64" else "dec.read_u32()")
            return ["dec.expect_count(%d)" % n,
                    "for i_%s in 0..%d" % (field.ident, n),
                    "    %s[i_%s] = %s" % (dst, field.ident, read)]
        self.die("cannot decode %s kind %s" % (field.raw, field.kind))
        return []

    def gen_read_next(self):
        self.emit("# A reply struct's pNext: the chain's bytes, or empty when it is null. A")
        self.emit("# struct this module cannot decode fails the reader.")
        self.emit("fn read_next(dec: @&Dec) -> [u8]")
        self.emit("    let start: i64 = dec.read_at() + 8")
        self.emit("    if not dec.read_present() or not dec.enter_chain()")
        self.emit("        return span_empty<u8>()")
        self.emit("    match dec.peek_u32()")
        for name in QUERY_CHAIN:
            self.emit("        %s =>" % self.stype_const(name))
            self.emit("            let _skipped: %s = decode_%s(dec)" % (self.type_ident(name), self.type_ident(name)))
        self.emit("        _ => dec.mark_bad()")
        self.emit("    dec.leave_chain()")
        self.emit("    if not dec.alive()")
        self.emit("        return span_empty<u8>()")
        self.emit("    dec.since(start)")
        self.emit()

    # Commands.

    def command_params(self, cmd):
        params = []
        seen = set()
        for param in cmd.findall("param"):
            raw = child_text(param, "name")
            if not for_vulkan(param) or raw in seen:
                continue
            seen.add(raw)
            field = self.classify(param)
            field.param = True
            params.append(field)
        return params

    def param_mode(self, param, params):
        """How a parameter crosses: `null` is never sent, `full` is the
        caller's value, `count` is a length the host updates, `out` is filled
        by the host, and `create` is an object the guest names."""
        if param.kind == "allocator":
            return "null"
        if param.pointer == 0 or param.const:
            return "full"
        lengths = {part.split("/")[0].strip() for other in params for part in other.len_expr.split(",")}
        if param.raw in lengths:
            return "count"
        if param.kind in ("handle_ptr", "handle_array"):
            return "create"
        return "out"

    def command_arg(self, param, mode):
        """One parameter's declaration in the encoder's signature."""
        ident = param.ident
        if mode == "null":
            return []
        if mode == "count":
            return ["%s: %s" % (ident, self.scalar_type(param))]
        if mode == "out":
            if self.is_array(param):
                return ["n_%s: i64" % ident]
            if param.kind == "struct_ptr" and self.stype_of(param.elem):
                return ["%s_next: [u8]" % ident]
            return []
        if self.is_array(param):
            return ["%s: [%s]" % (ident, self.elem_type(param))]
        if param.kind == "string":
            return ["%s: [u8]" % ident]
        if param.kind in ("struct_ptr", "struct_value"):
            has = ["has_%s: bool" % ident] if self.has_flag(param) else []
            return has + ["%s: @%s" % (ident, self.type_ident(param.elem))]
        if param.kind in ("handle_ptr", "handle"):
            has = ["has_%s: bool" % ident] if self.has_flag(param) else []
            return has + ["%s: u64" % ident]
        if param.kind == "scalar":
            return ["%s: %s" % (ident, self.scalar_type(param))]
        self.die("param %s kind %s" % (param.raw, param.kind))
        return []

    def encode_arg(self, param, mode):
        if mode == "null":
            return ["cs.write_present(false)"]
        if mode == "count":
            return ["cs.write_present(true)"] + [
                "cs.write_u%d(%s)" % (64 if self.scalar_type(param) == "u64" else 32, param.ident)]
        if mode in ("full", "create"):
            return self.encode_value(param, param.ident, "has_" + param.ident, borrowed=True)
        if param.kind == "struct_ptr":
            if not self.partial_writes(param.elem):
                return ["cs.write_present(true)"]
            arg = ", %s_next" % param.ident if self.stype_of(param.elem) else ""
            return ["cs.write_present(true)", "%s(cs%s)" % (self.need_partial(param.elem), arg)]
        if param.kind == "struct_array":
            lines = ["if not cs.write_count(n_%s)" % param.ident, "    return"]
            if self.partial_writes(param.elem):
                lines += ["for i_%s in 0..n_%s" % (param.ident, param.ident),
                          "    %s(cs%s)" % (self.need_partial(param.elem), self.no_chain(param.elem))]
            return lines
        if self.is_array(param):
            return ["if not cs.write_count(n_%s)" % param.ident, "    return"]
        if param.kind in ("scalar_ptr", "void_ptr"):
            return ["cs.write_present(true)"]
        self.die("encode param %s kind %s" % (param.raw, param.kind))
        return []

    def gen_command(self, cname):
        cmd = self.reg.commands.get(cname)
        ctype = self.reg.resolve_const("VK_COMMAND_TYPE_%s_EXT" % cname)
        if cmd is None or ctype is None:
            self.die("missing command or command type " + cname)
            return
        self.command = cname
        const = "COMMAND_" + snake(cname[2:]).upper()
        self.command_types.append((const, ctype))
        params = [(p, self.param_mode(p, self.command_params(cmd))) for p in self.command_params(cmd)]
        for param, _mode in params:
            if param.elem.startswith("Vk"):
                self.use(param.elem)
        args = ["cs: @&Cs"] + [a for p, mode in params for a in self.command_arg(p, mode)]
        body = [line for p, mode in params for line in self.encode_arg(p, mode)]
        self.emit("# Encode `%s`." % cname)
        self.emit_fn("encode_" + snake(cname), args)
        self.emit("    cs.begin_command(%s)" % const)
        for line in body:
            self.emit("    " + line)
        self.emit()
        self.gen_reply(cname, const, child_text(cmd.find("proto"), "type"), params)

    def gen_reply(self, cname, const, returns, params):
        """A decoder for what the host sends back, when it sends more than a
        VkResult and the guest's own object ids."""
        listed = [(p, m) for p, m in params if m in ("count", "out") and p.kind != "void_ptr"
                  or m == "create" and cname.startswith("vkEnumerate")]
        value = returns if returns not in ("void", "VkResult") else None
        if not listed and value is None:
            return
        name = cname[2:] + "Reply"
        fields, body = [], ["dec.expect_u32(%s)" % const]
        if returns == "VkResult":
            fields.append("result: i32")
            body.append("out.result = dec.read_u32() as i32")
        elif value:
            _ritz, width = self.primitive(value)
            fields.append("value: u%d" % (width * 8))
            body.append("out.value = dec.read_u%d()" % (width * 8))
        for param, mode in listed:
            dst = "out." + param.ident
            if param.kind in ("bytes", "blob"):
                fields.append("%s: Span<u8>       # borrows the reply" % param.ident)
                body.append("%s = dec.read_blob()" % dst)
            elif self.is_array(param):
                elem = self.elem_type(param)
                if param.kind == "struct_array":
                    read, width = self.need_decode(param.elem) + "(@&dec)", 4
                else:
                    read, width = ("dec.read_u64()", 8) if elem == "u64" else ("dec.read_u32()", 4)
                fields.append("%s: Vec<%s>" % (param.ident, elem))
                body += ["%s = vec_new<%s>()" % (dst, elem),
                         "let n_%s: i64 = dec.read_count(%d)" % (param.ident, width),
                         "for _ in 0..n_%s" % param.ident,
                         "    if not dec.alive()",
                         "        return None",
                         "    %s.push(%s)" % (dst, read)]
            else:
                fields.append("%s: %s" % (param.ident, self.field_type(param)))
                body.append("dec.expect_present()")
                body.append("%s = %s" % (dst, self.need_decode(param.elem) + "(@&dec)"
                                         if param.kind == "struct_ptr" else self.read_scalar(param)))
        self.emit("# What the host answers `%s` with." % cname)
        self.emit("pub struct %s" % name)
        for field in fields:
            self.emit("    " + field)
        self.emit()
        self.emit("# Decode the reply to `%s`." % cname)
        self.emit("# None when it is short or malformed.")
        self.emit_fn("decode_%s_reply" % snake(cname), ["reply: [u8]"], " -> Option<%s>" % name)
        self.emit("    var dec: Dec = Dec.new(reply)")
        self.emit("    var out: %s = %s {}" % (name, name))
        for line in body:
            self.emit("    " + line)
        self.emit("    if dec.alive() then Some(out) else None")
        self.emit()

    def preamble(self):
        lines = [
            "# venus_cs: encode the Venus commands, and decode the replies, that Prism and a",
            "# D3D layer's Vulkan driver need. wire.ritz says how a value looks on the wire.",
            "#",
            "# Generated by tools/gen_venus.py from vk.xml, VK_MESA_venus_protocol.xml and",
            "# VK_EXT_command_serialization.xml. Handles are guest-chosen ids. A count beside",
            "# an array is sent as given: Vulkan lets some arrays be null with a count.",
            "import ritzlib.gvec { Vec, vec_new }",
            "import ritzlib.option { Option }",
            "import ritzlib.span { Span, span_empty }",
            "",
            "import wire { Cs, Dec }",
            "",
        ]
        for const, value in self.command_types:
            lines.append("pub const %s: u32 = %d" % (const, value))
        lines.append("")
        for stype in sorted(self.stypes):
            const = "STYPE_" + stype.replace("VK_STRUCTURE_TYPE_", "")
            lines.append("pub const %s: u32 = %d" % (const, self.stypes[stype] & 0xFFFFFFFF))
        lines.append("")
        return lines

    def generate(self):
        """The module's text, or None when a command cannot be generated."""
        for name in CHAIN:
            self.use(name)
        for name in QUERY_CHAIN:
            self.use(name)
            self.need_partial(name)
            self.need_decode(name)
        for cname in COMMANDS:
            self.gen_command(cname)
        self.gen_read_next()
        if self.failed:
            return None
        return "\n".join(self.preamble() + self.lines).rstrip("\n") + "\n"


def load():
    reg = Registry()
    for name in ("vk.xml", "VK_MESA_venus_protocol.xml", "VK_EXT_command_serialization.xml"):
        reg.add_tree(ET.parse(XML_DIR / name).getroot())
    return reg


def main():
    text = Gen(load()).generate()
    if text is None:
        return 1
    if "--check" in sys.argv[1:]:
        if OUT.read_text() != text:
            print("%s is stale: run gen_venus.py" % OUT, file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text)
    print("wrote %s (%d lines, %d commands)" % (OUT, text.count("\n"), len(COMMANDS)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
