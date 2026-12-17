"""Run inside the simulator environment. These checks do not start a GPU model."""

import asyncio
import json
import sys
from collections import Counter
from types import SimpleNamespace as NS

import numpy as np
import pytest
from forge_msgs import JointState
from forge_tool import ToolEndpointError
from openpi_profiles import profile
from openpi_runner.config import Config
from openpi_runner.model import ChunkPolicy
from openpi_runner.node import PolicyNode

from _core import batch
from _core.adapter import BenchmarkAdapter
from _core.contract import STATE, check_frame, episode_seed
from _core.plan import build_plan, describe
from adapters.pamm_adapter import PAMMAdapter
from bench_tool.endpoints import BenchmarkEndpoint
from main import BenchmarkNode


def test_native_catalogs():
    adapter = PAMMAdapter()
    assert isinstance(adapter, BenchmarkAdapter)
    d = describe("agent40", "MIX")
    assert Counter(r["group"] for r in d["tasks"]) == {"original_test": 20, "mix_seen_selected": 20}
    assert d["tasks"][0]["max_steps"] == 14000
    seen = describe("seen161", "F")
    assert len(seen["tasks"]) == 644
    assert len(set(r["layout_id"] for r in seen["tasks"])) == 161
    assert build_plan({}, "MIX")["max_steps"] is None
    for v in "FCGS":
        planned = build_plan({"suite": "seen161"}, v)
        assert planned["total_episodes"] == 161
        assert {seen["tasks"][i]["target"] for i in planned["task_ids"]} == {v}
    assert build_plan({"task_ids": [1, 0], "target": "all"}, "F")["task_ids"] == [0, 1]
    assert episode_seed(adapter.rows[0], 42) == 3757680443
    assert episode_seed(adapter.rows[0], 43) != 3757680443


@pytest.mark.parametrize(
    "args",
    [
        {"task_ids": []},
        {"task_ids": [0, 0]},
        {"task_ids": [40]},
        {"task_ids": [True]},
        {"init_state_ids": [1]},
        {"init_state_ids": [False]},
        {"seed": -1},
        {"video": 1},
        {"task_ids": [0], "max_steps": 14001},
        {"task_ids": [0], "max_steps": 0},
        {"num_runs": 17},
        {"resume_id": "../escape"},
        {"checkpoint": "untrusted"},
        {"suite": "unknown"},
    ],
)
def test_invalid_plans(args):
    with pytest.raises(ValueError):
        build_plan(args, "MIX")


def test_target():
    with pytest.raises(ValueError):
        build_plan({"task_ids": [1]}, "F")


def test_gripper_mode_and_clip():
    adapter = PAMMAdapter()
    adapter.meta = dict(dimension=12, mode_index=11, splits=dict(right_gripper=(6, 7)), low=-1, high=1)
    adapter.clipped = 0
    received = []

    def step(x):
        received.append(x)
        return {}, 0.0, False, True, {"success": False}

    adapter.env = NS(step=step)
    x = np.zeros(12)
    x[0] = 2
    x[6] = -0.005
    out = adapter.step(x)
    assert out.done and not out.success and adapter.clipped == 1
    assert received[0][[0, 6, 11]].tolist() == [1, -1, 1]
    for bad in (np.zeros(11), np.full(12, np.nan)):
        with pytest.raises(ValueError):
            adapter.step(bad)
    assert len(received) == 1


def frame():
    return {
        "observation/image": np.zeros((224, 224, 3), np.uint8),
        "observation/wrist_image": np.ones((224, 224, 3), np.uint8),
        "observation/state": np.zeros(20, np.float32),
        "prompt": "tidy the island",
    }


def test_chunk_reset(monkeypatch):
    monkeypatch.setitem(sys.modules, "jax", NS(random=NS(key=int)))
    calls = []

    def infer(obs):
        calls.append(obs)
        return {"actions": np.full((10, 12), len(calls))}

    runner = ChunkPolicy(Config(**profile("C")), NS(infer=infer, _rng=None))
    obs = frame()

    def step():
        return runner.act(
            obs["observation/state"],
            {port: obs[name] for port, name in runner.config.image_inputs.items()},
            obs["prompt"],
        )

    with pytest.raises(RuntimeError):
        step()
    runner.reset(3)
    for _ in range(10):
        assert step()[0] == 1
    assert step()[0] == 2
    assert runner.decisions == 2 and runner.steps == 11
    runner.reset(4)
    assert step()[0] == 3 and runner.decisions == 1 and runner.model._rng == 4
    runner.reset(5)
    runner.model.infer = lambda _: {"actions": np.full((10, 12), np.nan)}
    with pytest.raises(ValueError):
        step()
    assert len(runner.queue) == 0
    for key, value in [
        ("observation/state", np.zeros(19)),
        ("prompt", ""),
        ("observation/image", np.zeros((224, 224, 3))),
    ]:
        with pytest.raises(ValueError):
            check_frame({**obs, key: value})


def test_ignore_stale_packets():
    runner = PolicyNode(None, ChunkPolicy(Config(**profile("G")), NS()))
    runner.session = NS(active=True)
    runner.episode = "new"
    for generation, idx in [("old", 0), ("new", 1)]:
        runner.receive(dict(id="proprio_state", metadata=dict(episode=generation, frame_id=idx)))
        assert not runner.frame
    runner.receive(
        dict(
            id="proprio_state",
            metadata=dict(episode="new", frame_id=0),
            value=JointState.from_np(np.zeros(20, np.float32), STATE).to_arrow(),
        )
    )
    assert list(runner.frame) == ["proprio_state"]


def test_timeouts_fail_closed():
    node = BenchmarkNode.__new__(BenchmarkNode)
    node.endpoint = NS(pending=None)
    node.current = True
    node.batch = NS()
    node.waiting = "action"
    node.deadline = 0
    failure = []
    node.finish = lambda phase, message: failure.append((phase, message))
    node.receive(dict(id="tick"))
    assert failure == [("failed", "TimeoutError: Policy timeout during action")]


def test_session_idempotency():
    e = BenchmarkEndpoint("MIX")
    key = NS(invocation_id="one")
    req, context = NS(arguments={"task_ids": [0]}), NS(execution_key=key)
    asyncio.run(e.start(req, context, None))
    assert asyncio.run(e.start(req, context, None)).details["idempotent"]
    with pytest.raises(ToolEndpointError):
        asyncio.run(e.start(NS(arguments={}), context, None))
    with pytest.raises(ToolEndpointError):
        asyncio.run(e.start(req, NS(execution_key=NS(invocation_id="two")), None))
    assert asyncio.run(e.stop(key)).status == "accepted"
    assert e.table.active().stop_requested


def test_resume_and_directory_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(batch, "ROOT", tmp_path)
    plan = build_plan({"task_ids": [0, 1], "max_steps": 20}, "MIX")
    run = batch.Batch(plan, "test")
    assert "smoke" in run.path.parts
    with pytest.raises(BlockingIOError):
        batch.Batch(plan, "other", run.id)
    first, second = [run.path / row["id"] for row in run.adapter.rows[:2]]
    first.mkdir()
    second.mkdir()
    receipt = dict(request=first.name, policy=plan["policy"], run_index=0, task_id=0, metrics={})
    (first / "report.json").write_text(json.dumps(receipt))
    (first / "trajectory").mkdir()
    for name in ("metrics.json", "trajectory/manifest.json", "trajectory/trajectory.npz"):
        (first / name).write_text("{}")
    (second / "payload").write_text("old")
    run.close()
    for key in ("seed", "max_steps"):
        with pytest.raises(ValueError):
            batch.Batch({**plan, key: 7}, "bad", run.id)
    retry = batch.Batch(plan, "retry", run.id)
    retry.adapter.reset_episode = lambda *args: {}
    assert retry.next_scene() and retry.index == 1 and retry.reused == 1
    assert next((retry.path / ".incomplete").glob("*/payload")).read_text() == "old"
    retry.close()
    full = batch.Batch(build_plan({"task_ids": [0]}, "MIX"), "formal")
    assert "evaluation" in full.path.parts
    full.close()
