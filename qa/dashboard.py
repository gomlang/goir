"""Aggregate native corpus measurements and compare against the last successful run."""
import argparse
import csv
import json
from pathlib import Path
import re
import statistics


def read_rows(path):
    with path.open() as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def measurements(directory):
    builds = read_rows(directory / "codegen.tsv")
    ticks = sum(int(row["optimize_ns_median"]) + int(row["emit_ns_median"]) for row in builds)
    result = {
        "compile_ir_per_second": round(sum(int(row["input_ir_instructions"]) for row in builds) * 1e9 / ticks),
        "peak_compiler_rss_bytes": int((directory / "compiler-rss.txt").read_text().split()[1]) * 1024,
        "encoded_text_bytes": sum(int(row["encoded_bytes"]) for row in read_rows(directory / "encoded-code.tsv")),
    }
    runtime = {}
    for name, ns in re.findall(r"^(Benchmark\w+)-\d+\s+\d+\s+([\d.]+) ns/op", (directory / "benchmarks.txt").read_text(), re.M):
        runtime.setdefault(name, []).append(float(ns))
    if not runtime:
        raise ValueError("missing native runtime samples")
    result.update({name + "_ns_per_op": statistics.median(values) for name, values in sorted(runtime.items())})
    if any(value <= 0 for value in result.values()):
        raise ValueError("invalid benchmark measurement")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--max-factor", type=float, default=2.0)
    args = parser.parse_args()
    current = measurements(args.artifacts)
    baseline = json.loads(args.baseline.read_text()) if args.baseline and args.baseline.exists() else {}
    (args.artifacts / "performance.json").write_text(json.dumps(current, indent=2) + "\n")
    print("| Metric | Current | Baseline | Regression factor |\n|---|---:|---:|---:|")
    failed = False
    for name, value in current.items():
        previous = baseline.get(name)
        factor = (previous / value if name == "compile_ir_per_second" else value / previous) if previous else None
        failed |= factor is not None and factor > args.max_factor
        print(f"| {name} | {value:g} | {previous or '—'} | {format(factor, '.2f') if factor is not None else '—'} |")
    if failed:
        raise SystemExit("performance regression exceeds configured factor")


if __name__ == "__main__":
    main()
