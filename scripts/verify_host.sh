#!/usr/bin/env bash
set -eo pipefail
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
bash benchmark-pamm/scripts/verify_source.sh
uv pip check --python environments/paos/bin/python
sha256sum -c benchmark-pamm/locks/inputs.sha256
(cd dist && sha256sum -c SHA256SUMS)
python benchmark-pamm/scripts/prepare.py "$@"
bash benchmark-pamm/scripts/test.sh
paos skill inspect pamm
