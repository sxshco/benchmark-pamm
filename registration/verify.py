"""Offline checks for a PAMM registration workspace. Requires Python 3.11 and PyYAML."""

import argparse
import hashlib
import json
import re
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

import yaml


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def relative(root, name):
    target = (root / name).resolve(strict=True)
    check(not Path(name).is_absolute() and target.is_relative_to(root.resolve()), name)
    return target


def archive_entries(path, expected_sha):
    check(sha(path) == expected_sha, f"Archive hash mismatch: {path.name}")
    files = {}
    with tarfile.open(path, "r:gz") as tar:
        for entry in tar:
            key = PurePosixPath(entry.name)
            check(
                entry.isfile()
                and key.as_posix() == entry.name
                and not key.is_absolute()
                and ".." not in key.parts
                and entry.name not in files,
                entry.name,
            )
            check(entry.size <= 2_000_000 and len(files) < 50000, "Unexpected archive size")
            files[entry.name] = (tar.extractfile(entry).read(), entry.mode & 0o777)
    return files


def verify_workflow(root, spec, manifest, archive):
    folder = root / "review/workflow"
    report = read(folder / "audit.json")
    metrics = read(folder / "metrics.json")
    (evidence,) = spec["evidence"]
    check(
        report["node_locks"] == manifest["artifacts"]["nodes"]
        and report["kind"] == "benchmark_workflow"
        and report["bound_sha256"] == sha(archive),
        "Workflow binding",
    )
    check(
        report["profile"] == evidence["profile"] == "pi05"
        and evidence["profile"] in manifest["profiles"]
        and report["core_version"] == evidence["core_version"]
        and all(evidence[k] for k in ("environment", "task_goal", "success_description")),
        "Workflow metadata",
    )
    check(
        report["catalog"] == {"agent40": 40, "seen161": 644}
        and report["suite"] == "agent40"
        and report["task_id"] == 0
        and report["seed"] == 42
        and report["model"]["variant"] == "MIX"
        and report["benchmark_status"] == "succeeded"
        and report["diagnostic"] is True
        and report["decisions"] == 20
        and report["steps"] == metrics["steps"] == 200
        and report["robot_success"] is metrics["success"]
        and report["objects"] == metrics["objects"]
        and report["homes"] == metrics["returned"],
        "Benchmark workflow result",
    )
    for key in ("metrics.json", "metrics_trace.jsonl"):
        hashes = report["score_matches"][key]
        check(
            hashes["byte_identical"] and sha(folder / key) == hashes["original"] == hashes["rescored"],
            key,
        )
    check(len((folder / "metrics_trace.jsonl").read_text().splitlines()) == 200, "Score rows")
    video = relative(root / "skill", evidence["path"])
    for path, digest, dims in (
        (video, report["video_sha256"], (1280, 800, "10/1", report["frames"])),
        (folder / "rollout.mp4", report["rollout_sha256"], (448, 224, "20/1", 200)),
    ):
        check(sha(path) == digest, "Video SHA-256")
        stream = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-count_frames",
                    "-show_entries",
                    "stream=nb_read_frames,r_frame_rate,width,height",
                    "-of",
                    "json",
                    str(path),
                ]
            )
        )["streams"][0]
        check(
            (stream["width"], stream["height"], stream["r_frame_rate"], int(stream["nb_read_frames"]))
            == dims,
            "Frame count or format",
        )
    print(
        "Verified evaluation and official re-score",
        report["run_id"],
        "robot success",
        report["robot_success"],
    )


def verify(root, require_video=True):
    locks = read(root / "locks.json")
    skill = root / "skill"
    spec = read(skill / ("skill.json" if require_video else "skill.draft.json"))
    archive = relative(skill, spec["bundle"])
    check(archive.stat().st_size == locks["skill"]["size"], "Skill size")
    files = archive_entries(archive, locks["skill"]["sha256"])
    manifest = yaml.safe_load(files["skill.yaml"][0])
    check(manifest["manifest_version"] == 2 and spec["kind"] == "skill", "Skill format")
    for key in ("name", "version"):
        check(spec[key] == manifest[key] == locks["skill"][key], key)
    for key, (data, mode) in files.items():
        check(relative(skill / "source", key).read_bytes() == data, key)
    check(files["start.sh"][1] == 0o755 and "SKILL.md" in files, "Skill root")
    inventory = json.loads(files.pop("archive-manifest.json")[0])
    records = inventory["files"]
    check(len(records) == len(files) and {r["path"] for r in records} == set(files), "Inventory")
    for row in records:
        data = files[row["path"]][0]
        check(
            len(data) == row["size"] and hashlib.sha256(data).hexdigest() == row["sha256"], row["path"]
        )
    check(manifest["artifacts"] == {"resolver": "registry", "nodes": locks["nodes"]}, "Node locks")
    meta = spec["metadata"]
    check(
        meta["forge_version"] == 1 and set(meta["profile_labels"]) == set(manifest["profiles"]),
        "Skill metadata",
    )
    check(
        set(meta["tags"]) == {"long_horizon", "simulation"} and 1 <= len(meta["display_name"]) <= 80,
        "Presentation",
    )
    for profile in manifest["profiles"].values():
        for asset in [profile["dataflow"], *profile["required_assets"]]:
            check(asset in files, asset)
        check(set(profile["required_binaries"]) == set(locks["nodes"]), "Required binaries")
        check(set(profile["environment"]) == {"BP_VARIANT"}, "Portable environment")
        p = str(PurePosixPath(profile["dataflow"]).parent / "openpi.json")
        cfg = json.loads(files[p][0])
        variant = profile["environment"]["BP_VARIANT"]
        check(
            p in profile["required_assets"]
            and cfg["checkpoint"] == variant
            and cfg["train_config"] == "pi05_pamm_" + variant
            and cfg["horizon"] == 10
            and len(cfg["state_joints"]) == 20
            and len(cfg["joints"]) == 12,
            "OpenPI profile",
        )
        flow = yaml.safe_load(files[profile["dataflow"]][0])
        (runner,) = (n for n in flow["nodes"] if n["id"] == "policy")
        check(
            runner["path"] == "${FORGE_RUNTIME_BIN}/openpi_infer"
            and runner["args"] == "infer --config openpi.json",
            "OpenPI dataflow",
        )
    gateway = locks["nodes"]["gateway"]
    check(
        gateway["artifact_id"] == "gateway-1.1.0-linux-x86_64"
        and gateway["sha256"] == "bb42c141b299a854fed2ff31f20be5b83551c7c47a30bce06fccd717da202387",
        "Gateway",
    )
    for key in ("pamm_benchmark", "openpi_infer"):
        repo = locks["runner"] if key == "openpi_infer" else locks
        folder = root / "nodes" / key
        config = read(folder / "node.json")
        m = config["metadata"]
        lock = locks["nodes"][key]
        check(config["kind"] == "node" and config["name"] == key == m["entrypoint"], key)
        check(config["version"] == m["version"] and m["forge_version"] == 1, key)
        check(
            all(
                lock[k] == m[k]
                for k in ("artifact_id", "artifact_type", "entrypoint", "version", "platform", "arch")
            ),
            key,
        )
        check(
            m["artifact_type"] == "directory_tar_gz"
            and m["platform"] == "linux"
            and m["arch"] == "x86_64",
            key,
        )
        check(
            m["node_type"] in {"operator", "other"}
            and re.fullmatch(m["node_type"] + r"-[a-z0-9-]+", m["repository"]),
            key,
        )
        check(
            m["github_url"] == repo["source"]
            and re.fullmatch(r"https://github.com/[\w.-]+/[\w.-]+", m["github_url"]),
            key,
        )
        check(
            m["source"]
            == dict(ref_type="commit", ref=repo["commit"], commit_sha=repo["commit"], path=".")
            and re.fullmatch("[0-9a-f]{40}", repo["commit"]),
            key,
        )
        if key == "openpi_infer":
            check(
                m["node_type"] == "operator"
                and m["repository"] == "operator-openpi-runner"
                and lock["sha256"] == repo["sha256"],
                "Runner lock",
            )
        data = archive_entries(relative(folder, config["bundle"]), lock["sha256"])
        check(all(k.startswith(key + "/") for k in data) and data[key + "/" + key][1] == 0o755, key)
        print("Verified", key, lock["sha256"])
    print("Verified Skill", locks["skill"]["sha256"])
    if require_video and (root / "review/workflow/audit.json").is_file():
        verify_workflow(root, spec, manifest, archive)
    elif require_video:
        proof = read(root / "review/evidence.json")
        (evidence,) = spec["evidence"]
        check(proof["bound_sha256"] == sha(archive), "Package binding")
        check(
            evidence["profile"] in manifest["profiles"] and evidence["profile"] == proof["profile"],
            "Profile",
        )
        check(
            all(
                evidence.get(k)
                for k in ("core_version", "environment", "task_goal", "success_description")
            ),
            "Evidence fields",
        )
        movie = relative(skill, evidence["path"])
        check(
            sha(movie) == proof["video_sha256"] and proof["benchmark_status"] == "succeeded",
            "Video hash or invocation",
        )
        stream = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-count_frames",
                    "-show_entries",
                    "stream=nb_read_frames,r_frame_rate,width,height",
                    "-of",
                    "json",
                    str(movie),
                ]
            )
        )["streams"][0]
        check(
            (int(stream["nb_read_frames"]), stream["r_frame_rate"], stream["width"], stream["height"])
            == (proof["steps"], "20/1", 448, 224),
            "Video stream",
        )
        check(
            proof["homes"] >= 1 and proof["steps"] in (4000, 6000) and proof["score_matches"],
            "Declared benchmark goal",
        )
        check(
            sha(root / "review/metrics.json") == proof["score_matches"]["metrics.json"]["original"]
            and all(
                proof["score_matches"][k]["byte_identical"]
                for k in ("metrics.json", "metrics_trace.jsonl")
            ),
            "Re-score",
        )
        review = root / "review"
        for name in ("metrics_trace.jsonl", "metrics_evidence.json"):
            check(sha(review / name) == proof["score_matches"][name]["original"], name)
        metrics = read(review / "metrics.json")
        homes = read(review / "home_events.json")
        check(
            metrics["success"] is proof["robot_success"]
            and metrics["objects"] == proof["objects"]
            and metrics["returned"] == proof["homes"]
            and metrics["steps"] == proof["steps"]
            and proof["decisions"] == proof["steps"] // 10
            and proof["diagnostic"] is True
            and proof["suite"] == "agent40"
            and proof["seed"] == 42
            and proof["model"]["variant"] == "MIX"
            and proof["source_commit"] == locks["commit"],
            "Episode result",
        )
        check(
            homes
            and all(event["kind"] == "home" and event["home"] for event in homes)
            and homes[0]["step"] == proof["first_return"]["step"]
            and 1 <= homes[0]["step"] <= proof["steps"],
            "First verified return",
        )
        check(
            proof["video_bytes"] == movie.stat().st_size
            and all(evidence[key] == proof[key] for key in ("core_version", "environment")),
            "Video metadata",
        )
        print("Verified recording", proof["video_sha256"], "robot success", proof["robot_success"])
    print("Offline package checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path, nargs="?", default=Path(__file__).resolve().parent)
    parser.add_argument("--packages-only", action="store_true")
    args = parser.parse_args()
    verify(args.workspace, not args.packages_only)
