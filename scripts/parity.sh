#!/usr/bin/env bash
set -eo pipefail
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
test -s resources/observation.npz || { echo "Provide a Franka sample at resources/observation.npz"; exit 1; }
export BP_GPU="${BP_GPU:-0}"
source benchmark-pamm/scripts/node_env.sh policy
export PYTHONPATH="$BP_ROOT/operator-openpi-runner:$PYTHONPATH"
for variant in MIX F C G S; do
  if test -s "runs/parity/$variant/result.json" && [[ ${FORCE_PARITY:-0} != 1 ]]; then continue; fi
  echo "$(date -Is) checking $variant"
  "$BP_PYTHON" benchmark-pamm/scripts/parity.py "$variant" > "cache/logs/parity-$variant.log" 2>&1 || { tail -30 "cache/logs/parity-$variant.log"; exit 1; }
  tail -1 "cache/logs/parity-$variant.log"
done
