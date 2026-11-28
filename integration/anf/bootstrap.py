#!/usr/bin/env python3
"""Build a staged GoML compiler with a native ANF link, then compile a linked workload."""

import argparse
import filecmp
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

adapter = Path(__file__).resolve().parent
goir = adapter.parents[1]
RELEASE = "0.1.67"
WORLD = "compiler-world.gaf"


def run(argv, cwd, env=None, **kwargs):
    return subprocess.run(argv, cwd=cwd, env=env, check=True, text=True, **kwargs)


def copy_source(src, dest):
    # Compiler .core artifacts are prepared anew against the matching installed toolchain.
    shutil.copytree(src, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns(
        "_artifact", "_bootstrap", ".git", "goml.lock",
    ))


def prepare_driver(source, stage):
    if (source / "VERSION").read_text().strip() != RELEASE:
        raise ValueError(f"expected GoML v{RELEASE} source")
    module = stage / f"source-{RELEASE}" / "gomlc"
    copy_source(source / "gomlc", module)
    package = module / "goir_native"
    package.mkdir(exist_ok=True)
    for file in adapter.glob("*.goml"):
        body = file.read_text().replace("package goir_anf;", "package goir_native;")
        (package / file.name).write_text(body.replace("use gomlc::", "use module::"))
    with (module / "goml.toml").open("a") as manifest:
        manifest.write('\n[dependencies]\n"ecosystem::goir" = { path = ' + json.dumps(str(goir)) + ' }\n')
    driver = module / "cmd/gomlc/package_driver.goml"
    source_text = driver.read_text()
    entry = "    let generated = match go_backend::lower_with_source_names(anf_value) {"
    if source_text.count(entry) != 1:
        raise RuntimeError(f"the staged link hook expects GoML v{RELEASE}")
    test_entry = "    let generated = match go_backend::lower_tests_with_source_names("
    if source_text.count(test_entry) != 1:
        raise RuntimeError(f"the staged test-link hook expects GoML v{RELEASE}")
    test_driver = source_text.index("fn run_test_link_command(")
    inventory_entry = "    let linked_dependencies = Vec::from_array([world.prelude.core_value]);"
    test_source = source_text[test_driver:]
    if test_source.count(inventory_entry) != 1:
        raise RuntimeError(f"the staged inventory hook expects GoML v{RELEASE}")
    source_text = source_text[:test_driver] + test_source.replace(inventory_entry, '''
    if let Ok(_) = env::var_structured("GOML_NATIVE_ANF_TEST_INVENTORY") {
        if let Err(message) = output_transaction(command.output, || {
            ensure_parent(command.output)?;
            ensure_parent(command.manifest)?;
            atomic_write_text(command.output, "package main\\nfunc main() {}\\n")?;
            atomic_write_text(command.manifest, encode_test_manifest(tests))
        }) {
            fail("error[native-test-inventory]: " + message)
        }
        return
    }
''' + inventory_entry)
    source_text = source_text.replace(test_entry, '''
    if let Ok(directory) = env::var_structured("GOML_NATIVE_ANF_TEST_OUTPUT") {
        if let Err(message) = goir_native::emit_test_library(anf_value, directory) {
            fail("error[native-anf-test]: " + message)
        }
        if let Err(message) = atomic_write_text(command.manifest, encode_test_manifest(tests)) {
            fail("error[native-test-manifest]: " + message)
        }
        return
    }
''' + test_entry)
    driver.write_text(source_text.replace("package main;", "package main;\n\nuse module::goir_native;\nuse std::env;", 1).replace(entry, '''
    if let Ok(directory) = env::var_structured("GOML_NATIVE_ANF_OUTPUT") {
        if let Err(message) = goir_native::emit_executable(anf_value, directory) {
            fail("error[native-anf]: " + message)
        }
        return
    }
''' + entry))
    compiler_target = stage / "toolchain"
    run(["goml", "build", "--jobs", "2", "--target-dir", str(compiler_target)], module)
    return install_compiler(compiler_target / "bin/cmd/gomlc/gomlc", stage / "prefix", source)


def install_compiler(executable, prefix, source):
    bindir = prefix / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    dest = bindir / "gomlc"
    # An active linker can still hold the previous executable open.
    with tempfile.NamedTemporaryFile(dir=bindir, delete=False) as temp:
        pending = Path(temp.name)
    try:
        shutil.copy2(executable, pending)
        pending.replace(dest)
    finally:
        pending.unlink(missing_ok=True)
    library = prefix / "lib"
    if library.is_symlink():
        library.unlink()
    library.mkdir(exist_ok=True)
    for component in ["builtin", "prelude", "std"]:
        dest_lib = library / component
        target = source / "lib" / component
        if dest_lib.is_symlink() and dest_lib.resolve() != target.resolve():
            with tempfile.TemporaryDirectory(dir=library) as temp:
                pending = Path(temp) / component
                pending.symlink_to(target, target_is_directory=True)
                pending.replace(dest_lib)
        elif not dest_lib.exists():
            dest_lib.symlink_to(target, target_is_directory=True)
    run(["goml", "__toolchain-finalize", "--prefix", str(prefix)], source / "gomlc")
    return dest


def compare_artifact(label, expected, actual):
    if not expected.is_file():
        raise RuntimeError(f"{label}: missing reference artifact {expected}")
    if not actual.is_file():
        raise RuntimeError(f"{label}: missing rebuilt artifact {actual}")
    if not filecmp.cmp(expected, actual, shallow=False):
        raise RuntimeError(f"{label}: rebuilt artifact {actual} differs from reference {expected}")


def compare_packages(label, expected, actual):
    def paths(root, suffix):
        return {p.relative_to(root) for p in root.rglob("*" + suffix) if p.is_file()}

    for suffix in (".core", ".interface"):
        reference = paths(expected, suffix)
        if not reference:
            raise RuntimeError(f"{label}: no reference {suffix} artifacts under {expected}")
        rebuilt = paths(actual, suffix)
        for path in sorted(reference | rebuilt):
            package = "::".join(path.parent.parts)
            compare_artifact(f"{label} package {package} ({path.name})", expected / path, actual / path)


def compare_world(reference_prefix, native_prefix):
    reference = reference_prefix / "lib/compiler"
    rebuilt = native_prefix / "lib/compiler"
    compare_packages("standard library", reference / "build/pkg", rebuilt / "build/pkg")
    compare_artifact("packed compiler world", reference / WORLD,
                     rebuilt / WORLD)


def qualify_compiler(compiler, reference, stage):
    # The production compiler resolves builtin and standard sources relative to bin/gomlc.
    check = stage / "compiler-smoke"
    check.mkdir(exist_ok=True)
    source = check / "sum.goml"
    source.write_text("""use std::io;
fn main() -> () {
    let values = Vec::from_array([3, 5, 8]);
    let mut sum = 0;
    for value in values { sum = sum + value; }
    io::println(sum);
}
""")
    argv = ["run-single", "--dump-go", str(source)]
    expected = run([str(reference), *argv], check, stdout=subprocess.PIPE).stdout
    compiled = run([str(compiler), *argv], check, stdout=subprocess.PIPE).stdout
    header = "== Go ==\n"
    output = "16\n"
    if not compiled.startswith(header) or not compiled.endswith("\n" + output):
        raise RuntimeError("native compiler did not dump and execute the expected program")
    (check / "sum.go").write_text(compiled[len(header):-len(output)])
    if compiled != expected:
        (check / "reference.go").write_text(expected.removeprefix(header).removesuffix(output))
        raise RuntimeError("native gomlc output differs from the release compiler")
    result = run(["go", "run", "sum.go"], check, stdout=subprocess.PIPE,
                 env=dict(os.environ, GOWORK="off"))
    if result.stdout != "16\n":
        raise RuntimeError(f"native compiler generated incorrect execution output {result.stdout!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler_source", type=Path, help=f"matching v{RELEASE} GoML checkout")
    parser.add_argument("--project", type=Path, help="module to compile, defaulting to gomlc itself")
    parser.add_argument("--entry", default="gomlc::cmd::gomlc", help="project command package")
    parser.add_argument("--output", type=Path, default=goir / "_artifact/anf-bootstrap")
    args = parser.parse_args()
    source = args.compiler_source.resolve()
    project = (args.project or (source / "gomlc")).resolve()
    stage = args.output.resolve()
    stage.mkdir(parents=True, exist_ok=True)
    compiler = prepare_driver(source, stage)
    # The matching goml driver owns package discovery, dependencies, world and linker arguments.
    target = stage / "matched-workload"
    build = ["goml", "build", "--jobs", "4", "--compiler", str(compiler), "--target-dir", str(target)]
    run(build, project)
    plan = run([*build, "--dry-run"], project, stdout=subprocess.PIPE).stdout
    for line in plan.splitlines():
        argv = shlex.split(line)
        if len(argv) < 2 or Path(argv[0]).name != "gomlc" or argv[1] != "link":
            continue
        if "--entry" not in argv or argv[argv.index("--entry") + 1] != args.entry:
            continue
        directory = stage / "native-package"
        env = dict(os.environ, GOML_NATIVE_ANF_OUTPUT=str(directory))
        run([str(compiler), *argv[1:]], project, env=env)
        program = stage / "native-program"
        qualifying = args.entry == "gomlc::cmd::gomlc"
        if qualifying:
            prefix = stage / "native-toolchain"
            (prefix / "bin").mkdir(parents=True, exist_ok=True)
            lib = prefix / "lib"
            if not lib.exists():
                lib.symlink_to(stage / "prefix/lib", target_is_directory=True)
            program = prefix / "bin/gomlc"
        run(["go", "build", "-o", str(program), "."], directory, env=dict(os.environ, GOWORK="off"))
        if qualifying:
            alias = stage / "native-program"
            alias.unlink(missing_ok=True)
            alias.symlink_to(program.relative_to(stage))
            qualify_compiler(program, compiler, stage)
            # Build a separate compiler world with the newly linked native compiler.
            native_prefix = stage / "native-rebuild-toolchain"
            native = install_compiler(program, native_prefix, source)
            compare_world(compiler.parent.parent, native_prefix)
            rebuilt = stage / "native-rebuild"
            run(["goml", "build", "--jobs", "4", "--compiler", str(native),
                 "--target-dir", str(rebuilt)], project)
            compare_packages("compiler", target / "build/pkg", rebuilt / "build/pkg")
        return
    raise RuntimeError("link plan contains no entry " + args.entry)


if __name__ == "__main__":
    main()
