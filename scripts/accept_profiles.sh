#!/usr/bin/env bash
# Run with a stopped Skill on the provisioned host.
set -eo pipefail
umask 077
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
mkdir -p acceptance/profiles
out="$BP_ROOT/acceptance/profiles"
run() {
  local label="$1"
  shift
  python benchmark-pamm/scripts/run.py "$@" --max-steps 20 --video | tee "$out/$label.log"
  local summary
  summary=$(sed -n 's/^SUMMARY //p' "$out/$label.log")
  cp "$summary" "$out/$label.json"
  sed -n 's/^RECEIPTS //p' "$out/$label.log" > "$out/$label.path"
}
if [[ $# -eq 0 ]]; then set -- MIX F C G S; fi
for variant in "$@"; do
    case "$variant" in MIX|F|C|G|S) ;; *) exit 2 ;; esac
    name="pi05_${variant,,}"
    [[ $variant == MIX ]] && name=pi05
    echo "$(date -Is) starting $name"
    paos skill start pamm --profile "$name" | tee "$out/$variant-start.log"
    paos skill status pamm | tee "$out/$variant-ready.log"
    grep -q 'State: running' "$out/$variant-ready.log"
    cp runtime/devices.env "$out/$variant.env"
    case "$variant" in
      MIX) run MIX --task-ids 0 1 --verify-catalogs ;;
      F)
        run F-partial --task-ids 0 4 --test-stop
        id=$(python -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["status"]=="partial" and d["completed_episodes"]==1; print(d["run_id"])' "$out/F-partial.json")
        run F --task-ids 0 4 --resume-id "$id"
        python -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["reused"]==1 and d["completed_episodes"]==2' "$out/F.json" ;;
      C) run C --task-ids 1 ;;
      G) run G --task-ids 2 ;;
      S) run S --task-ids 3 ;;
      *) exit 2 ;;
    esac
    paos skill stop pamm | tee "$out/$variant-stop.log"
    echo "$(date -Is) finished $name"
done
