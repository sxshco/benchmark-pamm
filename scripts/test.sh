#!/usr/bin/env bash
set -eo pipefail
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
source benchmark-pamm/scripts/node_env.sh sim
export PYTHONPATH="$BP_ROOT/benchmark-pamm/scripts:$BP_ROOT/operator-openpi-runner:$PYTHONPATH"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
"$BP_PYTHON" -m pytest -p no:cacheprovider -q benchmark-pamm/tests | tee acceptance/adapter-tests.log
cd "$BP_SOURCE"
"$BP_PYTHON" -m pytest -p no:cacheprovider -q benchmark/tests | tee "$BP_ROOT/acceptance/upstream-tests.log"
