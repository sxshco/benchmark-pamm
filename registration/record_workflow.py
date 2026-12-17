"""Capture the live benchmark monitor for a separate, fixed 200-step evaluation check."""

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
from importlib.metadata import version
from pathlib import Path

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import QApplication, QGridLayout, QLabel, QPlainTextEdit, QWidget

R = Path(os.environ["BP_ROOT"])
src = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(src / "scripts"))
from audit import check_episode, check_gateway, load, sha  # noqa: E402
from compare_scores import compare  # noqa: E402
from prepare_registration import local_install  # noqa: E402

reg = R / "registration/pamm-0.2.0"
out = Path(sys.argv[1]).resolve()
out.mkdir(mode=0o700, parents=True, exist_ok=False)
log = out / "run.log"
os.chdir(R)
env = os.environ.copy()
for k in ("QT_QPA_PLATFORM", "PYTHONPATH", "XDG_RUNTIME_DIR", "QT_PLUGIN_PATH"):
    env.pop(k, None)
messages = queue.Queue()


def emit(what, value):
    messages.put((what, value))


def event(value):
    emit("event", value)


def cmd(argv, callback=None):
    with (
        log.open("a") as f,
        subprocess.Popen(
            argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
        ) as p,
    ):
        for line in p.stdout:
            f.write(line)
            f.flush()
            if callback:
                callback(line.strip())
    if p.returncode:
        raise subprocess.CalledProcessError(p.returncode, argv)


def task():
    try:
        locks = load(reg / "locks.json")
        cmd([sys.executable, str(src / "registration/verify.py"), str(reg), "--packages-only"])
        gateway = R / "registry-deps/gateway-1.1.0-linux-x86_64.tar.gz"
        local_install(reg, gateway)
        bundle = reg / "skill/artifacts/pamm-0.2.0.tar.gz"
        digest = sha(bundle)
        assert locks["skill"]["sha256"] == digest
        cmd(["paos", "skill", "install", "--local", str(bundle), "--yes"])
        cmd(
            [
                "diff",
                "-qr",
                "-x",
                "archive-manifest.json",
                str(reg / "skill/source"),
                str(Path.home() / ".PhyAgentOS/skills/pamm"),
            ]
        )
        emit("hash", digest)
        event("Core " + version("phyagentos-ai") + " verified pamm 0.2.0 + 3 dependencies")
        event(
            "openpi_infer "
            + locks["nodes"]["openpi_infer"]["version"]
            + "  /  "
            + locks["nodes"]["openpi_infer"]["sha256"][:16]
        )
        emit("phase", "Starting pi05 on PhyAgentOS")
        seen = {}

        def watch(line):
            k, _, v = line.partition(" ")
            if k == "RECEIPTS":
                seen["path"] = Path(v)
                event("ForgeToolClient connected to Gateway")
            elif k == "CATALOG":
                suite, n, model = v.split()
                event(f"pamm.benchmark.describe  {suite}  {n} requests")
            elif k == "RUN":
                seen["id"] = v.split()[0]
                emit("call", seen["id"])
                event("pamm.benchmark.run   agent40 / 00   seed 42")
                emit("phase", "Running RoboCasa with MIX")
            elif k == "SUMMARY":
                seen["summary"] = Path(v)
                event("Gateway returned summary.json")
            elif k == "PROGRESS":
                p = json.loads(v)
                if "step" in p:
                    event(f"step {p['step']} / 200   decisions {p.get('decisions', 0)}")
            elif k == "RESULT":
                result = json.loads(v)["result"]
                event("Gateway  " + result["status"] + "  " + result["outputs"].get("policy_id", ""))
            elif v.startswith("Skill pamm") or line.startswith("Tool context pamm."):
                event(line.replace("✓", "").strip()[:64])
            elif " gateway-" in line:
                parts = line.split()
                if len(parts) >= 3:
                    event(parts[1][:17] + "   " + parts[2])

        try:
            cmd(
                [
                    "bash",
                    str(src / "scripts/evaluate.sh"),
                    "pi05",
                    "--suite",
                    "agent40",
                    "--task-ids",
                    "0",
                    "--seed",
                    "42",
                    "--max-steps",
                    "200",
                    "--video",
                    "--verify-catalogs",
                ],
                watch,
            )
        finally:
            cmd(["bash", str(src / "scripts/dora-service.sh"), "stop"])
        summary = load(seen["summary"])
        assert seen["id"] == summary["invocation_id"]
        gw = check_gateway(seen["path"], summary)
        assert gw["status"] == "succeeded" and summary["completed_episodes"] == 1
        catalog = {n: load(seen["path"] / (n + ".json"))["num_tasks"] for n in ("agent40", "seen161")}
        assert catalog == dict(agent40=40, seen161=644)
        episode = seen["summary"].parent / summary["episodes"][0]["request"]
        row = check_episode(episode, "MIX")
        assert row["steps"] == 200 and row["decisions"] == 20 and row["diagnostic"]
        assert row["metrics"] == summary["episodes"][0]["metrics"]
        assert row["task_id"] == 0 and summary["plan"]["seed"] == 42
        emit("stats", row)
        emit("video", episode / "rollout.mp4")
        event("Read 200 camera pairs, states and action vectors")
        emit("phase", "Recomputing official PAMM scores")
        cmd(["bash", str(src / "scripts/rescore.sh"), str(episode), str(out / "rescore")])
        replay = compare(episode, out / "rescore")
        assert all(replay[n]["byte_identical"] for n in ("metrics.json", "metrics_trace.jsonl"))
        for name in ("metrics.json", "metrics_trace.jsonl", "rollout.mp4"):
            shutil.copyfile(episode / name, out / name)
        audit = dict(
            kind="benchmark_workflow",
            node_locks=locks["nodes"],
            profile="pi05",
            core_version=version("phyagentos-ai"),
            catalog=catalog,
            run_id=summary["run_id"],
            invocation_id=summary["invocation_id"],
            suite="agent40",
            task_id=0,
            seed=42,
            model=summary["plan"]["policy"],
            diagnostic=True,
            steps=row["steps"],
            decisions=row["decisions"],
            robot_success=row["success"],
            homes=row["homes"],
            objects=row["objects"],
            end_reason=row["end_reason"],
            bound_sha256=digest,
            benchmark_status=gw["status"],
            score_matches=replay,
            rollout_sha256=sha(out / "rollout.mp4"),
            trajectory=row["artifacts"],
        )
        (out / "audit.partial").write_text(json.dumps(audit, indent=2) + "\n")
        event("metrics.json      SHA-256 identical")
        event("metrics_trace     200/200 rows identical")
        emit("result", audit)
        emit("phase", "Evaluation and re-score verified")
        event("Gateway + trajectory + official scores verified")
        emit("end", 0)
    except Exception:
        traceback.print_exc()
        emit("phase", "Verification error")
        emit("end", 1)


app = QApplication([])
win = QWidget()
win.setWindowTitle("PAMM / PhyAgentOS")
win.setFixedSize(1280, 800)
win.setStyleSheet("QWidget {background:#0c1d25;color:#e1edf1;font: 17px 'DejaVu Sans'}")
layout = QGridLayout(win)
layout.setContentsMargins(34, 24, 34, 24)
layout.setHorizontalSpacing(24)
layout.setVerticalSpacing(11)


def label(s, r, c, n=1, style=""):
    x = QLabel(s)
    x.setStyleSheet(style)
    layout.addWidget(x, r, c, 1, n)
    return x


mint = "color:#78dfbf;font-weight:bold;"
label("PAMM   0.2.0    /    OPENPI RUNNER   0.1.0", 0, 0, style=mint)
clock = label("", 0, 1, style="font-family:'DejaVu Sans Mono';color:#b8d6df")
clock.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
phase = label("Checking the installed artifacts", 1, 0, 2, "font-size:31px;font-weight:bold;")
label("Goal    Verify both catalogs, run 200 control steps and reproduce the official scores.", 2, 0, 2)
hashlabel = label(
    "Skill SHA-256     checking archive", 3, 0, 2, "font:16px 'DejaVu Sans Mono';color:#9fc5d3;"
)
label("GATEWAY EVENTS", 4, 0, style=mint)
preview = label("CAMERA EXPORT", 4, 1, style=mint)
logs = QPlainTextEdit()
logs.setReadOnly(True)
logs.setMaximumBlockCount(16)
logs.setStyleSheet("font:16px 'DejaVu Sans Mono';padding:10px;background:#122d3a;border:0;")
layout.addWidget(logs, 5, 0, 3, 1)
logs.setFixedSize(644, 446)
camera = label("Waiting for rollout.mp4", 5, 1, style="background:#162f3e;color:#b6d0db;")
camera.setFixedSize(544, 272)
camera.setAlignment(Qt.AlignCenter)
stats = label("agent40   /   Case 00   /   seed 42\npi05   /   MIX   /   diagnostic", 6, 1)
stats.setFixedHeight(82)
res = label("Official re-score pending", 7, 1, style=mint)
res.setWordWrap(True)
res.setFixedHeight(58)
call = label("pamm.benchmark.run", 8, 0, 2, "font:16px 'DejaVu Sans Mono';color:#9fc5d3;")
win.show()
app.processEvents()
screen = win.screen()
wid = int(win.winId())
assert screen.grabWindow(wid).size() == win.size()
ff = subprocess.Popen(
    [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1280x800",
        "-r",
        "10",
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-crf",
        "18",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out / "workflow.mp4"),
    ],
    stdin=subprocess.PIPE,
)
start = time.monotonic()
player = None
frames = 0
stop = None
status = 1
lines = []


def tick():
    global player, frames, stop, status
    while not messages.empty():
        what, data = messages.get_nowait()
        if what == "event":
            shown = time.strftime("%H:%M:%S") + "  " + data
            logs.appendPlainText(shown)
            lines.append(shown)
        elif what == "hash":
            hashlabel.setText("Skill SHA-256     " + data)
        elif what == "call":
            call.setText("pamm.benchmark.run     " + data)
        elif what == "phase":
            phase.setText(data)
        elif what == "video":
            player = subprocess.Popen(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-i",
                    str(data),
                    "-vf",
                    "fps=10",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ],
                stdout=subprocess.PIPE,
            )
            preview.setText("ROLLOUT.MP4     /     ORIGINAL CAMERA REPLAY")
        elif what == "stats":
            stats.setText(
                f"{data['steps']} control steps    /    {data['decisions']} decisions\nRobot success = {str(data['success']).lower()}    /    {data['homes']} of {data['objects']} returned\n{data['end_reason']}    /    PS {data['metrics']['paper']['PS']:.1%}    PC {data['metrics']['paper']['PC']:.1%}"
            )
        elif what == "result":
            res.setText(
                f"Benchmark: {data['benchmark_status']}    /    Metrics match\nCatalogs: 40 + 644    /    200 verified frames"
            )
        elif what == "end":
            status, stop = data, time.monotonic() + 12
    if player is not None:
        buf = player.stdout.read(448 * 224 * 3)
        if buf:
            img = QImage(buf, 448, 224, QImage.Format_RGB888)
            camera.setPixmap(
                QPixmap.fromImage(img).scaled(544, 272, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        else:
            if player.wait() != 0:
                raise RuntimeError("Camera decode")
            player = None
    elapsed = time.monotonic() - start
    clock.setText(time.strftime("%Y-%m-%d   %H:%M:%S    %Z") + f"    {elapsed:6.1f} s")
    win.repaint()
    image = screen.grabWindow(wid).toImage().convertToFormat(QImage.Format_RGB888)
    ff.stdin.write(image.bits().asstring(image.byteCount()))
    frames += 1
    if stop and player is None and time.monotonic() >= stop:
        app.exit(status)


timer = QTimer()
timer.setTimerType(Qt.PreciseTimer)
timer.timeout.connect(tick)
timer.start(100)
QTimer.singleShot(1000, lambda: threading.Thread(target=task, daemon=True).start())
status = app.exec()
ff.stdin.close()
assert ff.wait() == 0
(out / "events.txt").write_text("\n".join(lines) + "\n")
if status == 0:
    draft = out / "audit.partial"
    a = load(draft)
    a.update(
        video_sha256=sha(out / "workflow.mp4"),
        frames=frames,
        duration_s=frames / 10,
        wall_seconds=round(time.monotonic() - start, 3),
    )
    draft.write_text(json.dumps(a, indent=2) + "\n")
    draft.replace(out / "audit.json")
print("Monitor exit", status, frames, flush=True)
sys.exit(status)
