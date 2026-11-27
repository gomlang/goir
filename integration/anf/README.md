# GoML ANF backend

This GoML module accepts the compiler’s verified, monomorphized `gomlc::anf::File`. Its entry point `lower(file)` returns a verified goir module. Scalar operations, local assignments, short-circuit branches, recursive joins, direct and indirect calls are lowered through `goir::Frontend`. Local tuples, arrays and enum payloads use aligned fields. Escaping objects use Go heap allocations with pointer fields described by their concrete Go types. Captured closures carry typed code and environment fields. String and slice headers retain Go-managed backing storage. Enum matches use `BrTable`.

Run the integration suite with GoML v0.1.62 and a matching compiler source checkout. The script supplies both modules through a local workspace and locates the compiler's builtin resources.

```sh
integration/anf/validate.sh /path/to/goml
```

The tests compile GoML source through the real frontend and execute generated amd64 Go assembly. The `native` example accepts a single source file with a unit-returning `main` and an output directory. Build the output directory with `go build .`.

The adapter reports an unsupported operation when it encounters a representation it cannot lower. The full linked compiler currently requires additional runtime and foreign operations. Run the bootstrap workload using the production package linker with the command below. It builds a staged compiler in the artifact directory, generates all compiler package artifacts, and attempts to emit and build a native executable.

```sh
python3 integration/anf/bootstrap.py /path/to/goml
```

## Native standard-library and compiler tests

Run the upstream v0.1.62 suites on Linux/amd64 from this repository.

```sh
python3 integration/anf/qa.py /path/to/goml --suite all
```

The harness asks the matching GoML toolchain for its test plan and test descriptors. It checks the number of tests in every package against the release inventory, then runs the production test linker and ANF adapter separately for each selected package. Each test entry must have its own native assembly function. The driver supplies the original test ID, boolean or string arguments, module working directory, seed and timeout. Failed packages and binaries are retained under the output directory.

Use `--package std::math::bits::tests` to isolate a package, `--include-ignored` to run deliberately ignored upstream cases, or `--suite compiler --shard 1/8` to select a deterministic subset of compiler packages. A second invocation can reuse the staged driver with `--compiler OUTPUT/prefix/bin/gomlc`.
