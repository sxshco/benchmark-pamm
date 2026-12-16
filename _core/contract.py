"""PAMM data plane, with channel order given by scene_setup and action_metadata."""

import hashlib
import json
import os
from pathlib import Path

import numpy as np

ROOT = Path(os.environ["BP_ROOT"])
REV = "9cbb3d9397019959fc388157b3b5053e69cc16f5"
MODEL = "4d88ea0e3788a59189350130781f6d24d7cb17a8"
VARIANTS = ("MIX", "F", "C", "G", "S")
STATE = [f"right_joint_{i}" for i in range(1, 8)] + [
    "gripper",
    "base_x",
    "base_y",
    "base_cos",
    "base_sin",
    "torso",
    "eef_x",
    "eef_y",
    "eef_z",
    "eef_qx",
    "eef_qy",
    "eef_qz",
    "eef_qw",
]
ACTION = [
    "arm_dx",
    "arm_dy",
    "arm_dz",
    "arm_drx",
    "arm_dry",
    "arm_drz",
    "gripper",
    "base_dx",
    "base_dy",
    "base_dyaw",
    "torso",
    "mode",
]
CAMERAS = {"image/main": "observation/image", "image/second": "observation/wrist_image"}


def policy_id(variant):
    if variant not in VARIANTS:
        raise ValueError(f"Unknown checkpoint {variant}")
    return "pi05_pamm_" + variant.lower()


def identity(variant):
    stats = ROOT / f"models/{variant}/assets/pamm/franka_tidy_{variant}/norm_stats.json"
    sha = hashlib.sha256(stats.read_bytes()).hexdigest()
    ref = json.loads((ROOT / "acceptance/models.json").read_text())
    if (
        ref["revision"] != MODEL
        or ref["files"][f"{variant}/assets/mmbh/franka_tidy_{variant}/norm_stats.json"]["sha256"] != sha
    ):
        raise ValueError("Checkpoint revision or normalization mismatch")
    return dict(
        policy_id=policy_id(variant),
        variant=variant,
        revision=MODEL,
        repo=ref["repo"],
        norm_sha256=sha,
        horizon=10,
        state_dim=20,
        action_dim=12,
    )


def episode_seed(row, seed=42):
    initial = row["config"]["expected_initial_state_id"]
    return int.from_bytes(hashlib.sha256(f"{seed}:{initial}".encode()).digest()[:4], "big")


def check_frame(frame):
    for name in CAMERAS.values():
        im = frame[name]
        if im.shape != (224, 224, 3) or im.dtype != np.uint8:
            raise ValueError(f"Expected 224x224 RGB uint8 at {name}")
    state = frame["observation/state"]
    if state.shape != (20,) or not np.isfinite(state).all():
        raise ValueError("Expected finite 20D state")
    if not isinstance(frame["prompt"], str) or not frame["prompt"].strip():
        raise ValueError("Expected a scene prompt")
