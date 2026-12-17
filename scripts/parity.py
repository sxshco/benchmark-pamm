"""Compare upstream inference against ten Forge round-trips using identical noise."""

import gc
import hashlib
import json
import os
import sys
import time

import jax
import numpy as np
from forge_msgs import Image, JointCommand, JointState
from openpi_profiles import profile
from openpi_runner.config import Config
from openpi_runner.model import ChunkPolicy
from training.infer import load

from _core.contract import ACTION, CAMERAS, ROOT, STATE, episode_seed, identity

v = sys.argv[1]
assert jax.default_backend() == "gpu"
out = ROOT / "runs/parity" / v
out.mkdir(parents=True, exist_ok=True)
obs = ROOT / "resources/observation.npz"
with np.load(obs, allow_pickle=False) as f:
    frame = dict(f)
frame["prompt"] = str(frame["prompt"].item())
row = json.loads((ROOT / "upstream/PAMM/benchmark/suites/agent40.json").read_text())["requests"][0]
seed = episode_seed(row)
start = time.monotonic()
model = load("franka", v, ROOT / "models" / v)
loaded = time.monotonic()
model._rng = jax.random.key(seed)
ref = np.asarray(model.infer(frame)["actions"], np.float32)
print(v, "official inference", ref.shape, time.monotonic() - loaded, flush=True)
cfg = Config(**profile(v))
if v == "MIX":
    os.environ["OPENPI_RUNNER_CONFIG_FACTORY"] = "mixed_bc:config"
else:
    os.environ.pop("OPENPI_RUNNER_CONFIG_FACTORY", None)
# Drop the reference before initializing the independent runner on the same device.
del model
gc.collect()
wrapped = ChunkPolicy(cfg)
assert wrapped.info == identity(v)
wrapped.reset(seed)


def roundtrip(cls, data, *args):
    return cls.from_arrow(cls.from_np(data, *args).to_arrow()).to_np(args[0]).astype(np.float32)


native = {
    "prompt": frame["prompt"],
    "observation/state": roundtrip(JointState, frame["observation/state"], STATE),
}
for key in CAMERAS.values():
    native[key] = Image.from_arrow(Image.from_numpy(frame[key], "rgb8").to_arrow()).to_numpy()
actual = np.stack(
    [
        roundtrip(
            JointCommand,
            wrapped.act(
                native["observation/state"],
                {port: native[name] for port, name in CAMERAS.items()},
                native["prompt"],
            ),
            ACTION,
        )
        for _ in range(10)
    ]
)
assert ref.shape == actual.shape == (10, 12) and np.isfinite(actual).all() and wrapped.decisions == 1
diff = float(np.max(np.abs(ref - actual)))
np.savez(out / "actions.npz", official=ref, transport=actual)
np.testing.assert_allclose(actual, ref, atol=1e-6, rtol=1e-6)
result = dict(
    **wrapped.info,
    seed=seed,
    shape=list(ref.shape),
    max_abs_error=diff,
    finite=True,
    prompt=frame["prompt"],
    input_sha256=hashlib.sha256(obs.read_bytes()).hexdigest(),
    load_seconds=loaded - start,
    seconds=time.monotonic() - start,
    device=str(jax.devices()[0].device_kind),
    gpu_peak_bytes=int((jax.devices()[0].memory_stats() or {}).get("peak_bytes_in_use", 0)),
)
(out / "result.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result))
