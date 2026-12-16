"""Session-controlled policy, one action for each fresh synchronized observation."""

import os
import traceback

import numpy as np
from forge_msgs import Image, JointCommand, JointState, PolicyCommand, PolicyCommandStatus

from _core.contract import ACTION, CAMERAS, STATE
from bench_tool.service import Service

from .model import ChunkPolicy
from .session import DESCRIPTOR, PolicySession


class PolicyNode:
    def __init__(self, node, policy):
        self.node = node
        self.policy = policy
        self.id = policy.info["policy_id"]
        self.session = PolicySession(policy_id=self.id)
        self.session.bind_stop_hook(self.clear)
        self.clear()

    def clear(self):
        self.policy.clear()
        self.episode = None
        self.frame = {}
        self.prompt = None
        self.started = False

    def status(self, command, key, status, message=""):
        msg = PolicyCommandStatus.from_outputs(
            policy_id=self.id,
            command=command,
            request_id=key,
            status=status,
            message=message,
            outputs={"policy": self.policy.info, "decisions": self.policy.decisions},
        )
        self.node.send_output("policy_command_status", msg.to_arrow())

    def command(self, cmd):
        if cmd.policy_id != self.id:
            raise ValueError("Policy ID mismatch")
        data = cmd.inputs()
        if cmd.command == "stop":
            self.clear()
        elif not self.session.active:
            raise ValueError("Start pamm.policy first")
        elif cmd.command == "start":
            self.clear()
            self.started = True
        elif not self.started:
            raise ValueError("start command required")
        elif cmd.command == "set_instruction":
            self.prompt = data["instruction"]
            self.policy.clear()
            self.frame = {}
            self.episode = None
        elif cmd.command == "reset_scene":
            if not self.prompt:
                raise ValueError("Scene prompt required")
            self.frame = {}
            self.episode = cmd.request_id
            self.policy.reset(data["seed"])
        else:
            raise ValueError(cmd.command)
        self.status(cmd.command, cmd.request_id, "done")

    def receive(self, ev):
        name = ev["id"]
        if name == "tick":
            return
        key = self.episode or ""
        cmd = "inference"
        try:
            if name == "policy_command":
                cm = PolicyCommand.from_arrow(ev["value"])
                cmd, key = cm.command, cm.request_id
                self.command(cm)
                return
            if not self.session.active or self.episode is None:
                return
            meta = ev["metadata"]
            if meta.get("episode") != self.episode or meta.get("frame_id") != self.policy.steps:
                return
            if name in self.frame:
                raise ValueError("Duplicate sensor packet")
            if name == "proprio_state":
                state = JointState.from_arrow(ev["value"])
                if state.name != STATE:
                    raise ValueError("PAMM state order mismatch")
                self.frame[name] = np.asarray(state.position, np.float32)
            elif name in CAMERAS:
                self.frame[name] = Image.from_arrow(ev["value"]).to_numpy().copy()
            else:
                return
            if len(self.frame) != 3:
                return
            obs = {key: self.frame[p] for p, key in CAMERAS.items()}
            obs.update({"observation/state": self.frame["proprio_state"], "prompt": self.prompt})
            self.frame = {}
            action = self.policy.act(obs)
            reply = dict(
                episode=self.episode,
                frame_id=self.policy.steps - 1,
                decisions=self.policy.decisions,
                inference_seconds=self.policy.seconds,
            )
            self.node.send_output("action", JointCommand.from_np(action, ACTION).to_arrow(), reply)
        except Exception as e:
            traceback.print_exc()
            self.status(cmd, key, "error", str(e))
            self.clear()


def main():
    from dora import Node

    node = Node()
    policy = ChunkPolicy(os.environ["BP_VARIANT"])
    print("READY", policy.info)
    runner = PolicyNode(node, policy)
    Service(node, DESCRIPTOR, {"serve": runner.session}).run(runner.receive)


if __name__ == "__main__":
    main()
