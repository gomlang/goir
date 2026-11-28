#!/usr/bin/env python3
"""Run the release stdlib and compiler test packages through the native ANF backend."""

import argparse
import contextlib
import fcntl
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import tempfile

from bootstrap import RELEASE, WORLD, prepare_driver

HERE = Path(__file__).resolve().parent
SUITES = {"stdlib": "lib/std", "compiler": "gomlc"}


def checked(argv, directory, **kwargs):
    return subprocess.run(argv, cwd=directory, check=True, text=True, **kwargs)


def inventory(descriptors):
    tests = {}
    for desc in descriptors:
        if desc["id"] in tests:
            raise ValueError("duplicate upstream test ID " + desc["id"])
        tests[desc["id"]] = (desc["package"], desc["symbol"], desc["ignored"], desc["arguments"])
    return tests


@contextlib.contextmanager
def stage_lock(stage, name):
    with (stage / (name + ".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def test_plan(project, compiler, target, jobs):
    args = ["goml", "test", "--compiler", str(compiler), "--target-dir", str(target),
            "--jobs", str(jobs)]
    checked([*args, "--no-run"], project, env=dict(os.environ, GOML_NATIVE_ANF_TEST_INVENTORY="1"))
    result = checked([*args, "--dry-run"], project, stdout=subprocess.PIPE)
    commands = [shlex.split(line) for line in result.stdout.splitlines()]
    links = [cmd for cmd in commands if cmd[1:2] == ["test-link"]]
    if not links:
        raise ValueError(f"missing reference test links for {project}")
    # Each package's test Core references production interfaces. Reuse the driver's
    # dependency graph so unrelated packages and their test roots stay out of the link.
    deps = {}
    roots = {}
    production = {}
    for cmd in commands:
        if cmd[1:2] not in (["build"], ["test-build"]) or "--package" not in cmd:
            continue
        core = cmd[cmd.index("--output") + 1] + ".core"
        deps[core] = [
            str(Path(cmd[i + 1]).with_suffix(".core"))
            for i, arg in enumerate(cmd) if arg == "--interface-path"
        ]
        package = cmd[cmd.index("--package") + 1]
        if cmd[1] == "test-build":
            roots[package] = core
        else:
            production[package] = core
    for package, root in roots.items():
        base = production.get(package)
        if base in deps[root]:
            deps[root] = [edge for edge in deps[root] if edge != base] + deps[base]
    return links, deps, roots


def core_inputs(package, deps, roots):
    pending = [roots[package]]
    inputs = set()
    while pending:
        core = pending.pop()
        if core in inputs:
            continue
        if core not in deps:
            if not Path(core).is_file():
                raise ValueError(f"missing Core dependency {core}")
        inputs.add(core)
        pending.extend(deps.get(core, ()))
    return sorted(inputs)



def native_link(compiler, project, directory, link, package, inputs):
    args = []
    start = link.index("--input") + 1
    end = next(i for i in range(start, len(link)) if link[i].startswith("--"))
    it = iter(link[2:start] + inputs + link[end:])
    for arg in it:
        if arg == "--package":
            next(it)
        elif arg in ("--output", "--manifest"):
            next(it)
            args.extend([arg, str(directory / ("unused.go" if arg == "--output" else "tests.json"))])
        else:
            args.append(arg)
    argv = [str(compiler), "test-link", *args, "--package", package]
    setting = {"GOML_NATIVE_ANF_TEST_OUTPUT": str(directory)}
    (directory / "link-command.json").write_text(
        json.dumps({"cwd": str(project), "env": setting, "argv": argv}, indent=2) + "\n"
    )
    try:
        checked(argv, project, env=dict(os.environ, **setting))
    except subprocess.CalledProcessError as error:
        raise ValueError(f"native test-link exited {error.returncode}; see {directory}/link-command.json") from error
    return json.loads((directory / "tests.json").read_text())


def runner_source(tests):
    cases = []
    symbols = set()
    for case in tests:
        symbol = "Goml" + hashlib.sha256(case["symbol"].encode()).hexdigest()
        symbols.add(symbol)
        args = []
        for arg in case["arguments"]:
            if arg["kind"] == "string":
                args.append("boxed(" + json.dumps(arg["value"], ensure_ascii=False) + ")")
            elif arg["kind"] == "bool" and arg["value"] in ("true", "false"):
                args.append(arg["value"])
            else:
                raise ValueError(f"unsupported upstream test argument {arg}")
        cases.append("case " + json.dumps(case["id"], ensure_ascii=False) + ": " + symbol
                     + "(" + ",".join(args) + ")")
    source = '''package main
import ("os"; "unsafe")
func boxed(s string) *byte { return (*byte)(unsafe.Pointer(&s)) }
func main() {
    if len(os.Args) != 2 {panic("expected one test ID")}
    switch os.Args[1] {
''' + "\n".join(cases) + '\ndefault: panic("unknown test ID")\n}\n}\n'
    return source, symbols


def run_package(project, compiler, stage, package, link, inputs, expected, args):
    target = stage / "native-tests" / package.replace("::", "/")
    target.mkdir(parents=True, exist_ok=True)
    # The hook must produce a fresh package, manifest and assembly for this invocation.
    directory = Path(tempfile.mkdtemp(dir=target))
    print("native package", directory, flush=True)
    try:
        tests = native_link(compiler, project, directory, link, package, inputs)
        actual = inventory(tests)
        if actual != expected:
            raise ValueError(f"{package}: native test manifest differs from reference")
        source, symbols = runner_source(tests)
        (directory / "runner.go").write_text(source)
        with (directory / "native_amd64.s").open() as assembly:
            for line in assembly:
                if line.startswith("TEXT ·"):
                    entry, marker, _ = line[len("TEXT ·"):].partition("(SB),")
                    if marker:
                        symbols.discard(entry)
                        if not symbols:
                            break
        if symbols:
            raise ValueError(f"{package}: missing native assembly body for {min(symbols)}")
        bindir = directory / "bin"
        bindir.mkdir()
        exe = bindir / "runner"
        checked(["go", "build", "-o", exe, "."], directory, env=dict(os.environ, GOWORK="off"))
        (directory / "lib").symlink_to(compiler.parents[1] / "lib", target_is_directory=True)
        environment = dict(os.environ, TZ="UTC", GOML_TEST_SEED=str(args.seed), GOML_TEST_SHARD="")
        if "GOML_TEST_GOML" not in environment:
            tool = shutil.which("goml")
            if not tool:
                raise ValueError("cannot locate goml for compiler subprocess tests")
            environment["GOML_TEST_GOML"] = tool
        environment.setdefault("GOML_TEST_GOMLC", str(compiler))
        environment.setdefault("GOML_TEST_COMPILER_WORLD",
                               str(compiler.parents[1] / "lib/compiler" / WORLD))
        passed = 0
        failed = []
        ignored = 0
        for test in tests:
            if test["ignored"] and not args.include_ignored:
                ignored += 1
                continue
            print("run", test["id"], flush=True)
            try:
                checked([exe, test["id"]], project, timeout=args.timeout, env=environment)
                passed += 1
            except (subprocess.SubprocessError, OSError) as error:
                failed.append(test["id"])
                print(f'failed {test["id"]}: {error}', flush=True)
        report = {"package": package, "found": len(tests), "passed": passed, "failed": failed, "ignored": ignored}
    except BaseException:
        print("retained failing package", directory, flush=True)
        raise
    if not failed:
        shutil.rmtree(directory)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler_source", type=Path)
    parser.add_argument("--output", type=Path, default=HERE.parents[1] / "_artifact/anf-ecosystem")
    parser.add_argument("--compiler", type=Path, help="reuse a staged compiler containing the native test-link hook")
    parser.add_argument("--reference-compiler", type=Path, help="reuse reference manifests and Core artifacts from a matching compiler")
    parser.add_argument("--suite", choices=["all", *SUITES], default="all")
    parser.add_argument("--package", action="append", help="run exact package names")
    parser.add_argument("--shard", default="1/1", help="one-based package shard, for example 2/8")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=1800, help="per-test seconds (default: 1800)")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--include-ignored", action="store_true")
    args = parser.parse_args()
    if platform.machine().lower() not in ("amd64","x86_64") or platform.system() != "Linux":
        parser.error("the native ANF adapter currently targets Linux/amd64")
    shard, total = map(int, args.shard.split("/"))
    if not 1 <= shard <= total or args.timeout < 1 or args.jobs < 1:
        parser.error("invalid shard, timeout or job count")
    stage = args.output.resolve()
    stage.mkdir(parents=True, exist_ok=True)
    root = args.compiler_source.resolve()
    if (root / "VERSION").read_text().strip() != RELEASE:
        parser.error(f"expected GoML v{RELEASE} source")
    if args.compiler:
        compiler = args.compiler.resolve()
    else:
        with stage_lock(stage, "toolchain"):
            compiler = prepare_driver(root, stage)
    reference_compiler = args.reference_compiler.resolve() if args.reference_compiler else compiler
    eligible = []
    counts = json.loads((HERE / "test_counts.json").read_text())
    for suite, path in SUITES.items():
        if args.suite not in ("all", suite):
            continue
        project = root / path
        all_counts = Counter()
        with stage_lock(stage, suite):
            links, deps, roots = test_plan(project, reference_compiler, stage / (project.name + "-baseline"), args.jobs)
        for link in links:
            inventory_path = Path(link[link.index("--manifest")+1])
            reference = inventory(json.loads(inventory_path.read_text()))
            for package in sorted({case[0] for case in reference.values()}):
                expected = {k:v for k,v in reference.items() if v[0]==package}
                all_counts[package] += len(expected)
                eligible.append((package, project, link, core_inputs(package, deps, roots), expected))
        if dict(sorted(all_counts.items())) != counts[suite]:
            raise ValueError(f"{suite}: upstream manifest counts differ from the v{RELEASE} inventory: {all_counts}")
    if args.package:
        missing = set(args.package)-{p for p, *_ in eligible}
        if missing:
            parser.error("unknown test packages: " + ", ".join(sorted(missing)))
        eligible = [item for item in eligible if item[0] in args.package]
    selected = sorted(eligible,key=lambda item:item[0])[shard-1::total]
    if not selected:
        parser.error("no packages selected for this shard")
    reports = []
    for package, project, link, inputs, expected in selected:
        print(f"{package}: {len(expected)} upstream tests",flush=True)
        try:
            reports.append(run_package(project, compiler, stage, package, link, inputs, expected, args))
        except (subprocess.SubprocessError, OSError, ValueError) as error:
            print(f"{package}: {error}", flush=True)
            reports.append({"package": package, "found": len(expected), "passed": 0,
                            "ignored": 0, "build_error": str(error)})
    print(json.dumps(reports, indent=2))
    print(f'{sum(r["passed"] for r in reports)} passed, {sum(r["ignored"] for r in reports)} ignored across {len(reports)} selected packages')
    if any(r.get("build_error") or r.get("failed") for r in reports):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
