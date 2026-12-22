"""prism/tools/venus_gaps.py: the Venus device against DXVK and VKD3D-Proton.

The tool reads `vulkaninfo --json` profiles of the Venus device (in a Linux
guest) and of the host driver behind it, plus the Venus renderer's extension
table, and writes the gap list in harland/docs/VENUS_FEATURES.md. These cases
build the profiles in memory: each requirement is met or missing, and a
missing one is blamed on the layer that drops it.
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "projects" / "prism" / "tools" / "venus_gaps.py"
REQUIREMENTS = ROOT / "projects" / "prism" / "tools" / "venus" / "d3d_requirements.toml"


@pytest.fixture(scope="module")
def vg():
    spec = importlib.util.spec_from_file_location("prism_venus_gaps", TOOL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _api(major: int, minor: int, patch: int = 0) -> int:
    return (major << 22) | (minor << 12) | patch


def _profile(
    tmp: Path,
    name: str,
    api: int,
    exts: list[str],
    features: dict,
    limits: dict | None = None,
    props: dict | None = None,
) -> Path:
    """A file shaped like `vulkaninfo --json` output."""
    core = {"deviceName": name, "apiVersion": api, "limits": limits or {}}
    doc = {
        "capabilities": {
            "device": {
                "extensions": {e: 1 for e in exts},
                "features": features,
                "properties": {"VkPhysicalDeviceProperties": core, **(props or {})},
            }
        }
    }
    path = tmp / f"{name}.json"
    path.write_text(json.dumps(doc))
    return path


def _reqs(vg, text: str):
    return vg.parse_requirements(text)


REQS = """
[dxvk]
title = "DXVK"
source = "dxvk v9 (abc123)"
api = "1.3"
extensions = ["VK_EXT_robustness2|VK_KHR_robustness2", "VK_KHR_maintenance5"]
features = ["Core.geometryShader", "Vulkan13.dynamicRendering", "Robustness2.nullDescriptor"]

[dxvk.limits]
maxPushConstantsSize = 256

[dxvk.optional]
VK_EXT_transform_feedback = "stream output"
VK_EXT_mesh_shader = "nothing, a fixture"
"""


def _case_profile_reads_api_extensions_and_features(vg, tmp_path):
    p = vg.load_profile(
        _profile(
            tmp_path,
            "gpu",
            _api(1, 4, 307),
            ["VK_KHR_swapchain"],
            {"VkPhysicalDeviceFeatures": {"geometryShader": True}},
        )
    )
    assert p.name == "gpu"
    assert p.api == (1, 4, 307)
    assert p.has_extension("VK_KHR_swapchain")
    assert not p.has_extension("VK_EXT_mesh_shader")
    assert p.feature("Core.geometryShader")


def _case_driver_id_is_read(vg, tmp_path):
    """Layers key workarounds on driverID: the table shows what Venus reports."""
    p = vg.load_profile(
        _profile(
            tmp_path,
            "g",
            _api(1, 3),
            [],
            {},
            props={
                "VkPhysicalDeviceDriverProperties": {
                    "driverID": "VK_DRIVER_ID_MESA_VENUS"
                }
            },
        )
    )
    assert p.driver == "MESA_VENUS"
    assert vg.load_profile(_profile(tmp_path, "bare", _api(1, 3), [], {})).driver == "?"


def _case_feature_names_ignore_vendor_suffix(vg, tmp_path):
    """Robustness2 is EXT on one driver and KHR on another: one name for both."""
    for struct in (
        "VkPhysicalDeviceRobustness2FeaturesEXT",
        "VkPhysicalDeviceRobustness2FeaturesKHR",
    ):
        p = vg.load_profile(
            _profile(tmp_path, "g", _api(1, 3), [], {struct: {"nullDescriptor": True}})
        )
        assert p.feature("Robustness2.nullDescriptor")
        assert not p.feature("Robustness2.robustImageAccess2")


def _case_alternatives_in_an_extension_requirement(vg, tmp_path):
    p = vg.load_profile(_profile(tmp_path, "g", _api(1, 3), ["VK_KHR_robustness2"], {}))
    assert p.has_any("VK_EXT_robustness2|VK_KHR_robustness2")
    assert not p.has_any("VK_EXT_robustness2")


def _case_limits_read_from_core_and_extension_properties(vg, tmp_path):
    p = vg.load_profile(
        _profile(
            tmp_path,
            "g",
            _api(1, 3),
            [],
            {},
            limits={"maxPushConstantsSize": 128},
            props={
                "VkPhysicalDeviceDescriptorIndexingProperties": {
                    "maxUpdateAfterBindDescriptorsInAllPools": 500000
                }
            },
        )
    )
    assert p.limit("maxPushConstantsSize") == 128
    assert p.limit("maxUpdateAfterBindDescriptorsInAllPools") == 500000
    assert p.limit("maxSamplerAllocationCount") is None


def _case_sparse_properties_are_read_too(vg, tmp_path):
    """VKD3D-Proton's tiled resources tier reads the residency properties,
    which sit beside the limits in the core properties."""
    path = _profile(tmp_path, "g", _api(1, 3), [], {})
    doc = json.loads(path.read_text())
    core = doc["capabilities"]["device"]["properties"]["VkPhysicalDeviceProperties"]
    core["sparseProperties"] = {"residencyStandard2DBlockShape": True}
    path.write_text(json.dumps(doc))
    assert vg.load_profile(path).limit("residencyStandard2DBlockShape") == 1


def _case_a_boolean_property_is_a_limit_of_one(vg, tmp_path):
    """VKD3D-Proton needs transformFeedbackQueries: true counts as 1."""
    p = vg.load_profile(
        _profile(
            tmp_path,
            "g",
            _api(1, 3),
            [],
            {},
            props={
                "VkPhysicalDeviceTransformFeedbackPropertiesEXT": {
                    "transformFeedbackQueries": True
                }
            },
        )
    )
    assert p.limit("transformFeedbackQueries") == 1


def _case_blame_a_short_limit(vg, tmp_path):
    venus = vg.load_profile(
        _profile(
            tmp_path, "venus", _api(1, 3), [], {}, limits={"maxPushConstantsSize": 128}
        )
    )
    host = vg.load_profile(
        _profile(
            tmp_path, "host", _api(1, 3), [], {}, limits={"maxPushConstantsSize": 256}
        )
    )
    small = vg.load_profile(
        _profile(
            tmp_path, "small", _api(1, 3), [], {}, limits={"maxPushConstantsSize": 128}
        )
    )
    assert vg.blame_limit("maxPushConstantsSize", 256, venus, host) == vg.VENUS
    assert vg.blame_limit("maxPushConstantsSize", 256, venus, small) == vg.HOST
    assert vg.blame_limit("maxPushConstantsSize", 128, venus, host) == vg.OK


def _case_requirements_parse(vg):
    reqs = _reqs(vg, REQS)
    (dxvk,) = reqs
    assert dxvk.key == "dxvk" and dxvk.title == "DXVK"
    assert dxvk.api == (1, 3)
    assert dxvk.extensions == [
        "VK_EXT_robustness2|VK_KHR_robustness2",
        "VK_KHR_maintenance5",
    ]
    assert dxvk.optional["VK_EXT_transform_feedback"] == "stream output"
    assert dxvk.limits == {"maxPushConstantsSize": 256}


def _case_blame_a_missing_extension_on_the_layer_that_drops_it(vg, tmp_path):
    """host: the host driver lacks it; venus: the renderer cannot forward it;
    guest: the renderer could, but Mesa's guest driver does not expose it,
    so a guest driver of our own can."""
    venus = vg.load_profile(
        _profile(tmp_path, "venus", _api(1, 4), ["VK_KHR_maintenance5"], {})
    )
    host = vg.load_profile(
        _profile(
            tmp_path,
            "host",
            _api(1, 4),
            ["VK_KHR_maintenance5", "VK_EXT_mesh_shader", "VK_EXT_transform_feedback"],
            {},
        )
    )
    renderer = {"VK_KHR_maintenance5", "VK_EXT_transform_feedback"}
    assert vg.blame_extension("VK_KHR_maintenance5", venus, host, renderer) == vg.OK
    assert (
        vg.blame_extension("VK_EXT_descriptor_buffer", venus, host, renderer) == vg.HOST
    )
    assert vg.blame_extension("VK_EXT_mesh_shader", venus, host, renderer) == vg.VENUS
    assert (
        vg.blame_extension("VK_EXT_transform_feedback", venus, host, renderer)
        == vg.GUEST
    )


def _case_blame_a_missing_feature_and_api(vg, tmp_path):
    venus = vg.load_profile(
        _profile(
            tmp_path,
            "venus",
            _api(1, 2),
            [],
            {"VkPhysicalDeviceFeatures": {"geometryShader": False}},
        )
    )
    host = vg.load_profile(
        _profile(
            tmp_path,
            "host",
            _api(1, 3),
            [],
            {"VkPhysicalDeviceFeatures": {"geometryShader": True}},
        )
    )
    bare = vg.load_profile(_profile(tmp_path, "bare", _api(1, 2), [], {}))
    assert vg.blame_feature("Core.geometryShader", venus, host) == vg.VENUS
    assert vg.blame_feature("Core.geometryShader", venus, bare) == vg.HOST
    assert vg.blame_api((1, 3), venus, host) == vg.VENUS
    assert vg.blame_api((1, 3), venus, bare) == vg.HOST
    assert vg.blame_api((1, 2), venus, bare) == vg.OK


def _case_report_lists_only_the_gaps_with_their_layer(vg, tmp_path):
    (dxvk,) = _reqs(vg, REQS)
    venus = vg.load_profile(
        _profile(
            tmp_path,
            "Virtio-GPU Venus (Fake)",
            _api(1, 4, 307),
            ["VK_KHR_robustness2", "VK_KHR_maintenance5"],
            {
                "VkPhysicalDeviceFeatures": {"geometryShader": True},
                "VkPhysicalDeviceVulkan13Features": {"dynamicRendering": True},
                "VkPhysicalDeviceRobustness2FeaturesKHR": {"nullDescriptor": False},
            },
            limits={"maxPushConstantsSize": 256},
            props={
                "VkPhysicalDeviceDriverProperties": {
                    "driverID": "VK_DRIVER_ID_MESA_VENUS"
                }
            },
        )
    )
    host = vg.load_profile(
        _profile(
            tmp_path,
            "Fake",
            _api(1, 4, 335),
            ["VK_KHR_robustness2", "VK_KHR_maintenance5", "VK_EXT_mesh_shader"],
            {"VkPhysicalDeviceRobustness2FeaturesKHR": {"nullDescriptor": True}},
            limits={"maxPushConstantsSize": 256},
        )
    )
    text = vg.report([dxvk], {"fake": (venus, host)}, renderer=set())
    assert "Virtio-GPU Venus (Fake)" in text and "1.4.307" in text
    assert "| MESA_VENUS / ? |" in text
    assert "| `Robustness2.nullDescriptor` | venus |" in text
    # Met requirements are counted, not listed.
    assert "`VK_KHR_maintenance5`" not in text
    assert "2/2 extensions" in text and "2/3 features" in text and "1/1 limits" in text
    # An optional extension the host has and Venus drops is blamed on Venus.
    assert "| `VK_EXT_mesh_shader` | venus | nothing, a fixture |" in text
    assert "| `VK_EXT_transform_feedback` | host | stream output |" in text


def _case_report_says_when_nothing_is_missing(vg, tmp_path):
    (dxvk,) = _reqs(vg, REQS.split("[dxvk.optional]")[0])
    full = vg.load_profile(
        _profile(
            tmp_path,
            "full",
            _api(1, 4),
            ["VK_EXT_robustness2", "VK_KHR_maintenance5"],
            {
                "VkPhysicalDeviceFeatures": {"geometryShader": True},
                "VkPhysicalDeviceVulkan13Features": {"dynamicRendering": True},
                "VkPhysicalDeviceRobustness2FeaturesEXT": {"nullDescriptor": True},
            },
            limits={"maxPushConstantsSize": 4096},
        )
    )
    text = vg.report([dxvk], {"full": (full, full)}, renderer=set())
    assert "every required extension and feature is exposed" in text


def _case_renderer_extensions_read_from_the_binary(vg, tmp_path):
    lib = tmp_path / "libfake.so"
    lib.write_bytes(
        b"\x00\x7fELF\x00VK_KHR_maintenance5\x00junkVK_KHR_embedded\x00VK_EXT_robustness2\x00vkCreateDevice\x00"
    )
    assert vg.renderer_extensions(lib) == {"VK_KHR_maintenance5", "VK_EXT_robustness2"}


def _case_write_replaces_only_the_marked_section(vg, tmp_path):
    doc = tmp_path / "DOC.md"
    doc.write_text(f"# Title\n\nprose\n\n{vg.BEGIN}\nold\n{vg.END}\n\ntail\n")
    vg.write_section(doc, "new table\n")
    assert (
        doc.read_text()
        == f"# Title\n\nprose\n\n{vg.BEGIN}\nnew table\n{vg.END}\n\ntail\n"
    )


def _case_write_refuses_a_doc_without_markers(vg, tmp_path):
    doc = tmp_path / "DOC.md"
    doc.write_text("# Title\n")
    with pytest.raises(ValueError):
        vg.write_section(doc, "x\n")


def _case_pinned_requirements_parse(vg):
    """The committed list names DXVK and VKD3D-Proton, each with a source pin."""
    reqs = vg.parse_requirements(REQUIREMENTS.read_text())
    keys = [r.key for r in reqs]
    assert keys == ["dxvk", "vkd3d_proton"]
    for r in reqs:
        assert r.source and r.api >= (1, 3)
        assert r.extensions and r.features
        for name in r.extensions + list(r.optional):
            for alt in name.split("|"):
                assert alt.startswith("VK_"), alt
        for f in r.features:
            assert "." in f, f
        for name, least in r.limits.items():
            assert name.isidentifier(), name
            assert isinstance(least, int)


REGISTRY = """<registry><feature api="vulkan" name="VK_BASE_VERSION_1_0"><require>
<command name="vkCreateDevice"/></require></feature>
<feature api="vulkan" name="VK_GRAPHICS_VERSION_1_0"><require>
<command name="vkCmdDraw"/><command name="vkCmdCopyBuffer"/>
</require></feature>
<extensions>
<extension name="VK_KHR_maintenance5" supported="vulkan"><require><command name="vkCmdBindIndexBuffer2KHR"/></require></extension>
<extension name="VK_KHR_swapchain" supported="vulkan"><require><command name="vkQueuePresentKHR"/></require></extension>
<extension name="VK_KHR_win32_surface" supported="vulkan"><require><command name="vkCreateWin32SurfaceKHR"/></require></extension>
<extension name="VK_EXT_descriptor_buffer" supported="vulkan"><require><command name="vkCmdBindDescriptorBuffersEXT"/></require></extension>
<extension name="VK_EXT_transform_feedback" supported="vulkan"><require><command name="vkCmdBeginTransformFeedbackEXT"/></require></extension>
</extensions></registry>"""

GEN = """#!/usr/bin/env python3
import sys
COMMANDS = [
    "vkCreateDevice",
    "vkCmdDraw",
]
def main():
    pass
"""


def _case_command_owners_from_the_registry(vg, tmp_path):
    reg = tmp_path / "vk.xml"
    reg.write_text(REGISTRY)
    owners = vg.command_owners(reg)
    assert owners["vkCmdDraw"] == {"VK_GRAPHICS_VERSION_1_0"}
    assert owners["vkCmdBindIndexBuffer2KHR"] == {"VK_KHR_maintenance5"}


def _case_encoded_commands_read_without_running_the_generator(vg, tmp_path):
    gen = tmp_path / "gen_venus.py"
    gen.write_text(GEN + "\nraise SystemExit('must not run')\n")
    assert vg.encoded_commands(gen) == {"vkCreateDevice", "vkCmdDraw"}


def _case_sort_functions_into_wsi_first_frame_and_optional(vg, tmp_path):
    reg = tmp_path / "vk.xml"
    reg.write_text(REGISTRY)
    (dxvk,) = _reqs(vg, REQS)
    fns = [
        "vkCreateDevice",
        "vkCmdDraw",
        "vkCmdCopyBuffer",
        "vkCmdBindIndexBuffer2KHR",
        "vkQueuePresentKHR",
        "vkCreateWin32SurfaceKHR",
        "vkCmdBindDescriptorBuffersEXT",
        "vkCmdBeginTransformFeedbackEXT",
        "vkMystery",
        "vkUpdateDescriptorSetWithTemplate",
    ]
    s = vg.sort_functions(
        fns,
        dxvk,
        vg.command_owners(reg),
        encoded={"vkCreateDevice", "vkCmdDraw"},
        renderer={"VK_EXT_transform_feedback"},
    )
    assert s.wsi == ["vkCreateWin32SurfaceKHR", "vkQueuePresentKHR"]
    assert s.encoded == ["vkCmdDraw", "vkCreateDevice"]
    # The driver unpacks a template itself.
    assert s.guest == ["vkUpdateDescriptorSetWithTemplate"]
    assert s.to_encode == ["vkCmdBindIndexBuffer2KHR", "vkCmdCopyBuffer"]
    # Newer than the registry: named, not guessed at.
    assert s.unknown == ["vkMystery"]
    assert s.optional == ["vkCmdBeginTransformFeedbackEXT"]
    # Venus cannot forward descriptor_buffer: nothing to encode.
    assert s.unforwardable == ["vkCmdBindDescriptorBuffersEXT"]


def _case_encoder_section_names_what_to_add(vg, tmp_path):
    reg = tmp_path / "vk.xml"
    reg.write_text(REGISTRY)
    (dxvk,) = _reqs(vg, REQS)
    s = vg.sort_functions(
        ["vkCreateDevice", "vkCmdCopyBuffer", "vkQueuePresentKHR"],
        dxvk,
        vg.command_owners(reg),
        encoded={"vkCreateDevice"},
        renderer=set(),
    )
    text = vg.encoder_report([(dxvk, s)])
    assert "| DXVK | 3 | 1 | 0 | 1 | 1 | 0 | 0 | 0 |" in text
    assert "`vkCmdCopyBuffer`" in text


def _case_generated_encoder_is_current(vg):
    """projects/venus/src/venus_cs.ritz is what gen_venus.py writes."""
    spec = importlib.util.spec_from_file_location("gen_venus", vg.GENERATOR)
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    assert gen.OUT.read_text() == gen.Gen(gen.load()).generate(), "run gen_venus.py"


def _case_pinned_function_lists_exist(vg):
    for r in vg.parse_requirements(REQUIREMENTS.read_text()):
        assert r.functions, r.key
        fns = vg.load_functions(REQUIREMENTS.parent / r.functions)
        assert len(fns) > 200 and all(f.startswith("vk") for f in fns)


# One test per area, each running its cases in turn: tools/ has a test-count
# cap (tools_budget.toml), so the cases are rows, not tests.
def _run(vg, tmp_path, *cases):
    for case in cases:
        if "tmp_path" in inspect.signature(case).parameters:
            scratch = tmp_path / case.__name__
            scratch.mkdir()
            case(vg, scratch)
        else:
            case(vg)


def test_profile_reading(vg, tmp_path):
    _run(
        vg,
        tmp_path,
        _case_profile_reads_api_extensions_and_features,
        _case_driver_id_is_read,
        _case_feature_names_ignore_vendor_suffix,
        _case_alternatives_in_an_extension_requirement,
        _case_limits_read_from_core_and_extension_properties,
        _case_sparse_properties_are_read_too,
        _case_a_boolean_property_is_a_limit_of_one,
    )


def test_requirements(vg, tmp_path):
    _run(
        vg,
        tmp_path,
        _case_requirements_parse,
        _case_pinned_requirements_parse,
        _case_generated_encoder_is_current,
        _case_pinned_function_lists_exist,
    )


def test_blame(vg, tmp_path):
    _run(
        vg,
        tmp_path,
        _case_blame_a_missing_extension_on_the_layer_that_drops_it,
        _case_blame_a_missing_feature_and_api,
        _case_blame_a_short_limit,
    )


def test_report(vg, tmp_path):
    _run(
        vg,
        tmp_path,
        _case_report_lists_only_the_gaps_with_their_layer,
        _case_report_says_when_nothing_is_missing,
    )


def test_readers(vg, tmp_path):
    _run(
        vg,
        tmp_path,
        _case_renderer_extensions_read_from_the_binary,
        _case_command_owners_from_the_registry,
        _case_encoded_commands_read_without_running_the_generator,
    )


def test_write_section(vg, tmp_path):
    _run(
        vg,
        tmp_path,
        _case_write_replaces_only_the_marked_section,
        _case_write_refuses_a_doc_without_markers,
    )


def test_encoders(vg, tmp_path):
    _run(
        vg,
        tmp_path,
        _case_sort_functions_into_wsi_first_frame_and_optional,
        _case_encoder_section_names_what_to_add,
    )
