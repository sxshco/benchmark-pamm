"""Run PAMM through the installed PhyAgentOS client and persist Gateway receipts."""

import argparse
import asyncio
import json
import os
import time
import uuid
from pathlib import Path

from PhyAgentOS.forge.interaction.client import query_outputs
from PhyAgentOS.forge.tool_client import ForgeToolClient

root = Path(os.environ["BP_ROOT"])
terminal = ("completed", "failed", "unknown", "stopped", "cancelled")


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)


async def wait(client, key, path, *, running=False, stop_after_start=False):
    last = None
    t = time.monotonic()
    previous_progress = None
    while True:
        snap = (await client.invocation_status(key))["data"]
        phase = snap["phase"]
        if last != (phase, snap.get("details")) or phase in terminal:
            print(time.strftime("%T"), key, phase, str(snap.get("details"))[:300], flush=True)
            save(path / (key + "-status.json"), snap)
            last = (phase, snap.get("details"))
        if phase == "running" and running:
            return snap
        progress_file = root / "runtime/progress.json"
        if not running and phase in ("running", "stopping") and progress_file.is_file():
            progress = json.loads(progress_file.read_text())
            if progress.get("invocation_id") == key and progress != previous_progress:
                print("PROGRESS", json.dumps(progress), flush=True)
                previous_progress = progress
        if (
            phase == "running"
            and stop_after_start
            and previous_progress
            and previous_progress.get("phase") == "running"
        ):
            save(path / (key + "-stop.json"), await client.stop_session(key))
            stop_after_start = False
        if phase in terminal:
            for _ in range(30):
                result = (await client.invocation_result(key))["data"]
                if result.get("status") == "available":
                    save(path / (key + "-result.json"), result)
                    print("RESULT", json.dumps(result), flush=True)
                    if phase in ("failed", "unknown", "cancelled") or running:
                        raise RuntimeError(str(result))
                    return result["result"]["outputs"]
                await asyncio.sleep(1)
            raise TimeoutError("Terminal receipt pending for " + key)
        if running and time.monotonic() - t > 180:
            raise TimeoutError("Policy startup")
        await asyncio.sleep(0.35 if running or stop_after_start else 2)


async def main(a):
    path = root / "acceptance" / "gateway" / uuid.uuid4().hex
    print("RECEIPTS", path)
    async with ForgeToolClient(os.environ["BP_GATEWAY"], timeout_s=120) as client:
        save(path / "tools.json", await client.list_tools())
        policy = (await client.start_session("pamm.policy"))["data"]
        save(path / "policy.json", policy)
        key = policy["invocation_id"]
        try:
            await wait(client, key, path, running=True)
            for suite in ("agent40", "seen161") if a.verify_catalogs else (a.suite,):
                caps = query_outputs(
                    await client.invoke_query_tool("pamm.benchmark.describe", {"suite": suite})
                )
                save(path / (suite + ".json"), caps)
                rows = json.loads((root / f"upstream/PAMM/benchmark/suites/{suite}.json").read_text())[
                    "requests"
                ]
                assert caps["num_tasks"] == len(rows)
                assert [r["request"] for r in caps["tasks"]] == [r["id"] for r in rows]
                print("CATALOG", suite, len(rows), caps["policy_id"])
            data = {
                "suite": a.suite,
                "seed": a.seed,
                "num_runs": a.num_runs,
                "video": a.video,
                "spl": a.spl,
                "ne": a.ne,
            }
            for name in ("task_ids", "max_steps", "resume_id", "target"):
                if getattr(a, name) is not None:
                    data[name] = getattr(a, name)
            save(path / "arguments.json", data)
            batch = (await client.start_session("pamm.benchmark.run", data))["data"]
            save(path / "run.json", batch)
            print("RUN", batch["invocation_id"], data)
            outputs = await wait(client, batch["invocation_id"], path, stop_after_start=a.test_stop)
            save(path / "outputs.json", outputs)
            if a.test_stop:
                assert outputs["status"] in ("stopped", "partial")
            else:
                assert (
                    outputs["status"] == "succeeded"
                    and outputs["completed_episodes"] == outputs["total_episodes"]
                )
            print("SUMMARY", outputs["result_file"])
        finally:
            save(path / "stop-policy.json", await client.stop_session(key))
            await wait(client, key, path)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--suite", choices=["agent40", "seen161"], default="agent40")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--task-ids", nargs="+", type=int)
    group.add_argument("--all", action="store_true")
    p.add_argument("--target", choices=["F", "C", "G", "S", "all"])
    p.add_argument("--resume-id")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--num-runs", type=int, default=1)
    p.add_argument("--max-steps", type=int)
    for flag in ("video", "ne", "spl", "verify-catalogs", "test-stop"):
        p.add_argument("--" + flag, action="store_true")
    asyncio.run(main(p.parse_args()))
