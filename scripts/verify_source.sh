#!/usr/bin/env bash
set -euo pipefail
root="${BP_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
cd "$root/upstream/PAMM"
rev=9cbb3d9397019959fc388157b3b5053e69cc16f5
test "$(git rev-parse HEAD)" = "$rev"
files=(benchmark collection harness training pyproject.toml LICENSE)
git ls-tree HEAD -- "${files[@]}" | diff -u "$root/benchmark-pamm/locks/official-tree.txt" -
git diff --exit-code HEAD -- "${files[@]}"
test -z "$(git ls-files --others --exclude-standard -- "${files[@]}")"
git fsck --connectivity-only --no-dangling
echo "PAMM runtime source verified at $rev"
