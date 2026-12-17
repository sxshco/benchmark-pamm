"""Stage local-only registration inputs. No network requests or platform mutations."""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

import yaml
from build import OUT, RUNNER, VERSION, R, pack, sha
from PhyAgentOS.skill_runtime.archive import ArchiveValidator
from PhyAgentOS.skill_runtime.installer import NodeInstaller, SkillInstaller

SOURCE = "https://github.com/sxshco/benchmark-pamm"
COMMIT = "6a1768b748e612325ad2ef499140fcb449ff8caf"
GATEWAY = {
    "artifact_id": "gateway-1.1.0-linux-x86_64",
    "version": "1.1.0",
    "platform": "linux",
    "arch": "x86_64",
    "artifact_type": "executable_tar_gz",
    "entrypoint": "gateway",
    "sha256": "bb42c141b299a854fed2ff31f20be5b83551c7c47a30bce06fccd717da202387",
}
NODES = {
    "pamm_benchmark": ("other", "other-benchmark-pamm", "PAMM 移动操作仿真测评"),
    "openpi_infer": ("operator", "operator-openpi-runner", "OpenPI 动作推理"),
}
LABELS = {
    "pi05": "MIX 混合偏好",
    "pi05_f": "F 功能偏好",
    "pi05_c": "C 类别偏好",
    "pi05_g": "G 贪心偏好",
    "pi05_s": "S 安全偏好",
}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def node_metadata(key, lock):
    kind, repo, display = NODES[key]
    meta = {
        field: lock[field]
        for field in ("artifact_id", "version", "platform", "arch", "entrypoint", "artifact_type")
    }
    source = RUNNER["source"] if key == "openpi_infer" else SOURCE
    commit = RUNNER["commit"] if key == "openpi_infer" else COMMIT
    meta.update(
        node_type=kind,
        display_name=display,
        repository=repo,
        github_url=source,
        forge_version=1,
        source=dict(ref_type="commit", ref=commit, commit_sha=commit, path="."),
    )
    return meta


def stage(dest):
    dest.mkdir(parents=True, exist_ok=False)
    directory = dest / "skill"
    artifacts = directory / "artifacts"
    artifacts.mkdir(parents=True)
    (directory / "evidence").mkdir()
    source = directory / "source"
    archive = OUT / f"pamm-{VERSION}.tar.gz"
    ArchiveValidator().extract(archive, source, expected_sha256=digest(archive))
    manifest = yaml.safe_load((source / "skill.yaml").read_text())
    assert (
        manifest["name"] == "pamm"
        and manifest["version"] == VERSION
        and set(manifest["profiles"]) == set(LABELS)
    )
    locks = manifest["artifacts"]["nodes"]
    assert set(locks) == set(NODES) | {"gateway"}
    locks["gateway"] = GATEWAY
    manifest["artifacts"]["resolver"] = "registry"
    for profile in manifest["profiles"].values():
        # The workspace's private Dora daemon inherits BP_ROOT and TMPDIR from activate.sh.
        profile["environment"] = {"BP_VARIANT": profile["environment"]["BP_VARIANT"]}
    (source / "skill.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False))
    for key in NODES:
        node = dest / "nodes" / key
        (node / "artifacts").mkdir(parents=True)
        lock = locks[key]
        name = f"{key}-{lock['version']}-linux-x86_64.tar.gz"
        target = node / "artifacts" / name
        shutil.copyfile(OUT / name, target)
        assert digest(target) == lock["sha256"]
        save(
            node / "node.json",
            dict(
                kind="node",
                name=key,
                version=lock["version"],
                bundle="artifacts/" + name,
                metadata=node_metadata(key, lock),
            ),
        )
        if key == "openpi_infer" and json.loads((node / "node.json").read_text()) != json.loads(
            (OUT / "openpi-node.json").read_text()
        ):
            raise ValueError("Runner metadata drift")
    files = {}
    for path in sorted(source.rglob("*")):
        if path.is_file() and path.name != "archive-manifest.json":
            key = path.relative_to(source).as_posix()
            files[key] = (path.read_bytes(), 0o755 if key == "start.sh" else 0o644)
    records = [dict(path=key, size=len(data), sha256=sha(data)) for key, (data, _) in files.items()]
    save(source / "archive-manifest.json", dict(schema_version=1, files=records))
    files["archive-manifest.json"] = ((source / "archive-manifest.json").read_bytes(), 0o644)
    value = pack("pamm-" + VERSION, files, output=artifacts)
    with tempfile.TemporaryDirectory() as tmp:
        ArchiveValidator().extract(artifacts / archive.name, Path(tmp) / "check", expected_sha256=value)
    metadata = dict(
        display_name="PAMM 移动操作偏好测评",
        description="在 RoboCasa 中运行 Franka π0.5 策略，按 PAMM 的 agent40 和 seen161 任务目录导出轨迹、任务完成率与偏好评分。",
        tags=["long_horizon", "simulation"],
        forge_version=1,
        profile_labels=LABELS,
    )
    save(
        directory / "skill.draft.json",
        dict(
            kind="skill",
            name="pamm",
            version=VERSION,
            bundle="artifacts/" + archive.name,
            metadata=metadata,
            evidence=[],
        ),
    )
    save(
        dest / "locks.json",
        dict(
            skill=dict(
                name="pamm",
                version=VERSION,
                sha256=value,
                size=(artifacts / archive.name).stat().st_size,
            ),
            nodes=locks,
            runner=RUNNER,
            source=SOURCE,
            commit=COMMIT,
        ),
    )
    pinned = Path(__file__).resolve().parents[1] / "registration" / ("pamm-" + VERSION) / "locks.json"
    if pinned.is_file() and json.loads(pinned.read_text()) != json.loads(
        (dest / "locks.json").read_text()
    ):
        raise ValueError("Generated archives differ from the versioned release locks")
    print("Prepared registry Skill", value, flush=True)


def local_install(dest, gateway):
    """Install the same original archives under the project-local Core HOME for evidence capture."""
    inventory = json.loads((dest / "locks.json").read_text())
    assert digest(gateway) == GATEWAY["sha256"]
    archive = dest / "skill/artifacts" / f"pamm-{VERSION}.tar.gz"
    installed = SkillInstaller().install(archive, expected_sha256=inventory["skill"]["sha256"])
    installer = NodeInstaller()
    for key, lock in installed.artifacts.nodes.items():
        path = (
            gateway
            if key == "gateway"
            else dest / "nodes" / key / "artifacts" / f"{key}-{lock.version}-linux-x86_64.tar.gz"
        )
        assert digest(path) == lock.sha256
        installer.install(path, lock)
        assert installer.satisfies(lock)
        print("Verified", key, lock.sha256)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=R / "registration" / ("pamm-" + VERSION))
    parser.add_argument(
        "--install-gateway",
        type=Path,
        help="Install staged archives and the exact external Gateway in the activated workspace.",
    )
    args = parser.parse_args()
    if args.install_gateway:
        local_install(args.out, args.install_gateway)
    else:
        stage(args.out)
