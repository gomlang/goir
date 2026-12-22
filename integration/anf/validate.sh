#!/usr/bin/env bash
set -eu

if [ "$#" -ne 1 ]; then
    echo "usage: $0 PATH_TO_GOML_v0.1.73_CHECKOUT" >&2
    exit 2
fi

module_root=$(cd "$(dirname "$0")" && pwd -P)
goir_root=$(cd "$module_root/../.." && pwd -P)
compiler_root=$(cd "$1" && pwd -P)
build_root="$goir_root/_artifact/compiler-anf"
workspace="$build_root/workspace"
mkdir -p "$workspace" "$build_root/test" "$build_root/bin/examples"
python3 - "$workspace/goml.work" "$module_root" "$goir_root" "$compiler_root/gomlc" <<'PY'
import json
import pathlib
import sys
pathlib.Path(sys.argv[1]).write_text("[workspace]\nmembers = " + json.dumps(sys.argv[2:]) + "\n")
PY

# This gomlc release resolves builtin and standard sources relative to its executable.
ln -sfn "$compiler_root/lib" "$build_root/test/lib"
ln -sfn "$compiler_root/lib" "$build_root/bin/examples/lib"
export GOML_WORKSPACE="$workspace"
cd "$module_root"
goml test --target-dir "$build_root" --timeout 180s
goml build --example native --target-dir "$build_root"
