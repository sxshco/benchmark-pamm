#!/usr/bin/env bash
set -eo pipefail
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
[[ -f runtime/devices.env ]] && source runtime/devices.env
source benchmark-pamm/scripts/node_env.sh sim
episode=$(realpath "${1:?Pass the episode directory}")
out="${2:-$BP_ROOT/acceptance/rescore}"
mkdir -p "$out"
test "$(realpath "$out")" != "$episode"
"$BP_PYTHON" - "$episode" "$out" <<'PY'
from pathlib import Path
import json
import os
import sys
from contextlib import redirect_stdout
from benchmark.scripts.score_eval_metrics import main
from pamm.readonly_assets import install

episode, out = map(Path, sys.argv[1:])
base = json.loads((episode / "metrics.json").read_text())
install(Path(os.environ["BP_ROOT"]) / "cache/mjcf")
sys.argv = ["pamm-score", str(episode / "trajectory"), "--out", str(out)]
sys.argv.extend("--" + k for k, v in base["enabled"].items() if v)
with (out / "score.log").open("w") as stream, redirect_stdout(stream):
    main()
PY
python benchmark-pamm/scripts/compare_scores.py "$episode" "$out"
(cd "$out" && sha256sum metrics.json metrics_evidence.json metrics_trace.jsonl | tee SHA256SUMS)
