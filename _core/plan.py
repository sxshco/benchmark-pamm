"""Build an ordered, immutable task selection for one PAMM session."""

import re

from _core.contract import ACTION, CAMERAS, REV, STATE, identity
from adapters.pamm_adapter import catalog

SUITES = ("agent40", "seen161")


def describe(suite, variant):
    rows, signature = catalog(suite)
    target = "all" if variant == "MIX" else variant
    return dict(
        benchmark="pamm",
        suite=suite,
        suites=list(SUITES),
        num_tasks=len(rows),
        policy_id=identity(variant)["policy_id"],
        joint_names=STATE,
        action_names=ACTION,
        action_dim=12,
        camera_ids=list(CAMERAS),
        catalog_sha256=signature,
        defaults=dict(target=target, seed=42, num_runs=1, max_steps=None),
        limits=dict(max_max_steps=20000, max_total_episodes=644),
        tasks=[
            dict(
                task_id=i,
                request=r["id"],
                num_init_states=1,
                target=r["config"]["target"],
                layout_id=r["layout_id"],
                group=r.get("group", "seen161"),
                max_steps=r["config"]["max_steps"],
            )
            for i, r in enumerate(rows)
        ],
    )


def bounded(x, low, hi):
    if type(x) is not int or not low <= x <= hi:
        raise ValueError(f"Expected integer in [{low},{hi}]")
    return x


def build_plan(args, variant):
    allowed = {
        "suite",
        "task_ids",
        "init_state_ids",
        "max_steps",
        "target",
        "seed",
        "num_runs",
        "video",
        "spl",
        "ne",
        "resume_id",
    }
    if set(args) - allowed:
        raise ValueError(f"Unknown keys {set(args) - allowed}")
    suite = args.get("suite", "agent40")
    if suite not in SUITES:
        raise ValueError("Unknown suite")
    rows, digest = catalog(suite)
    target = args.get("target", "all" if variant == "MIX" else variant)
    if target not in ("F", "C", "G", "S", "all"):
        raise ValueError("Unknown target")
    if args.get("init_state_ids") not in (None, [0]) or (
        args.get("init_state_ids") and type(args["init_state_ids"][0]) is not int
    ):
        raise ValueError("PAMM uses one frozen initial state per request")
    ids = args.get("task_ids")
    if ids is None:
        ids = [i for i, r in enumerate(rows) if target in ("all", r["config"]["target"])]
    if not isinstance(ids, list) or not ids:
        raise ValueError("Expected a nonempty task list")
    for i in ids:
        bounded(i, 0, len(rows) - 1)
        if target not in ("all", rows[i]["config"]["target"]):
            raise ValueError("Task and target differ; specify target=all for cross-target runs")
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate task ids")
    ids = sorted(ids)
    n = bounded(args.get("num_runs", 1), 1, 644 // len(ids))
    cap = args.get("max_steps")
    if cap is not None:
        bounded(cap, 1, min(rows[i]["config"]["max_steps"] for i in ids))
    seed = bounded(args.get("seed", 42), 0, 2**32 - n)
    flags = {k: args.get(k, False) for k in ("video", "spl", "ne")}
    if any(type(v) is not bool for v in flags.values()):
        raise ValueError("Boolean flag expected")
    resume = args.get("resume_id")
    if resume is not None and (
        not isinstance(resume, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,80}", resume)
    ):
        raise ValueError("Invalid resume_id")
    return dict(
        suite=suite,
        task_ids=ids,
        init_state_ids=[0],
        num_runs=n,
        seed=seed,
        target=target,
        max_steps=cap,
        total_episodes=n * len(ids),
        policy=identity(variant),
        catalog_sha256=digest,
        upstream=REV,
        chunk=10,
        contact_response="annotate_v2",
        **flags,
    )
