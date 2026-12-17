#!/usr/bin/env bash
# Source + Skill + node packages. The bootstrap script fetches the pinned Gateway separately.
set -eo pipefail
umask 077
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
mkdir -p delivery
(cd dist && sha256sum -c SHA256SUMS)
tar --sort=name --mtime="@0" --owner=0 --group=0 --numeric-owner \
    --exclude=.git --exclude=.pytest_cache --exclude=.ruff_cache --exclude=__pycache__ \
    -cf - benchmark-pamm operator-openpi-runner dist/SHA256SUMS dist/pamm*.tar.gz dist/openpi_infer-*.tar.gz | gzip -n > delivery/benchmark-pamm-0.2.0.tar.gz
(cd delivery && sha256sum benchmark-pamm-0.2.0.tar.gz > source.sha256 && sha256sum -c source.sha256)
