"""Check the committed registry packages without a GPU, network or platform account."""

import json
import shutil
from pathlib import Path

import pytest

from registration.verify import verify

BUNDLES = Path(__file__).resolve().parents[1] / "registration" / "pamm-0.1.0"


def test_committed_archives_and_inventory():
    verify(BUNDLES, require_video=False)


@pytest.fixture
def workspace(tmp_path):
    return shutil.copytree(BUNDLES, tmp_path / "candidate")


@pytest.mark.parametrize(
    "name,field,value",
    [
        ("locks.json", "nodes.gateway.sha256", "0" * 64),
        ("nodes/pamm_benchmark/node.json", "metadata.entrypoint", "pamm_openpi_infer"),
        ("nodes/pamm_openpi_infer/node.json", "metadata.source.commit_sha", "0" * 40),
        ("nodes/pamm_openpi_infer/node.json", "metadata.repository", "other-wrong-type"),
        ("skill/skill.draft.json", "metadata.forge_version", 2),
        ("skill/skill.draft.json", "metadata.profile_labels", {"unknown": "MIX"}),
    ],
)
def test_invalid_registration_fields(workspace, name, field, value):
    path = workspace / name
    data = json.loads(path.read_text())
    obj = data
    *parents, key = field.split(".")
    for parent in parents:
        obj = obj[parent]
    obj[key] = value
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        verify(workspace, require_video=False)


@pytest.mark.parametrize("filename", ["source/skill.yaml", "artifacts/pamm-0.1.0.tar.gz"])
def test_changed_bytes(workspace, filename):
    with (workspace / "skill" / filename).open("ab") as f:
        f.write(b"\n")
    with pytest.raises(ValueError):
        verify(workspace, require_video=False)


def test_external_bundle_with_identical_bytes(workspace):
    folder = workspace / "skill"
    spec = folder / "skill.draft.json"
    data = json.loads(spec.read_text())
    shutil.copyfile(folder / data["bundle"], workspace / "outside.tar.gz")
    data["bundle"] = "../outside.tar.gz"
    spec.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="outside"):
        verify(workspace, require_video=False)


def test_draft_requires_explicit_package_only_mode(workspace):
    with pytest.raises(FileNotFoundError, match="skill.json"):
        verify(workspace)
