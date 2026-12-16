"""Build deterministic Skill and node archives for a prepared host."""

import gzip
import hashlib
import io
import json
import os
import tarfile
import tempfile
from pathlib import Path

import yaml
from PhyAgentOS.skill_runtime.archive import ArchiveValidator

R = Path(os.environ["BP_ROOT"])
SRC = Path(__file__).resolve().parents[1]
OUT = R / "dist"
VERSION = "0.1.0"
GATEWAY = "d889142c153368497586754c6e9da6cc71b33ad90f2636d9d8ee817589fa7701"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pack(name, files, *, output=OUT):
    path = output / (name + ".tar.gz")
    with (
        path.open("wb") as out,
        gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as tar,
    ):
        for key, (content, mode) in sorted(files.items()):
            meta = tarfile.TarInfo(key)
            meta.mode = mode
            meta.size = len(content)
            tar.addfile(meta, io.BytesIO(content))
    return sha(path.read_bytes())


def build_node(name, env, module):
    launcher = (
        "#!/usr/bin/env bash\nset -eo pipefail\n"
        'export BP_CODE="$(dirname "$(realpath "$0")")"\n'
        'source "$BP_ROOT/runtime/devices.env"\n'
        f'source "$BP_CODE/scripts/node_env.sh" {env}\n'
        f'exec "$BP_PYTHON" -m {module}\n'
    )
    inputs = [
        "NOTICE",
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "scripts/node_env.sh",
        "_core/__init__.py",
        "_core/contract.py",
        "bench_tool/__init__.py",
        "bench_tool/lease.py",
        "bench_tool/service.py",
    ]
    for pattern in (
        ["policy/*.py"]
        if env == "policy"
        else ["_core/*.py", "adapters/*.py", "bench_tool/*.py", "main.py"]
    ):
        inputs.extend(str(p.relative_to(SRC)) for p in SRC.glob(pattern))
    files = {f"{name}/{f}": ((SRC / f).read_bytes(), 0o644) for f in inputs}
    files[f"{name}/{name}"] = (launcher.encode(), 0o755)
    digest = pack(f"{name}-{VERSION}-linux-x86_64", files)
    return dict(
        artifact_id=f"{name}-{VERSION}-{digest[:12]}-linux-x86_64",
        version=VERSION,
        platform="linux",
        arch="x86_64",
        artifact_type="directory_tar_gz",
        entrypoint=name,
        sha256=digest,
    )


def main():
    gw = "gateway-1.1.4-linux-x86_64"
    assert sha((OUT / (gw + ".tar.gz")).read_bytes()) == GATEWAY
    nodes = {
        "gateway": dict(
            artifact_id=gw,
            version="1.1.4",
            platform="linux",
            arch="x86_64",
            artifact_type="executable_tar_gz",
            entrypoint="gateway",
            sha256=GATEWAY,
        )
    }
    nodes["pamm_benchmark"] = build_node("pamm_benchmark", "sim", "main")
    nodes["pamm_openpi_infer"] = build_node("pamm_openpi_infer", "policy", "policy.node")
    template = SRC / "skill-template"
    profiles = {}
    files = {
        name: ((template / name).read_bytes(), 0o755 if name == "start.sh" else 0o644)
        for name in ["start.sh", "SKILL.md"]
    }
    for variant in ("MIX", "F", "C", "G", "S"):
        p = "pi05" if variant == "MIX" else f"pi05_{variant.lower()}"
        directory = f"profiles/{p}/"
        for f in ("dataflow.yaml", "gateway.yaml"):
            files[directory + f] = ((template / f).read_bytes(), 0o644)
        profiles[p] = dict(
            dataflow=directory + "dataflow.yaml",
            startup_timeout_s=360,
            required_binaries=list(nodes),
            required_assets=[directory + "gateway.yaml", "start.sh"],
            environment=dict(BP_VARIANT=variant, BP_ROOT=str(R), TMPDIR=str(R / "cache/tmp")),
        )
    manifest = dict(
        manifest_version=2,
        name="pamm",
        version=VERSION,
        description="PAMM Franka preference benchmark and OpenPI policies",
        skill_document="SKILL.md",
        gateway_url="http://127.0.0.1:19146",
        required_tools=["pamm.benchmark.describe", "pamm.benchmark.run", "pamm.policy"],
        profiles=profiles,
        artifacts=dict(resolver="local", nodes=nodes),
    )
    files["skill.yaml"] = (yaml.safe_dump(manifest, sort_keys=False).encode(), 0o644)
    rec = [dict(path=key, size=len(data), sha256=sha(data)) for key, (data, _) in sorted(files.items())]
    files["archive-manifest.json"] = (
        json.dumps(dict(schema_version=1, files=rec), sort_keys=True).encode(),
        0o644,
    )
    digest = pack("pamm-" + VERSION, files)
    with tempfile.TemporaryDirectory() as tmp:
        ArchiveValidator().extract(
            OUT / f"pamm-{VERSION}.tar.gz", Path(tmp) / "bundle", expected_sha256=digest
        )
    (OUT / "SHA256SUMS").write_text(
        "".join(sha(f.read_bytes()) + "  " + f.name + "\n" for f in sorted(OUT.glob("*.tar.gz")))
    )
    print("Verified Skill", digest)


if __name__ == "__main__":
    main()
