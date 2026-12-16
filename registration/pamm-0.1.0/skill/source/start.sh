#!/usr/bin/env bash
set -eo pipefail
cd "${BP_ROOT:?Source environments/activate.sh first}"
source environments/activate.sh
python - <<'PY'
import os,subprocess,json
from pathlib import Path
variant={"pi05":"MIX","pi05_f":"F","pi05_c":"C","pi05_g":"G","pi05_s":"S"}[os.environ["PAOS_SKILL_PROFILE"]]
root=Path(os.environ["BP_ROOT"])
assert (root/f"models/{variant}/params/_METADATA").is_file()
assert variant in json.loads((root/"acceptance/models.json").read_text())["variants"]
raw=subprocess.check_output(["nvidia-smi","--query-gpu=index,utilization.gpu,memory.free","--format=csv,noheader,nounits"],text=True)
gpus=[list(map(int,line.split(","))) for line in raw.splitlines()]
free=[(u,-m,i) for i,u,m in gpus if m>=18000 and os.getenv("BP_GPU",str(i))==str(i)]
if not free: raise SystemExit("PAMM requires 18,000 MiB available on a GPU")
gpu=min(free)[2]
sim=int(os.getenv("BP_SIM_GPU",str(gpu)))
if not any(i==sim and m>3000 for i,u,m in gpus): raise SystemExit("EGL device is busy")
(root/"runtime/devices.env").write_text(f"export BP_GPU={gpu} BP_SIM_GPU={sim}\n")
print(f"Selected policy GPU {gpu}, EGL {sim}, checkpoint {variant}")
PY
