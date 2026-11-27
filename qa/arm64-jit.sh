#!/usr/bin/env bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
target_dir="$repo/_artifact/arm64-jit"
GOOS=linux GOARCH=arm64 CGO_ENABLED=0 goml test --no-run --kind external --target-dir "$target_dir"
runner="$target_dir/test/external/runner"
python3 - "$target_dir/test/external/tests.json" <<'PY' | while IFS= read -r test_id; do
import json, sys
for test in json.load(open(sys.argv[1])):
    if "jit_" in test["id"]:
        print(test["id"])
PY
  "${GOIR_QEMU_AARCH64:-qemu-aarch64}" "$runner" "$test_id"
done
