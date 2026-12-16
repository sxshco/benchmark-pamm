#!/usr/bin/env bash
# Run one selection under a fresh Skill, then release its policy, simulator and GPU.
set -eo pipefail
umask 077
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
case "${1:-}" in
  pi05|pi05_f|pi05_c|pi05_g|pi05_s) profile="$1"; shift ;;
  *) echo "Usage: bash benchmark-pamm/scripts/evaluate.sh PROFILE --task-ids 0 [--video]"; exit 2 ;;
esac
bash benchmark-pamm/scripts/dora-service.sh start
if dora list --format json | python -c 'import json,sys; sys.exit(0 if any(r["status"]=="Running" for r in map(json.loads,sys.stdin) if r["name"].startswith("paos-pamm-")) else 1)'; then
  echo "PAMM is already active. Use scripts/run.py in the existing session."
  exit 1
fi
paos skill start pamm --profile "$profile"
trap 'paos skill stop pamm' EXIT
paos skill status pamm
python benchmark-pamm/scripts/run.py "$@"
