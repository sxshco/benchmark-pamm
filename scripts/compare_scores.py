"""Compare official evidence, excluding only planner wall time and mutable cache-hit state."""

import hashlib
import json
import sys
from pathlib import Path


def compare(episode, output):
    result = {}
    for filename in ("metrics.json", "metrics_evidence.json", "metrics_trace.jsonl"):
        raw = [(path / filename).read_bytes() for path in (episode, output)]
        entry = {
            "original": hashlib.sha256(raw[0]).hexdigest(),
            "rescored": hashlib.sha256(raw[1]).hexdigest(),
            "byte_identical": raw[0] == raw[1],
        }
        if not entry["byte_identical"]:
            if filename != "metrics_evidence.json":
                raise ValueError(f"Mismatch in {filename}")
            objects = [json.loads(data) for data in raw]
            volatile = []
            for data in objects:
                refs = data.get("references", {})
                cache = refs.get("spl", {}).get("cache", {})
                volatile.append(
                    dict(seconds=refs.pop("seconds", None), cache_hit=cache.pop("hit", None))
                )
            if objects[0] != objects[1]:
                raise ValueError("Mismatch in scoring evidence")
            entry["runtime_metadata"] = volatile
        result[filename] = entry
    return result


if __name__ == "__main__":
    original, rescored = map(Path, sys.argv[1:])
    comparison = compare(original, rescored)
    (rescored / "comparison.json").write_text(json.dumps(comparison, indent=2) + "\n")
    print(json.dumps(comparison))
