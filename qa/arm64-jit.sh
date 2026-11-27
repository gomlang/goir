#!/usr/bin/env bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
# The GoML test command also builds example test runners in its output directory.
# Stage just the library and the JIT tests so the cross-compiled runner is retained.
git archive HEAD | tar -x -C "$stage" --exclude=examples --exclude=integration --exclude=tests
mkdir "$stage/tests"
cp tests/jit_test.goml "$stage/tests/"
cd "$stage"
target_dir="$stage/_artifact"
GOOS=linux GOARCH=arm64 CGO_ENABLED=0 goml test --no-run --kind external --target-dir "$target_dir"
runner="$target_dir/test/external/runner"
python3 - "$target_dir/test/external/tests.json" <<'PY' | while IFS= read -r test_id; do
import json, sys
tests = [test["id"] for test in json.load(open(sys.argv[1])) if "jit_" in test["id"]]
if not tests:
    raise SystemExit("the ARM64 runner contains no JIT tests")
print(*tests, sep="\n")
PY
  "${GOIR_QEMU_AARCH64:-qemu-aarch64}" "$runner" "$test_id"
done
