"""Each batch owns a locked run directory. Only completed reports become resumable."""

import fcntl
import json
import time
import uuid

import numpy as np
from benchmark.scripts.eval_policy import atomic_json, summarize

from _core.contract import REV, ROOT, episode_seed
from adapters.pamm_adapter import PAMMAdapter


class Batch:
    def __init__(self, plan, invocation, resume_id=None):
        self.plan = plan
        self.invocation = invocation
        self.adapter = PAMMAdapter(plan["suite"], plan["max_steps"])
        self.video = None
        self.lock = None
        self.rows = []
        self.errors = []
        self.sequence = [(idx, r) for r in range(plan["num_runs"]) for idx in plan["task_ids"]]
        self.position = 0
        self.start = time.monotonic()
        kind = "smoke" if plan["max_steps"] is not None else "evaluation"
        self.id = resume_id or uuid.uuid4().hex
        base = ROOT / "runs" / kind / plan["suite"] / plan["policy"]["variant"]
        self.path = base / self.id
        if resume_id and (not (self.path / "run.json").is_file() or self.path.is_symlink()):
            raise ValueError("No matching run to resume")
        self.path.mkdir(parents=True, exist_ok=bool(resume_id))
        self.lock = (self.path / ".lock").open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if resume_id:
                if json.loads((self.path / "run.json").read_text()) != plan:
                    raise ValueError("The resume plan differs from the original")
            else:
                atomic_json(self.path / "run.json", plan)
        except Exception:
            self.lock.close()
            raise
        self.reused = 0

    def close_scene(self):
        try:
            if self.video is not None:
                self.video.close()
        finally:
            self.video = None
            self.adapter.close()

    def close(self):
        try:
            self.close_scene()
        finally:
            if self.lock:
                self.lock.close()

    def next_scene(self):
        self.close_scene()
        while self.position < len(self.sequence):
            idx, trial = self.sequence[self.position]
            self.position += 1
            row = self.adapter.rows[idx]
            key = row["id"] + (f"-r{trial:03d}" if self.plan["num_runs"] > 1 else "")
            self.directory = dst = self.path / key
            completed = dst / "report.json"
            evidence = ["metrics.json", "trajectory/manifest.json", "trajectory/trajectory.npz"]
            if self.plan["video"]:
                evidence.append("rollout.mp4")
            if completed.is_file() and all(
                (dst / f).is_file() and (dst / f).stat().st_size for f in evidence
            ):
                r = json.loads(completed.read_text())
                if r.get("request") != row["id"] or r.get("policy") != self.plan["policy"]:
                    raise ValueError("Incompatible episode receipt")
                if r.get("run_index") != trial or r.get("task_id") != idx:
                    raise ValueError("Mismatched episode index")
                if r.get("metrics") != json.loads((dst / "metrics.json").read_text()):
                    raise ValueError("Inconsistent episode metrics")
                self.rows.append(r)
                self.reused += 1
                continue
            if dst.exists():
                archive = self.path / ".incomplete"
                archive.mkdir(exist_ok=True)
                dst.rename(archive / (key + "-" + uuid.uuid4().hex))
            dst.mkdir()
            self.seed = episode_seed(row, self.plan["seed"] + trial)
            self.index, self.trial = idx, trial
            self.step = 0
            self.decisions = 0
            self.seconds = 0.0
            self.key = uuid.uuid4().hex
            try:
                obs = self.adapter.reset_episode(idx, 0, trial, self.seed)
            except (ValueError, RuntimeError) as exc:
                if "rejected" not in str(exc) and "could not be reproduced" not in str(exc):
                    raise
                self.errors.append(dict(request=row["id"], scene_error=str(exc)))
                atomic_json(dst / "scene_error.json", self.errors[-1])
                self.close_scene()
                continue
            if self.plan["video"]:
                import imageio.v2 as imageio

                self.video = imageio.get_writer(
                    str(dst / "rollout.mp4"), fps=20, macro_block_size=1, output_params=["-threads", "2"]
                )
            self.obs = obs
            return True
        return False

    def consume(self, action, metadata):
        if metadata.get("decisions") != self.step // 10 + 1:
            raise ValueError("Chunk counter mismatch")
        self.decisions = metadata["decisions"]
        self.seconds = float(metadata["inference_seconds"])
        result = self.adapter.step(action)
        self.step += 1
        self.obs = result.obs
        if self.video is not None:
            self.video.append_data(np.concatenate([self.obs["image"], self.obs["wrist_image"]], axis=1))
        if not result.done:
            return False
        report = self.adapter.export(
            self.directory, self.plan["policy"], self.decisions, self.seconds, self.plan
        )
        report.update(
            task_id=self.index,
            run_index=self.trial,
            control_messages=self.step,
            diagnostic=self.plan["max_steps"] is not None,
        )
        self.close_scene()
        atomic_json(self.directory / "report.json", report)
        self.rows.append(report)
        return True

    def progress(self):
        return dict(
            run_id=self.id,
            completed=len(self.rows),
            total=len(self.sequence),
            task_id=getattr(self, "index", None),
            step=getattr(self, "step", 0),
            decisions=getattr(self, "decisions", 0),
            elapsed_s=round(time.monotonic() - self.start, 2),
        )

    def finish(self, phase, error=None):
        self.close_scene()
        summary = summarize(self.path)
        summary["scene_errors"] = self.errors
        if self.errors and phase == "completed":
            error = "Some catalog initializations failed"
            phase = "failed"
        terminal = {"completed": "succeeded", "failed": "failed", "stopped": "stopped"}[phase]
        if self.rows and (phase == "stopped" or self.errors):
            terminal = "partial"
        rate = summary["groups"].get("all", {}).get("success_rate")
        result = dict(
            run_id=self.id,
            status=terminal,
            completed_episodes=len(self.rows),
            total_episodes=len(self.sequence),
            success_rate=rate,
            result_file=str(self.path / "summary.json"),
            failure_summary=error,
        )
        summary.update(
            **result,
            invocation_id=self.invocation,
            plan=self.plan,
            reused=self.reused,
            elapsed_s=time.monotonic() - self.start,
            upstream=REV,
            episodes=[
                {
                    k: r[k]
                    for k in ("request", "group", "task_id", "run_index", "success", "steps", "metrics")
                }
                for r in self.rows
            ],
        )
        atomic_json(self.path / "summary.json", summary)
        return phase, result
