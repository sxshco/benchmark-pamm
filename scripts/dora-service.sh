#!/usr/bin/env bash
set -eo pipefail
cd "${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source environments/activate.sh
cd runtime
cli="$BP_ROOT/environments/paos/bin/dora"
exec 9>service.lock
flock -x 9
alive(){
  test -s "$1.pid" && test -d "/proc/$(cat "$1.pid")" &&
    test "$(readlink -f "/proc/$(cat "$1.pid")/cwd")" = "$BP_ROOT/runtime" &&
    grep -aq "dora" "/proc/$(cat "$1.pid")/cmdline" &&
    grep -aq "$1" "/proc/$(cat "$1.pid")/cmdline"
}
case "${1:-}" in
  start)
    if alive coordinator && alive daemon && dora check >/dev/null 2>&1; then exit 0; fi
    if ! alive coordinator; then
      if ss -lntH | grep -Eq ':(16012|16013|16014) '; then echo "PAMM ports busy"; exit 1; fi
      nohup setsid "$cli" coordinator --interface 127.0.0.1 --control-interface 127.0.0.1 --port 16013 --control-port 16012 9>&- >>coordinator.log 2>&1 </dev/null &
      echo $! >coordinator.pid
      sleep 1
    fi
    if ! alive daemon; then
      nohup setsid "$cli" daemon --coordinator-addr 127.0.0.1 --coordinator-port 16013 --local-listen-port 16014 9>&- >>daemon.log 2>&1 </dev/null &
      echo $! >daemon.pid
    fi
    for i in {1..15}; do sleep 1; if dora check >/dev/null 2>&1; then dora check; exit 0; fi; done
    tail -10 coordinator.log daemon.log
    exit 1 ;;
  stop)
    if alive coordinator && alive daemon; then
      dora list --format json | python -c 'import sys,json; assert not any("running" in line.lower() for line in sys.stdin)'
      dora destroy
    fi ;;
  *) exit 2 ;;
esac
