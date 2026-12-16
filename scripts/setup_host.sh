#!/usr/bin/env bash
set -euo pipefail
umask 077
R="${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
export BP_ROOT="$R"
cd "$R"
mkdir -p runtime/{home,bin} cache/{tmp,logs,openpi/big_vision} environments models resources acceptance runs/{smoke,parity,evaluation} dist
cp benchmark-pamm/scripts/activate environments/activate.sh
source environments/activate.sh
sim=${BP_SIM_ROOT:?Set BP_SIM_ROOT to the directory containing deps/}
sim_env=${BP_SIM_ENV:?Set BP_SIM_ENV to the simulator Python environment}
policy=${BP_POLICY_ENV:?Set BP_POLICY_ENV to the OpenPI Python environment}
assets=${BP_MODEL_ROOT:?Set BP_MODEL_ROOT to the Franka checkpoint snapshot}
export BP_GPU="${BP_GPU:-0}"
test -d "$sim/deps/robocasa"
test -d "$sim/deps/robosuite"
test -d "$policy/lib/python3.11/site-packages"
test -x "$sim_env/bin/python"
test -d "$assets/MIX/params"
cp benchmark-pamm/locks/franka.{json,sha256} resources/
ln -sfn "$(realpath "$sim")" resources/simulator
ln -sfn "$(realpath "$assets")" resources/franka
tokenizer=cache/openpi/big_vision/paligemma_tokenizer.model
if [[ -n ${BP_TOKENIZER:-} && ! $BP_TOKENIZER -ef $tokenizer ]]; then
  cp "$BP_TOKENIZER" "$tokenizer"
elif [[ ! -f $tokenizer ]]; then
  curl --fail --location --retry 3 -o "$tokenizer.part" https://storage.googleapis.com/big_vision/paligemma_tokenizer.model
  mv "$tokenizer.part" "$tokenizer"
fi
if [[ -n ${BP_OBSERVATION:-} && ! $BP_OBSERVATION -ef resources/observation.npz ]]; then
  cp "$BP_OBSERVATION" resources/observation.npz
fi
sha256sum -c benchmark-pamm/locks/inputs.sha256
for pair in "sim:$sim_env" "policy:$policy"; do
  name=${pair%%:*}; base=${pair#*:}
  test -x "environments/$name/bin/python" || "$base/bin/python" -IB -m venv --without-pip "environments/$name"
  python - "$name" "$base" <<'PYTHON'
from pathlib import Path
import sys
location = "lib/python3.11/site-packages"
overlay = Path("environments") / sys.argv[1] / location / "bp_readonly.pth"
packages = str((Path(sys.argv[2]) / location).resolve(strict=True))
overlay.write_text(f"import site; site.addsitedir({packages!r})\n")
PYTHON
done
bash benchmark-pamm/scripts/verify_source.sh
python benchmark-pamm/scripts/prepare.py --verify
(
source benchmark-pamm/scripts/node_env.sh sim
"$BP_PYTHON" -c 'import dora, forge_msgs, forge_tool, pyarrow, pamm; print("sim transport",pyarrow.__version__,pamm.__file__)'
"$BP_PYTHON" "$BP_SOURCE/collection/deploy/check_sim.py" --assets --render
)
(
source benchmark-pamm/scripts/node_env.sh policy
"$BP_PYTHON" -c 'import dora, forge_msgs, forge_tool, pyarrow, openpi, jax; print("policy transport",pyarrow.__version__,openpi.__file__, jax.devices())'
)
