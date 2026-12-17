"""Generate the policy configuration from the benchmark contract and verified assets."""

from _core.contract import ACTION, CAMERAS, STATE, identity


def profile(variant):
    info = identity(variant)
    return {
        "policy_id": info["policy_id"],
        "train_config": "pi05_pamm_" + variant,
        "checkpoint": variant,
        "mode": "session_endpoint",
        "sync": "strict",
        "state_joints": STATE,
        "joints": ACTION,
        "image_inputs": CAMERAS,
        "image_size": [224, 224],
        "horizon": info["horizon"],
        "metadata": {k: info[k] for k in ("repo", "revision", "variant")},
        "norm_file": f"assets/pamm/franka_tidy_{variant}/norm_stats.json",
        "norm_sha256": info["norm_sha256"],
    }
