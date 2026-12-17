#!/usr/bin/env bash
# Install exact registry archives in a prepared project, run the evidence case and verify the export.
set -eo pipefail
umask 077
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
d=registration/pamm-0.2.0
steps=${BP_EVIDENCE_STEPS:-4000}
case "$steps" in
  4000|6000) ;;
  *) echo "BP_EVIDENCE_STEPS must be 4000 or 6000"; exit 2 ;;
esac
gateway=registry-deps/gateway-1.1.0-linux-x86_64.tar.gz
mkdir -p registry-deps cache/logs
if [[ ! -f $gateway ]]; then
  curl --fail --location --retry 3 -o "$gateway.part" \
    https://github.com/PhyAgentOS/adapter-forge-gateway/releases/download/v1.1.0/forge-gateway-v1.1.0-ubuntu20.04-x86_64.tar.gz
  mv "$gateway.part" "$gateway"
fi
echo "bb42c141b299a854fed2ff31f20be5b83551c7c47a30bce06fccd717da202387  $gateway" | sha256sum -c -
python benchmark-pamm/registration/verify.py "$d" --packages-only
if [[ -e "$d/skill/skill.json" || -e "$d/skill/evidence/pi05-case00.mp4" ]]; then
  echo "This workspace already contains a recording. Preserve it and use a fresh workspace."
  exit 1
fi
capture=$(mktemp -d "$BP_ROOT/acceptance/registration-XXXXXXXX")
printf 'Capture directory %s\n' "$capture"
(
  set -eo pipefail
  python benchmark-pamm/scripts/prepare_registration.py --install-gateway "$gateway"
  paos skill install --local "$d/skill/artifacts/pamm-0.2.0.tar.gz" --yes
  diff -qr -x archive-manifest.json "$d/skill/source" "$HOME/.PhyAgentOS/skills/pamm"
  sha256sum "$d"/nodes/*/artifacts/*.tar.gz "$d"/skill/artifacts/*.tar.gz "$gateway"
  echo "GOAL agent40 case 00, seed 42, pi05, $steps steps: benchmark one or more verified home events and reproduce the scores. Full episode success is tracked separately."
  bash benchmark-pamm/scripts/evaluate.sh pi05 --suite agent40 --task-ids 0 --max-steps "$steps" --video
  bash benchmark-pamm/scripts/dora-service.sh stop
) | tee "$capture/run.log"
summary=$(sed -n 's/^SUMMARY //p' "$capture/run.log")
test -s "$summary"
episode=$(dirname "$summary")/human-v2-4obj-r9311000-FxC-F
bash benchmark-pamm/scripts/rescore.sh "$episode" "$capture/rescore"
python benchmark-pamm/scripts/collect_registration.py \
  --summary "$summary" --log "$capture/run.log" --rescore "$capture/rescore"
cp benchmark-pamm/registration/verify.py "$d/"
python "$d/verify.py" | tee "$d/review/verification.log"
