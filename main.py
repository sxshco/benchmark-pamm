"""PAMM benchmark.controller with deterministic one-observation/one-action pacing."""

import json
import os
import time
import traceback

import numpy as np
import pyarrow as pa
from benchmark.scripts.eval_policy import atomic_json
from forge_msgs import Image, JointCommand, JointState, PolicyCommand, PolicyCommandStatus

from _core.batch import Batch
from _core.contract import ACTION, CAMERAS, ROOT, STATE, check_frame, policy_id
from bench_tool.descriptor import BENCH_DESCRIPTOR, tool_error
from bench_tool.endpoints import BenchmarkEndpoint
from bench_tool.service import Service


class BenchmarkNode:
    def __init__(self, node, variant):
        self.node = node
        self.pid = policy_id(variant)
        self.endpoint = BenchmarkEndpoint(variant)
        self.svc = Service(node, BENCH_DESCRIPTOR, {"describe": self.endpoint, "run": self.endpoint})
        self.current = None
        self.batch = None
        self.deadline = 0

    def command(self, command, key, **data):
        msg = PolicyCommand.from_inputs(policy_id=self.pid, command=command, request_id=key, inputs=data)
        self.node.send_output("policy_command", msg.to_arrow())
        self.deadline = time.monotonic() + 180

    def progress(self):
        state = self.batch.progress()
        atomic_json(
            ROOT / "runtime/progress.json",
            dict(phase="running", invocation_id=self.current.key.invocation_id, **state),
        )
        print("PAMM_PROGRESS", json.dumps(state))
        self.node.send_output("benchmark_status", pa.array([json.dumps(state)]))
        self.endpoint.table.update_details(self.current.key.invocation_id, state)
        self.svc.emit(self.events, "progress", state)

    def advance(self):
        if self.current.stop_requested:
            self.finish("stopped")
        elif self.batch.next_scene():
            b = self.batch
            self.waiting = "reset_scene"
            self.command("set_instruction", b.key, instruction=b.adapter.current_instruction())
            self.command("reset_scene", b.key, seed=b.seed)
            self.progress()
        else:
            self.finish("completed")

    def publish(self):
        b = self.batch
        frame = b.adapter.frame(b.obs)
        check_frame(frame)
        meta = {"episode": b.key, "frame_id": b.step}
        self.node.send_output(
            "proprio_state", JointState.from_np(frame["observation/state"], STATE).to_arrow(), meta
        )
        for port, key in CAMERAS.items():
            self.node.send_output(port, Image.from_numpy(frame[key], "rgb8").to_arrow(), meta)
        self.waiting = "action"
        self.deadline = time.monotonic() + 180

    def finish(self, phase, error=None):
        if not self.current:
            return
        item = self.current
        inv = item.key.invocation_id
        b = self.batch
        result = {}
        try:
            if b:
                phase, result = b.finish(phase, error)
                error = result.get("failure_summary") or error
        except Exception as e:
            traceback.print_exc()
            phase, error = "failed", str(e)
        finally:
            if b:
                b.close()
            self.batch = self.current = None
        if not result:
            result = dict(
                run_id=inv,
                status="failed",
                completed_episodes=0,
                total_episodes=item.plan["plan"]["total_episodes"],
                success_rate=None,
                result_file="",
                failure_summary=error,
            )
        self.endpoint.table.finish(
            inv,
            phase,
            outputs=result,
            error=tool_error("BENCH_RUN_FAILED", error or "PAMM failed") if phase == "failed" else None,
        )
        kind = {"completed": "executor_completed", "failed": "executor_failed", "stopped": "stopped"}[
            phase
        ]
        atomic_json(ROOT / "runtime/progress.json", dict(phase=phase, invocation_id=inv, **result))
        print("PAMM_FINISHED", json.dumps(result))
        self.svc.emit(self.events, kind, {"invocation_id": inv, **result})
        self.node.send_output("benchmark_result", pa.array([json.dumps(result)]))
        self.command("stop", inv)

    def receive(self, ev):
        try:
            name = ev["id"]
            if self.endpoint.pending is not None:
                self.current, self.events = self.endpoint.pending
                self.endpoint.pending = None
                item = self.current
                self.endpoint.table.mark_running(item.key.invocation_id)
                self.batch = Batch(
                    item.plan["plan"], item.key.invocation_id, item.plan["args"].get("resume_id")
                )
                self.waiting = "start"
                self.command("start", item.key.invocation_id)
                return
            if not self.current:
                return
            b = self.batch
            if name == "tick":
                if time.monotonic() > self.deadline:
                    raise TimeoutError("Policy timeout during " + self.waiting)
                return
            if name == "policy_command_status":
                st = PolicyCommandStatus.from_arrow(ev["value"])
                if st.policy_id != self.pid or st.request_id not in (
                    self.current.key.invocation_id,
                    getattr(b, "key", None),
                ):
                    return
                if st.status in ("rejected", "error"):
                    raise RuntimeError(st.message)
                if st.status != "done" or st.command != self.waiting:
                    return
                if st.command == "start":
                    if st.outputs()["policy"] != b.plan["policy"]:
                        raise ValueError("Wrong policy")
                    self.advance()
                elif st.command == "reset_scene":
                    self.publish()
            elif name == "action" and self.waiting == "action":
                meta = ev["metadata"]
                if meta.get("episode") != b.key or meta.get("frame_id") != b.step:
                    return
                cmd = JointCommand.from_arrow(ev["value"])
                if cmd.name != ACTION or len(cmd.position) != 12 or cmd.mode != "position":
                    raise ValueError("action_dim_mismatch or invalid channel order")
                if b.consume(np.asarray(cmd.position, np.float32), meta):
                    self.progress()
                    self.advance()
                else:
                    if b.step % 200 == 0:
                        self.progress()
                    self.publish()
        except Exception as exc:
            traceback.print_exc()
            if self.current:
                self.finish("failed", f"{type(exc).__name__}: {exc}")

    def run(self):
        try:
            self.svc.run(self.receive)
        finally:
            if self.batch:
                self.batch.close()


if __name__ == "__main__":
    from dora import Node

    BenchmarkNode(Node(), os.environ["BP_VARIANT"]).run()
