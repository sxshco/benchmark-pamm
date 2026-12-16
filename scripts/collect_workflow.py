"""Prepare candidate evidence for the benchmark operation with its original camera export."""

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from audit import check_gateway, load, sha

root = Path(os.environ["BP_ROOT"])
repo = Path(__file__).resolve().parents[1]
source = Path(sys.argv[1]).resolve()
reg = root / "registration/pamm-0.1.0"
data = load(source / "audit.json")
skill = load(reg / "skill/skill.draft.json")
archive = reg / "skill" / skill["bundle"]
if sha(archive) != data["bound_sha256"] or sha(source / "workflow.mp4") != data["video_sha256"]:
    raise ValueError("Recording and archive binding")
if (reg / "skill/skill.json").exists() or (reg / "review/workflow").exists():
    raise FileExistsError("Preserve existing evidence and use a fresh workspace")
summary = load(root / "runs/smoke/agent40/MIX" / data["run_id"] / "summary.json")
(receipt,) = (root / "acceptance/gateway").glob("*/" + data["invocation_id"] + "-result.json")
gw = check_gateway(receipt.parent, summary)
if gw["status"] != "succeeded" or gw["run_id"] != data["run_id"]:
    raise ValueError("Gateway result")
gpu = int((root / "runtime/devices.env").read_text().split("BP_GPU=")[1].split()[0])
device = subprocess.check_output(
    ["nvidia-smi", "-i", str(gpu), "--query-gpu=name", "--format=csv,noheader"], text=True
).strip()
env = f"{platform.freedesktop_os_release()['PRETTY_NAME']} {platform.machine()} / {device} / Python {platform.python_version()} / RoboCasa 1.0.1 / MuJoCo 3.3.1 EGL / Dora 0.4.1 / Forge 1 / Gateway 1.1.0"
rating = str(data["robot_success"]).lower()
evidence = dict(
    path="evidence/pi05-workflow.mp4",
    profile=data["profile"],
    core_version=data["core_version"],
    environment=env,
    task_goal="通过 PhyAgentOS 核对 PAMM 两套任务目录，以 MIX 在 agent40 Case 00 完成 200 步诊断，导出双视角录像与轨迹，并用官方评分器复算。",
    success_description=f"目录核对通过，agent40 共 40 条请求，seen161 共 644 条。Gateway 返回 succeeded。完成 200 个控制步和 20 次推理，指标与 200 行逐步评分均与官方复算逐字节一致。机器人归位 {data['homes']}/{data['objects']}，整场 success={rating}，结束原因为 {data['end_reason']}。",
)
skill["evidence"] = [evidence]
# Check the complete candidate in a staging directory before attaching any evidence.
with tempfile.TemporaryDirectory(dir=root / "cache/tmp") as tmp:
    stage = Path(tmp) / "candidate"
    shutil.copytree(reg, stage, ignore=shutil.ignore_patterns("review", "SHA256SUMS", "*.html"))
    folder = stage / "review/workflow"
    folder.mkdir(parents=True)
    for filename in ("audit.json", "events.txt", "metrics.json", "metrics_trace.jsonl", "rollout.mp4"):
        shutil.copyfile(source / filename, folder / filename)
    movie = stage / "skill" / evidence["path"]
    movie.parent.mkdir(exist_ok=True)
    shutil.copyfile(source / "workflow.mp4", movie)
    candidate = stage / "skill/skill.json"
    candidate.write_text(json.dumps(skill, ensure_ascii=False, indent=2) + "\n")
    verifier = repo / "registration/verify.py"
    checked = subprocess.check_output([sys.executable, str(verifier), str(stage)], text=True)
    (reg / "review").mkdir(exist_ok=True)
    shutil.copytree(folder, reg / "review/workflow")
    (reg / "skill/evidence").mkdir(exist_ok=True)
    target = reg / "skill" / evidence["path"]
    with target.open("xb") as fp:
        fp.write(movie.read_bytes())
    shutil.copyfile(verifier, reg / "verify.py")
    shutil.copyfile(candidate, reg / "skill/skill.json")
    (reg / "review/verification.log").write_text(checked)
    print(checked)
