# Bridge performance benchmarks

## Test environment

Measurements were collected on the repository’s Linux arm64 sandbox on 2026-12-19.

| Component | Version |
|---|---|
| Python | 3.12.3 |
| Node.js | 22.23.4 |
| TypeScript compiler | 6.0.3 |
| Go | 1.27.5 |
| Rust | 1.97.1 |
| Pony compiler | 0.78.2-c7a0a04 |
| libclang package | 18.1.1 |
| OpenSSL | system development libraries were not benchmarked in this run |

The values are host-specific. They are intended as a baseline for later same-host regression checks.

Interpretation and optimization priorities are documented in [PERFORMANCE_ANALYSIS.md](PERFORMANCE_ANALYSIS.md).

## Method

Resolver and production frontend timings use Python `time.perf_counter()` around the complete resolver call. Pony timings include a fresh `ponyc -o <new-output> <project>` process for each iteration. Each timing is wall-clock time and includes process startup.

The benchmark used these fixture types:

- Go: a c-shared package exporting `BridgeAdd`;
- Rust: a release `cdylib` with a cbindgen-generated header;
- SQLite: the system `sqlite3.h` and `libsqlite3`;
- JavaScript: the installed Node-API header and `libnode`;
- TypeScript: a small strict TypeScript project compiled with `tsc`, then resolved through Node-API.

The resolver runs used 10 iterations for JavaScript, Python, and SQLite, 5 iterations for TypeScript, and 3 iterations for Go and Rust. Pony compilation used 3 iterations per fixture. The table reports mean, median, minimum, and maximum values.

## Resolver and production timings

| Operation | Iterations | Mean ms | Median ms | Min ms | Max ms |
|---|---:|---:|---:|---:|---:|
| SQLite discovery | 10 | 9.40 | 9.36 | 9.03 | 9.98 |
| Python discovery | 10 | 44.75 | 44.50 | 43.48 | 47.29 |
| JavaScript Node-API discovery | 10 | 49.82 | 49.30 | 47.17 | 56.15 |
| Rust production resolver | 3 | 99.08 | 71.17 | 69.76 | 156.30 |
| Go production resolver | 3 | 237.58 | 216.20 | 213.07 | 283.48 |
| TypeScript compile plus Node-API discovery | 5 | 1,981.30 | 1,990.83 | 1,943.07 | 2,001.38 |

The SQL resolver is the fastest because it performs local path and package metadata checks. Python and JavaScript include subprocess probes. Go and Rust include their native production toolchains. TypeScript includes a full `tsc` project compilation on every run.

## Pony compilation timings

| Fixture | Iterations | Mean ms | Median ms | Min ms | Max ms |
|---|---:|---:|---:|---:|---:|
| TypeScript / Node-API | 3 | 3,686.06 | 3,751.78 | 3,513.49 | 3,792.93 |
| SQLite | 3 | 3,597.25 | 3,598.38 | 3,566.53 | 3,626.83 |
| Rust | 3 | 3,760.61 | 3,768.93 | 3,728.91 | 3,784.00 |
| Go | 3 | 3,758.72 | 3,763.33 | 3,729.20 | 3,783.63 |
| JavaScript / Node-API | 3 | 3,736.23 | 3,736.94 | 3,720.15 | 3,751.58 |

These compilation measurements are dominated by Pony compiler startup and builtin package work on this host. They are not foreign-runtime throughput measurements.

## Integration results

| Bridge | Resolver | Pony compile | Runtime smoke |
|---|---|---|---|
| C baseline | direct header | pass | `42` |
| Go | pass | pass | `42` |
| Rust | pass | pass | `42` |
| SQL / SQLite | pass | pass | `sql` |
| JavaScript / Node-API | pass | pass | `javascript` |
| TypeScript / Node-API | `tsc` pass | pass | `typescript` |
| Python | resolver pass | no bindable declarations from umbrella `Python.h` | expected refusal by CLI |
| CUDA | actionable refusal | not run | CUDA toolkit absent |

The Python result reflects the current parser scope. CPython’s umbrella header does not expose a useful directly bindable declaration set under the v1 rules, so the CLI refuses generation rather than creating an empty bridge.

## Recommended regression gates

Use the median values as the first same-host baseline. A later change should trigger investigation when:

- a discovery resolver exceeds twice its baseline median;
- Go or Rust production exceeds twice its baseline median;
- TypeScript compilation exceeds twice its baseline median;
- Pony compilation exceeds twice its baseline median;
- a previously passing compile or runtime smoke test fails.

Benchmark changes should record toolchain versions, architecture, fixture size, iteration count, and whether compiler caches were warm. These numbers should not be used as cross-machine performance claims.

## Reproduction

From the repository root, install the test extra and run the unit suite:

```sh
python -m pip install -e '.[test]'
python -m pytest tests/ -q
```

The benchmark harness used for this report is available at `/tmp/pony_bridge_benchmark.py` in the measurement environment. Recreate the integration fixtures, then rerun the same harness with the fixture paths updated for a clean checkout.
