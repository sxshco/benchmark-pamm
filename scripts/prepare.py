"""Verify the Hub revision against the read-only model store and prepare PAMM paths."""

import hashlib
import json
import os
import sys
from pathlib import Path

root = Path(os.environ["BP_ROOT"])
src = root / "resources/franka"
sys.path.insert(0, str(root / "upstream/PAMM/training"))
from checkpoint import REVISIONS, prepare  # noqa: E402

manifest = json.loads((root / "resources/franka.json").read_text())
assert manifest["sha"] == REVISIONS["franka"]
assert manifest["id"] == "pamm-project/pamm-franka-simulation-pi0.5"
receipt = root / "acceptance/weights.log"
hashes = {
    f: h
    for h, f in (
        line.split(maxsplit=1) for line in (root / "resources/franka.sha256").read_text().splitlines()
    )
}
if "--verify" in sys.argv:
    import subprocess

    with receipt.open("w") as stream:
        subprocess.run(
            ["sha256sum", "-c", str(root / "resources/franka.sha256")],
            cwd=src,
            stdout=stream,
            check=True,
        )
assert set(receipt.read_text().splitlines()) == {f + ": OK" for f in hashes}
variants = ("MIX", "F", "C", "G", "S")
files = {}
for obj in manifest["siblings"]:
    f = obj["rfilename"]
    variant = f.split("/")[0]
    if variant not in variants:
        continue
    path = src / f
    assert path.stat().st_size == obj["size"], f
    if "lfs" in obj:
        assert hashes[f] == obj["lfs"]["sha256"], f
    else:
        data = path.read_bytes()
        assert hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == obj["blobId"], f
    files[f] = dict(size=path.stat().st_size, sha256=hashes[f])
assert set(files) == set(hashes), set(files) ^ set(hashes)
for v in variants:
    dest = root / "models" / v
    if not dest.exists():
        prepare("franka", v, dest, source=src)
    assert (dest / "params").resolve() == (src / v / "params").resolve()
    stats = dest / f"assets/pamm/franka_tidy_{v}/norm_stats.json"
    assert (
        hashlib.sha256(stats.read_bytes()).hexdigest()
        == hashes[f"{v}/assets/mmbh/franka_tidy_{v}/norm_stats.json"]
    )
report = dict(
    repo=manifest["id"],
    revision=manifest["sha"],
    variants=variants,
    count=len(files),
    bytes=sum(m["size"] for m in files.values()),
    files=files,
)
(root / "acceptance/models.json").write_text(json.dumps(report, indent=2) + "\n")
print(report["revision"], report["count"], report["bytes"])
