#!/usr/bin/env bash
set -eo pipefail
umask 077
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
install -m 700 benchmark-pamm/scripts/dora runtime/bin/dora
python benchmark-pamm/scripts/build.py
paos skill install --local dist/pamm-0.1.0.tar.gz --yes
paos forge-node install pamm gateway --archive dist/gateway-1.1.4-linux-x86_64.tar.gz
for name in pamm_benchmark pamm_openpi_infer; do
  paos forge-node install pamm "$name" --archive "dist/$name-0.1.0-linux-x86_64.tar.gz"
done
paos skill inspect pamm
