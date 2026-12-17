#!/usr/bin/env bash
# Provision a fresh project using existing simulator and OpenPI environments.
set -euo pipefail
umask 077
export BP_ROOT="${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
cd "$BP_ROOT"
mkdir -p upstream runtime/{home,bin} cache/{logs,tmp} environments acceptance dist
cp benchmark-pamm/scripts/activate environments/activate.sh
source environments/activate.sh
base="${BP_SIM_ENV:?Set BP_SIM_ENV to the simulator Python environment}/bin/python"
test -x "$base"
if [[ ! -x runtime/uv/bin/uv ]]; then
  "$base" -IB -m pip install --prefix "$BP_ROOT/runtime/uv" --no-deps --ignore-installed uv==0.9.10
fi
ln -sfn "$BP_ROOT/runtime/uv/bin/uv" runtime/bin/uv
test -x environments/paos/bin/python || "$base" -IB -m venv --without-pip environments/paos
uv pip install --python environments/paos/bin/python -r benchmark-pamm/locks/paos.txt
uv pip check --python environments/paos/bin/python
uv pip install --python environments/paos/bin/python --target environments/forge --no-deps -r benchmark-pamm/locks/transport.txt
if [[ ! -e upstream/PAMM ]]; then
  git clone --filter=blob:none --no-checkout https://github.com/HCPLab-SYSU/PAMM.git upstream/PAMM
  (
    cd upstream/PAMM
    git sparse-checkout init --no-cone
    git sparse-checkout set --no-cone /LICENSE /pyproject.toml /benchmark/ /training/ /harness/ /collection/
    git checkout --detach 9cbb3d9397019959fc388157b3b5053e69cc16f5
  )
fi
if [[ ! -e operator-openpi-runner ]]; then
  rev=$(python -c 'import json; print(json.load(open("benchmark-pamm/locks/openpi.json"))["commit"])')
  git clone https://github.com/sxshco/operator-openpi-runner.git
  git -C operator-openpi-runner checkout --detach "$rev"
fi
gw=dist/gateway-1.1.4-linux-x86_64.tar.gz
if [[ ! -f $gw ]]; then
  curl --fail --location --retry 3 -o "$gw.part" https://github.com/PhyAgentOS/adapter-forge-gateway/releases/download/v1.1.4/forge-gateway-v1.1.4-ubuntu20.04-x86_64.tar.gz
  mv "$gw.part" "$gw"
fi
echo "d889142c153368497586754c6e9da6cc71b33ad90f2636d9d8ee817589fa7701  $gw" | sha256sum -c -
bash benchmark-pamm/scripts/setup_host.sh | tee acceptance/preflight.log
bash benchmark-pamm/scripts/test.sh
bash benchmark-pamm/scripts/install.sh
