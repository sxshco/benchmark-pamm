"""Collect proof from one exact local benchmark run, retaining the episode outcome."""

import argparse
import json
import platform
import shutil
import subprocess
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

from audit import check_episode, check_gateway, load
from compare_scores import compare
from prepare_registration import GATEWAY, VERSION, R, digest, save


def require(value, message):
    if not value:
        raise ValueError(message)


def verify_install(folder, locks, log):
    home = Path.home() / ".PhyAgentOS/skills/pamm"
    for path in (folder / "skill/source").rglob("*"):
        if path.is_file() and path.name != "archive-manifest.json":
            installed = home / path.relative_to(folder / "skill/source")
            require(installed.read_bytes() == path.read_bytes(), path.name)
    values = [locks["skill"], *locks["nodes"].values()]
    for record in values:
        require(record["sha256"] in log, "Missing pre-run SHA")
    require(locks["nodes"]["gateway"] == GATEWAY, "Gateway drift")


def collect(args):
    folder = args.workspace.resolve()
    locks = load(folder / "locks.json")
    events = args.log.read_text()
    verify_install(folder, locks, events)
    s = load(args.summary)
    require(
        s["status"] == "succeeded" and s["completed_episodes"] == s["total_episodes"] == 1,
        "Benchmark outcome",
    )
    require(s["run_id"] in events and s["invocation_id"] in events, "Invocation linkage")
    require(
        s["plan"]["suite"] == "agent40" and s["plan"]["task_ids"] == [0] and s["plan"]["seed"] == 42,
        "Case",
    )
    (receipt,) = (
        f.parent for f in (R / "acceptance/gateway").glob("*/" + s["invocation_id"] + "-result.json")
    )
    session = check_gateway(receipt, s)
    episode = args.summary.parent / s["episodes"][0]["request"]
    result = check_episode(episode, "MIX")
    steps = s["plan"]["max_steps"]
    require(
        steps in (4000, 6000)
        and f"seed 42, pi05, {steps} steps:" in events
        and result["steps"] == result["max_steps"] == steps
        and result["decisions"] == steps // 10
        and result["diagnostic"],
        "Budget",
    )
    metrics = result["metrics"]
    require(s["episodes"][0]["metrics"] == metrics, "Summary metrics")
    require(
        result["homes"] >= 1 and metrics["returned"] >= 1,
        "A real object return is required for this demonstration",
    )
    refs = compare(episode, args.rescore)
    manifest = load(episode / "trajectory/manifest.json")
    home_events = [ev for ev in manifest["physical_events"] if ev["kind"] == "home"]
    require(home_events, "No home event in the official export")
    ev = home_events[0]
    frame = ev["step"]
    obj = manifest["semantic_objects"][ev["obj"]]["asset"]
    video = episode / "rollout.mp4"
    registration = load(folder / "skill/skill.draft.json")
    bundle = folder / "skill" / registration["bundle"]
    require(digest(bundle) == locks["skill"]["sha256"], "Archive drift")
    require(bundle.stat().st_mtime <= video.stat().st_mtime, "Package newer than capture")
    gpu = int((R / "runtime/devices.env").read_text().split("BP_GPU=")[1].split()[0])
    device = subprocess.check_output(
        ["nvidia-smi", "-i", str(gpu), "--query-gpu=name", "--format=csv,noheader"], text=True
    ).strip()
    os_name = platform.freedesktop_os_release()["PRETTY_NAME"]
    environment = f"{os_name} {platform.machine()} / {device} / Python {platform.python_version()} / RoboCasa 1.0.1 / MuJoCo 3.3.1 EGL / Dora {version('dora-rs')} / Forge 1"
    label = "true" if result["success"] else "false"
    evidence = dict(
        path="evidence/pi05-case00.mp4",
        profile="pi05",
        core_version=version("phyagentos-ai"),
        environment=environment,
        task_goal=f"用 MIX 在 agent40 Case 00 完成 {steps:,} 步诊断测评，采集至少一次环境确认的物体归位，导出双视角录像与轨迹并复算评分。",
        success_description=f"测评完成 {steps:,} 步、{steps // 10} 次推理。第 {frame:,} 步环境确认 {obj} 归位。官方复算的指标及逐步记录与原始输出一致。四物体任务归位 {result['homes']}/{result['objects']}，整场 success={label}，结束原因为 {result['end_reason']}。",
    )
    review = folder / "review"
    review.mkdir(exist_ok=True)
    recording = folder / "skill" / evidence["path"]
    require(
        not recording.exists() or digest(recording) == digest(video),
        "Evidence path already bound to another run",
    )
    shutil.copyfile(video, recording)
    for name in ("metrics.json", "metrics_trace.jsonl", "metrics_evidence.json"):
        shutil.copyfile(episode / name, review / name)
    save(review / "home_events.json", home_events)
    registration["evidence"] = [evidence]
    proof = dict(
        kind="local_benchmark_run",
        profile=evidence["profile"],
        core_version=evidence["core_version"],
        environment=environment,
        bound_sha256=digest(bundle),
        video_sha256=digest(recording),
        video_bytes=recording.stat().st_size,
        captured_at=datetime.fromtimestamp(video.stat().st_mtime).astimezone().isoformat(),
        video=result["video"],
        source_commit=locks["commit"],
        pamm_commit=s["upstream"],
        model=s["plan"]["policy"],
        run_id=s["run_id"],
        invocation_id=s["invocation_id"],
        benchmark_status=session["status"],
        request=result["request"],
        suite=s["plan"]["suite"],
        target=result["target"],
        seed=s["plan"]["seed"],
        diagnostic=result["diagnostic"],
        steps=result["steps"],
        decisions=result["decisions"],
        robot_success=result["success"],
        homes=result["homes"],
        objects=result["objects"],
        first_return=dict(asset=obj, step=frame, seconds=frame / 20),
        end_reason=result["end_reason"],
        episode_artifacts=result["artifacts"],
        score_matches=refs,
    )
    save(review / "evidence.json", proof)
    save(folder / "skill/skill.json", registration)
    print(json.dumps(evidence, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--rescore", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, default=R / "registration" / ("pamm-" + VERSION))
    collect(parser.parse_args())
