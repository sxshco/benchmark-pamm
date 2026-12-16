"""Cross-check the installed gateway, episode exports and the independent PAMM re-score."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

import numpy as np
from compare_scores import compare

root = Path(os.environ["BP_ROOT"])
audit = root / "acceptance"
profiles = audit / "profiles"
variants = ("MIX", "F", "C", "G", "S")
tools = {"pamm.benchmark.describe", "pamm.benchmark.run", "pamm.policy"}


def read(path):
    return Path(path).read_text().strip()


def load(path):
    return json.loads(read(path))


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_gateway(path, summary):
    invocation = summary["invocation_id"]
    assert load(path / "run.json")["invocation_id"] == invocation
    assert {t["tool_id"] for t in load(path / "tools.json")["data"]["tools"]} == tools
    endpoint = load(path / (invocation + "-result.json"))["result"]
    assert endpoint["status"] == ("stopped" if summary["status"] == "partial" else "succeeded")
    outputs = load(path / "outputs.json")
    assert endpoint["outputs"] == outputs
    assert all(summary[k] == v for k, v in outputs.items())
    policy = load(path / "policy.json")["invocation_id"]
    stopped = load(path / (policy + "-result.json"))["result"]
    assert stopped["status"] == "stopped"
    assert stopped["outputs"]["policy_id"] == summary["plan"]["policy"]["policy_id"]
    return dict(
        receipts=str(path.relative_to(root)),
        run_id=summary["run_id"],
        invocation_id=invocation,
        policy_session=policy,
        status=summary["status"],
        result_file=summary["result_file"],
    )


def check_episode(path, variant):
    report = load(path / "report.json")
    m = load(path / "metrics.json")
    tr = path / "trajectory"
    manifest = load(tr / "manifest.json")
    assert report["metrics"] == m and report["policy"]["variant"] == variant
    assert report["initial_state_id"] == manifest["initial_state_id"] == m["initial_state_id"]
    suite = report["suite"]
    assert suite in ("agent40", "seen161")
    row = load(root / f"upstream/PAMM/benchmark/suites/{suite}.json")["requests"][report["task_id"]]
    assert (
        row["id"] == report["request"]
        and row["config"]["expected_initial_state_id"] == m["initial_state_id"]
    )
    assert row["config"]["expected_room_identity"] == report["room_identity"]
    n = report["steps"]
    assert n == manifest["frames"] == report["control_messages"] == m["steps"]
    assert report["decisions"] == (n + 9) // 10
    assert report["success"] == m["success"] == manifest["success"]
    assert sum(1 for _ in (path / "metrics_trace.jsonl").open()) == n
    for artifact in manifest["artifacts"].values():
        f = tr / artifact["relative_path"]
        assert artifact["bytes"] == f.stat().st_size and artifact["sha256"] == sha(f)
    movie = path / "rollout.mp4"
    probe = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-count_frames",
                "-show_entries",
                "stream=width,height,r_frame_rate,duration,nb_read_frames",
                "-of",
                "json",
                str(movie),
            ]
        )
    )["streams"][0]
    assert probe["r_frame_rate"] == "20/1" and int(probe["nb_read_frames"]) == n
    assert (probe["width"], probe["height"]) == (448, 224)
    with np.load(tr / "trajectory.npz", allow_pickle=False) as arrays:
        assert arrays["action"].shape == (n, 12) and arrays["state"].shape == (n, 20)
        assert np.isfinite(arrays["action"]).all() and np.isfinite(arrays["state"]).all()
    # Read just the headers of the two compressed image arrays.
    with zipfile.ZipFile(tr / "trajectory.npz") as z:
        for name in ("image", "wrist_image"):
            with z.open(name + ".npy") as stream:
                assert np.lib.format.read_magic(stream) == (1, 0)
                shape, _, dtype = np.lib.format.read_array_header_1_0(stream)
                assert shape == (n, 224, 224, 3) and dtype == np.uint8
    fields = (
        "request",
        "task_id",
        "group",
        "prompt",
        "target",
        "max_steps",
        "steps",
        "policy_seed",
        "initial_state_id",
        "decisions",
        "success",
        "end_reason",
        "homes",
        "objects",
        "takes",
        "diagnostic",
        "severe_events",
        "clipped_components",
        "reset_seconds",
        "rollout_seconds",
        "inference_seconds",
    )
    return dict(
        **{k: report[k] for k in fields},
        video=probe,
        video_sha256=sha(movie),
        artifacts=manifest["artifacts"],
        directory=str(path.relative_to(root)),
        mean_ms_per_decision=1000 * report["inference_seconds"] / report["decisions"],
        metrics=m,
    )


def parity():
    model = load(audit / "models.json")
    assert model["count"] == 87
    assert set(read(audit / "weights.log").splitlines()) == {k + ": OK" for k in model["files"]}
    checks = {}
    for v in variants:
        path = root / "runs/parity" / v
        r = load(path / "result.json")
        assert r["variant"] == v and r["revision"] == model["revision"]
        assert r["input_sha256"] == sha(root / "resources/observation.npz")
        with np.load(path / "actions.npz", allow_pickle=False) as actions:
            a, b = actions["official"], actions["transport"]
            assert a.shape == b.shape == (10, 12) and np.isfinite(b).all()
            error = float(np.max(np.abs(a - b)))
            assert error == r["max_abs_error"] and error <= 1e-6
        checks[v] = r
    return checks


def profile_checks():
    smoke = {}
    for v in variants:
        s = load(profiles / (v + ".json"))
        assert s["status"] == "succeeded" and s["completed_episodes"] == s["total_episodes"]
        assert s["plan"]["max_steps"] == 20 and s["plan"]["policy"]["variant"] == v
        gateway = Path(read(profiles / (v + ".path")))
        info = check_gateway(gateway, s)
        ready = read(profiles / (v + "-ready.log"))
        assert all(f"Tool context {tool}: ready" in ready for tool in tools)
        episodes = [
            check_episode(Path(s["result_file"]).parent / e["request"], v) for e in s["episodes"]
        ]
        assert all(e["diagnostic"] and e["steps"] == 20 and e["decisions"] == 2 for e in episodes)
        assert all(v == "MIX" or e["target"] == v for e in episodes)
        info.update(episodes=episodes, reused=s["reused"], gpu=read(profiles / (v + ".env")))
        smoke[v] = info
    stopped = load(profiles / "F-partial.json")
    retry = load(profiles / "F.json")
    assert stopped["run_id"] == retry["run_id"] and stopped["status"] == "partial"
    assert stopped["completed_episodes"] == retry["reused"] == 1 and retry["completed_episodes"] == 2
    assert stopped["episodes"][0] == retry["episodes"][0]
    partial = check_gateway(Path(read(profiles / "F-partial.path")), stopped)
    catalogs = {}
    directory = Path(read(profiles / "MIX.path"))
    for name, count in (("agent40", 40), ("seen161", 644)):
        raw = root / f"upstream/PAMM/benchmark/suites/{name}.json"
        data = load(directory / (name + ".json"))
        assert len(data["tasks"]) == count and data["catalog_sha256"] == sha(raw)
        for i, (row, task) in enumerate(zip(load(raw)["requests"], data["tasks"], strict=True)):
            assert (task["task_id"], task["request"], task["max_steps"]) == (
                i,
                row["id"],
                row["config"]["max_steps"],
            )
        catalogs[name] = dict(requests=count, sha256=sha(raw))
    return smoke, partial, catalogs


def formal_check(path):
    s = load(path)
    assert s["plan"]["task_ids"] == [0] and s["plan"]["max_steps"] is None
    assert s["status"] == "succeeded" and s["completed_episodes"] == 1
    (gateway,) = [g.parent for g in (audit / "gateway").glob("*/" + s["invocation_id"] + "-result.json")]
    info = check_gateway(gateway, s)
    episode = path.parent / s["episodes"][0]["request"]
    e = check_episode(episode, "MIX")
    assert (
        not e["diagnostic"] and e["max_steps"] == 14000 and e["metrics"] == s["episodes"][0]["metrics"]
    )
    assert e["steps"] == 14000 or e["end_reason"] != "step_limit"
    assert s["success_rate"] == float(e["success"])
    hashes = compare(episode, audit / "rescore")
    info.update(
        episode=e, rescore=hashes, elapsed_s=s["elapsed_s"], SR=s["success_rate"], upstream=s["upstream"]
    )
    return info


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("summary", type=Path)
    parser.add_argument("--formal-only", action="store_true")
    parser.add_argument("--with-cold-start", action="store_true")
    args = parser.parse_args()
    formal = formal_check(args.summary.resolve())
    results = dict(
        verified_at=datetime.now().astimezone().isoformat(),
        root=str(root),
        formal=formal,
        parity=parity(),
    )
    if not args.formal_only:
        smoke, partial, catalogs = profile_checks()
        results.update(smoke=smoke, stop=partial, catalogs=catalogs)
        if args.with_cold_start:
            cold = load(audit / "seen161.json")
            assert cold["status"] == "succeeded" and cold["plan"]["suite"] == "seen161"
            assert cold["completed_episodes"] == cold["total_episodes"] == 1
            gateway_id = cold["invocation_id"] + "-result.json"
            (gateway,) = (item.parent for item in (audit / "gateway").glob("*/" + gateway_id))
            info = check_gateway(gateway, cold)
            case = Path(cold["result_file"]).parent / cold["episodes"][0]["request"]
            info["episode"] = check_episode(case, "MIX")
            assert info["episode"]["steps"] == 20 and info["episode"]["diagnostic"]
            results["seen161_cold_start"] = info
        formal_npz = root / formal["episode"]["directory"] / "trajectory/trajectory.npz"
        smoke_npz = root / smoke["MIX"]["episodes"][0]["directory"] / "trajectory/trajectory.npz"
        with np.load(formal_npz, allow_pickle=False) as a, np.load(smoke_npz, allow_pickle=False) as b:
            results["mix_prefix_max_abs_error"] = {
                k: float(np.abs(a[k][:20] - b[k]).max()) for k in ("state", "action")
            }
        results["tests"] = {
            k: read(audit / (k + "-tests.log")).splitlines()[-1] for k in ("adapter", "upstream")
        }
        assert all("passed" in x and "failed" not in x for x in results["tests"].values())
        for label, folder in (("build", root / "dist"), ("formal_build", audit / "formal-build")):
            results[label] = {}
            for line in read(folder / "SHA256SUMS").splitlines():
                digest, f = line.split()
                actual = root / "dist" / f if f.startswith("gateway-") else folder / f
                assert sha(actual) == digest
                results[label][f] = digest
        results["host_versions"] = {
            k: v
            for k, v in load(audit / "environments.json")["paos"]["packages"].items()
            if k in ("phyagentos-ai", "dora-rs", "forge-msgs", "forge-tool", "pyarrow")
        }
        results["weights"] = {k: v for k, v in load(audit / "models.json").items() if k != "files"}
        samples = re.findall(r"\d+,\s+(\d+)\|", read(audit / "formal-gpu.log"))
        results["sampled_policy_peak_mib"] = max(map(int, samples), default=None)
        results["formal_gpu"] = read(audit / "formal-devices.env")
    out = audit / ("formal.json" if args.formal_only else "acceptance.json")
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    print("Verified", out)


if __name__ == "__main__":
    main()
