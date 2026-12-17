"""Summarize verified Forge runs and parity checks without host paths or model files."""

import json
from pathlib import Path

from audit import audit, load, parity, profile_checks, root, sha
from prepare_registration import VERSION


def main():
    reg = root / "registration" / f"pamm-{VERSION}"
    lock = load(reg / "locks.json")
    installed = Path.home() / ".PhyAgentOS/skills/pamm"
    for f in (reg / "skill/source").rglob("*"):
        if f.is_file() and f.name != "archive-manifest.json":
            assert sha(f) == sha(installed / f.relative_to(reg / "skill/source"))
    config = load(root / "benchmark-pamm/locks/openpi.json")
    assert lock["runner"] == config
    comparisons = parity()
    smoke, partial, catalogs = profile_checks()
    summaries = []
    for variant, result in smoke.items():
        name = "pi05" if variant == "MIX" else "pi05_" + variant.lower()
        data = load(installed / "profiles" / name / "openpi.json")
        check = comparisons[variant]
        assert data["policy_id"] == check["policy_id"]
        assert data["norm_sha256"] == check["norm_sha256"]
        assert data["metadata"]["revision"] == check["revision"]
        assert result["status"] == "succeeded"
        fields = (
            "task_id",
            "steps",
            "decisions",
            "homes",
            "objects",
            "success",
            "end_reason",
            "video_sha256",
        )
        episodes = [{k: row[k] for k in fields} for row in result["episodes"]]
        summaries.append(
            dict(
                profile=name,
                variant=variant,
                status=result["status"],
                run_id=result["run_id"],
                reused=result["reused"],
                episodes=episodes,
                parity=check,
            )
        )
    result = dict(
        skill=lock["skill"],
        runner=config,
        catalogs=catalogs,
        profiles=summaries,
        interrupted=dict(status=partial["status"], run_id=partial["run_id"], variant="F"),
    )
    path = audit / "verified-profiles.json"
    path.write_text(json.dumps(result, indent=2) + "\n")
    print("Verified", len(summaries), "profiles and F resume at", path)


if __name__ == "__main__":
    main()
