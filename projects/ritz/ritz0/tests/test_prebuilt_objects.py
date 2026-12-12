"""test_runner._prebuilt_objects: the manifest `rz test` hands a harness."""
import os
from pathlib import Path

import pytest

import test_runner


@pytest.mark.unit
def test_manifest_maps_resolved_sources_to_existing_objects(tmp_path, monkeypatch):
    src = tmp_path / "a.ritz"
    obj = tmp_path / "a.o"
    obj.write_bytes(b"")
    gone = tmp_path / "gone.o"
    manifest = tmp_path / "objects.manifest"
    manifest.write_text(f"{src}\t{obj}\n{tmp_path / 'b.ritz'}\t{gone}\nnot a line\n")
    monkeypatch.setenv(test_runner.PREBUILT_OBJECTS_ENV, str(manifest))
    assert test_runner._prebuilt_objects() == {str(src.resolve()): str(obj)}


@pytest.mark.unit
def test_no_manifest_means_no_objects(monkeypatch):
    monkeypatch.delenv(test_runner.PREBUILT_OBJECTS_ENV, raising=False)
    assert test_runner._prebuilt_objects() == {}
