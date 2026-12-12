#!/usr/bin/env python3
"""Record Khronos Vulkan-Samples ids, shaders and assets as Ritz tables.

Reads a checkout of KhronosGroup/Vulkan-Samples at the tree the project
ports (c46e611) and writes:

    src/table_shaders.ritz
    src/table_assets.ritz
    src/table_samples.ritz
    src/expected_ids.ritz

and copies each referenced .spv into shaders/. The tables are the catalog
the samples run from; expected_ids.ritz is the id list the test holds the
catalog to. Re-run from a fresh checkout rather than editing the tables.

    tools/gen_catalog.py UPSTREAM_ROOT
"""

from __future__ import annotations

import os
import re
import shutil
import sys

COMMIT = "c46e611ed3f024b53f5b33e7304163b1799f6f5f"

CATEGORIES = (
    ("api", "Api"),
    ("performance", "Performance"),
    ("extensions", "Extensions"),
    ("tooling", "Tooling"),
    ("general", "General"),
    ("complex", "Complex"),
)

# What a filename is, before the .spv the build appends.
STAGE_MARKS = (
    ((".rgen", ".rmiss", ".rchit", ".rahit", ".rint", ".rcall"), "Ray"),
    ((".mesh", ".task"), "Mesh"),
    ((".tesc", ".tese", ".geom"), "Geometry"),
    ((".comp",), "Compute"),
    ((".frag",), "Fragment"),
    ((".vert",), "Vertex"),
)

ASSET_EXT = (".ktx", ".ktx2", ".gltf", ".glb", ".png", ".jpg", ".jpeg", ".hdr", ".dds")
SKIP_EXT = (".h", ".hpp", ".inl", ".cl", ".cpp", ".md", ".adoc")
QUOTED = re.compile(r'"([^"\n]+)"')


def stage_of(path: str) -> str:
    low = path.lower()
    for marks, stage in STAGE_MARKS:
        for mark in marks:
            if mark in low:
                return stage
    return "Other"


def cmake_shader_tokens(text: str, language: str) -> list[str]:
    """Bare and quoted paths under one SHADER_FILES_<language> block."""
    out: list[str] = []
    needle = f"SHADER_FILES_{language}"
    for match in re.finditer(re.escape(needle) + r"\b", text):
        rest = text[match.end():]
        for line in rest.splitlines():
            stripped = line.strip()
            if stripped.startswith("SHADER_FILES") or stripped.startswith(")"):
                break
            if stripped.startswith("endif"):
                break
            comment = stripped.find("#")
            if comment >= 0:
                stripped = stripped[:comment]
            stripped = stripped.strip().strip('"')
            if stripped:
                out.append(stripped)
    return out


def quoted_tokens(text: str) -> list[str]:
    return QUOTED.findall(text)


def shader_candidates(token: str) -> list[str]:
    """`token`, then `token.spv`, with a language directory inserted.

    HLSL sources are named `file.vert.hlsl` while the module beside them is
    `file.vert.spv`. A load path `texture_loading/texture.vert` is stored as
    `texture_loading/glsl/texture.vert.spv`.
    """
    stems = [token]
    for suffix in (".hlsl", ".slang"):
        if token.endswith(suffix):
            stems.append(token[: -len(suffix)])
    names: list[str] = []
    for stem in stems:
        name = stem if stem.endswith(".spv") else stem + ".spv"
        names.append(name)
        parent, base = os.path.split(name)
        if parent and not parent.endswith(("/glsl", "/hlsl", "/slang")):
            for lang in ("glsl", "hlsl", "slang"):
                names.append(f"{parent}/{lang}/{base}")
    return names


def resolve_shader(shaders_root: str, sample_id: str, token: str) -> str | None:
    token = token.replace("${FOLDER_NAME}", sample_id).strip().replace("\\", "/")
    if not token or token.startswith("-") or token.startswith("$") or "${" in token:
        return None
    if token.endswith(SKIP_EXT) or token in (".vert", ".frag", ".comp", ".spv"):
        return None
    names = shader_candidates(token)
    for name in names:
        if os.path.isfile(os.path.join(shaders_root, name)):
            return name
    base = os.path.basename(names[0])
    hits: list[str] = []
    for root, _dirs, files in os.walk(shaders_root):
        if base in files:
            rel = os.path.relpath(os.path.join(root, base), shaders_root)
            hits.append(rel.replace("\\", "/"))
    prefer = [hit for hit in hits if sample_id in hit]
    if len(prefer) == 1:
        return prefer[0]
    if len(hits) == 1:
        return hits[0]
    return None


def resolve_list(shaders_root: str, sample_id: str, tokens: list[str]) -> list[str]:
    found: list[str] = []
    for token in tokens:
        hit = resolve_shader(shaders_root, sample_id, token)
        if hit is not None:
            found.append(hit)
    return uniq(found)


def read_tree_text(directory: str) -> str:
    parts: list[str] = []
    for root, _dirs, files in os.walk(directory):
        for name in files:
            if name.endswith((".cpp", ".h", ".hpp", ".inl", ".txt")):
                path = os.path.join(root, name)
                parts.append(open(path, errors="replace").read())
    return "\n".join(parts)


def place_under_sample(sample_id: str, rel: str, used: set[str]) -> str:
    """A path inside `shaders/<sample_id>/`.

    Upstream shares `base.vert.spv` and a few other modules across samples.
    The catalog records a copy under the sample that loads it, so one
    sample's entry is not another sample's file.
    """
    if rel == sample_id or rel.startswith(sample_id + "/"):
        dest = rel
    else:
        parts = rel.split("/")
        if len(parts) >= 2 and parts[-2] in ("glsl", "hlsl", "slang", "spirv"):
            dest = f"{sample_id}/{parts[-2]}/{parts[-1]}"
        else:
            dest = f"{sample_id}/{parts[-1]}"
    if dest not in used:
        used.add(dest)
        return dest
    stem, dot, ext = dest.rpartition(".")
    n = 2
    while True:
        alt = f"{stem}_{n}.{ext}" if dot else f"{dest}_{n}"
        if alt not in used:
            used.add(alt)
            return alt
        n += 1


def uniq(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def ritz_string(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_./+-]+", text):
        raise SystemExit(f"path is not a Ritz literal: {text!r}")
    return '"' + text + '"'


def write_table(path: str, header: str, import_line: str, decl: str, rows: list[str]) -> None:
    body = ",\n".join(rows)
    text = (
        f"# {header}\n"
        f"\n"
        f"{import_line}\n"
        f"\n"
        f"{decl} = [\n"
        f"{body}\n"
        f"]\n"
    )
    with open(path, "w", encoding="utf-8") as out:
        out.write(text)


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: gen_catalog.py UPSTREAM_ROOT")
    upstream = sys.argv[1]
    shaders_root = os.path.join(upstream, "shaders")
    samples_root = os.path.join(upstream, "samples")
    project = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = os.path.join(project, "src")
    dest_shaders = os.path.join(project, "shaders")
    os.makedirs(src, exist_ok=True)

    shader_rows: list[str] = []
    asset_rows: list[str] = []
    sample_rows: list[str] = []
    expected: list[str] = []
    copied: set[str] = set()
    unresolved: list[str] = []

    for cat_dir, cat_enum in CATEGORIES:
        folder = os.path.join(samples_root, cat_dir)
        names = sorted(
            name for name in os.listdir(folder)
            if os.path.isdir(os.path.join(folder, name))
        )
        for name in names:
            sample_dir = os.path.join(folder, name)
            text = read_tree_text(sample_dir)
            # GLSL is the language the samples build by default. HLSL or Slang
            # is the module list only when that sample has no GLSL modules.
            # Quoted load paths fill in a sample whose cmake lists nothing
            # (open_cl_interop_arm loads texture_loading's shaders).
            quoted = [
                tok for tok in quoted_tokens(text)
                if ".spv" in tok or tok.endswith((
                    ".vert", ".frag", ".comp", ".glsl", ".hlsl", ".slang",
                    ".rgen", ".rmiss", ".rchit", ".mesh", ".task",
                ))
            ]
            by_lang = {
                "GLSL": cmake_shader_tokens(text, "GLSL"),
                "HLSL": cmake_shader_tokens(text, "HLSL"),
                "SLANG": cmake_shader_tokens(text, "SLANG"),
            }
            if name == "layer_settings":
                by_lang["GLSL"] += ["imgui.vert.spv", "imgui.frag.spv"]
            if name in ("texture_compression_comparison", "hpp_texture_compression_comparison"):
                by_lang["GLSL"] += ["base.vert.spv", "base.frag.spv"]
            resolved_by_lang = {
                lang: resolve_list(shaders_root, name, toks)
                for lang, toks in by_lang.items()
            }
            if resolved_by_lang["GLSL"]:
                chosen = "GLSL"
            elif resolved_by_lang["HLSL"]:
                chosen = "HLSL"
            elif resolved_by_lang["SLANG"]:
                chosen = "SLANG"
            else:
                chosen = ""
            resolved = resolved_by_lang[chosen] if chosen else []
            if not resolved:
                resolved = resolve_list(shaders_root, name, quoted)
                chosen = "quoted"
            elif chosen in ("GLSL", "HLSL", "SLANG"):
                # Cpp load paths the cmake block missed, without the other
                # languages' copies of the same shader.
                skip = {
                    "GLSL": ("/hlsl/", "/slang/"),
                    "HLSL": ("/glsl/", "/slang/"),
                    "SLANG": ("/glsl/", "/hlsl/"),
                }[chosen]
                for hit in resolve_list(shaders_root, name, quoted):
                    rel = "/" + hit
                    if any(part in rel for part in skip):
                        continue
                    resolved.append(hit)
                resolved = uniq(resolved)
            for token in (by_lang.get(chosen, []) if chosen in by_lang else quoted):
                if resolve_shader(shaders_root, name, token) is None and (
                    token.endswith((".vert", ".frag", ".comp", ".spv", ".slang", ".hlsl"))
                    or ".spv" in token
                ):
                    if not token.startswith(("-", "/", ".")) and "${" not in token and " " not in token:
                        unresolved.append(f"{cat_dir}/{name}: {token}")
            owned: list[str] = []
            used_paths: set[str] = set()
            origins: list[str] = []
            for path in resolved:
                owned.append(place_under_sample(name, path, used_paths))
                origins.append(path)
            resolved = owned
            stages = [stage_of(path) for path in resolved]
            stage_set = set(stages)
            if "Compute" in stage_set and ("Vertex" in stage_set or "Fragment" in stage_set):
                kind = "Mixed"
            elif "Compute" in stage_set:
                kind = "Compute"
            elif "Ray" in stage_set and "Vertex" not in stage_set:
                kind = "Ray"
            elif "Mesh" in stage_set and "Vertex" not in stage_set:
                kind = "Mesh"
            elif "Vertex" in stage_set or "Fragment" in stage_set:
                kind = "Graphics"
            else:
                kind = "Plain"
            draw = 3 if "Vertex" in stage_set and "Fragment" in stage_set else 0
            groups = (1, 1, 1) if "Compute" in stage_set else (0, 0, 0)
            shader_at = len(shader_rows)
            for path, origin, stage in zip(resolved, origins, stages):
                shader_rows.append(
                    f"    ShaderModule {{ stage: Stage.{stage}, path: {ritz_string(path)} }}"
                )
                if path not in copied:
                    src_file = os.path.join(shaders_root, origin)
                    dest_file = os.path.join(dest_shaders, path)
                    os.makedirs(os.path.dirname(dest_file), exist_ok=True)
                    shutil.copyfile(src_file, dest_file)
                    copied.add(path)
            assets = uniq(
                tok for tok in quoted_tokens(text)
                if tok.lower().endswith(ASSET_EXT) and "${" not in tok and " " not in tok
            )
            for asset in assets:
                ritz_string(asset)
            asset_at = len(asset_rows)
            for asset in assets:
                asset_rows.append(f"    {ritz_string(asset)}")
            sample_rows.append(
                "    Sample {\n"
                f"        id: {ritz_string(name)},\n"
                f"        category: Category.{cat_enum},\n"
                f"        kind: SampleKind.{kind},\n"
                f"        shader_at: {shader_at},\n"
                f"        shader_count: {len(resolved)},\n"
                f"        asset_at: {asset_at},\n"
                f"        asset_count: {len(assets)},\n"
                f"        draw_vertices: {draw},\n"
                f"        group_x: {groups[0]},\n"
                f"        group_y: {groups[1]},\n"
                f"        group_z: {groups[2]}\n"
                "    }"
            )
            expected.append(f"    {ritz_string(name)}")

    if unresolved:
        print("unresolved tokens (not shipped):")
        for line in unresolved:
            print(" ", line)

    write_table(
        os.path.join(src, "table_shaders.ritz"),
        f"SPIR-V modules the samples submit, from Khronos tree {COMMIT}.",
        "import kind { ShaderModule, Stage }",
        f"pub const SHADER_TABLE: [{len(shader_rows)}]ShaderModule",
        shader_rows,
    )
    write_table(
        os.path.join(src, "table_assets.ritz"),
        f"Asset paths the samples load, from Khronos tree {COMMIT}.",
        "import ritzlib.strview { StrView }",
        f"pub const ASSET_TABLE: [{len(asset_rows)}]StrView",
        asset_rows,
    )
    write_table(
        os.path.join(src, "table_samples.ritz"),
        f"The {len(sample_rows)} Khronos sample ids at tree {COMMIT}.",
        "import kind { Category, Sample, SampleKind }",
        f"pub const SAMPLE_TABLE: [{len(sample_rows)}]Sample",
        sample_rows,
    )
    write_table(
        os.path.join(src, "expected_ids.ritz"),
        f"Upstream sample ids at tree {COMMIT}, in catalog order.",
        "import ritzlib.strview { StrView }",
        f"pub const EXPECTED_IDS: [{len(expected)}]StrView",
        expected,
    )
    license_src = os.path.join(upstream, "LICENSE")
    if os.path.isfile(license_src):
        shutil.copyfile(license_src, os.path.join(project, "LICENSE"))
    print(
        f"samples {len(sample_rows)} shaders {len(shader_rows)} "
        f"assets {len(asset_rows)} spv {len(copied)}"
    )


if __name__ == "__main__":
    main()
