# Performance analysis and optimization priorities

## Main finding

The largest measured costs are outside path discovery. TypeScript project compilation averages about 1.98 seconds, and every Pony compilation averages about 3.6 to 3.8 seconds. The resolver itself is below 50 ms for Python and JavaScript and below 10 ms for SQLite.

The follow-up profiling session is documented in [PROFILING_RESULTS.md](PROFILING_RESULTS.md).

The current data points to process startup, repeated toolchain work, and Pony compiler initialization as the first optimization targets. It does not measure runtime throughput of the generated bindings.

## Profile-guided interpretation

### Pony futex activity

The syscall trace makes `futex` look dominant only within the traced syscall subset: futex calls account for about 98.94–99.00% of traced syscall time, with 1,101–1,273 calls. Their measured traced time is approximately 0.23–0.40 seconds, however, versus roughly 3.7 seconds of wall time and roughly 3.6 seconds of user CPU. Therefore futex activity is evidence of synchronization in the multithreaded compiler/runtime, not evidence that futex waiting is the dominant full-build cost. `strace` also perturbs timing, so these values should be treated as directional.

The empty Pony project and generated bridge projects are within tens of milliseconds of one another. This makes generated bridge size, dependency discovery, and filesystem I/O unlikely explanations for the fixed compile cost. A futex-focused patch in this repository would be premature until a user-space sampling profile identifies the CPU-heavy Pony phases.

Prioritized actions are:

1. **Measure before changing synchronization:** compare the existing no-bridge baseline with representative bridges; collect a `perf` or equivalent sampling profile where available; repeat cold and warm package/output-state runs; and record any compiler-supported phase timings. Test CPU affinity or constrained parallelism only as controlled experiments, not as defaults.
2. **Reduce invocations in this repository and CI:** do not recompile unchanged generated bridges; cache validated artifacts using a key containing the Pony compiler version, target architecture, generated-source hash, library paths, and relevant flags; and parallelize independent integration jobs rather than making one compiler invocation do unrelated work.
3. **Escalate compiler changes upstream:** if sampling shows lock or scheduler contention, investigate work partitioning, global synchronization, and reuse of builtin/runtime artifacts in ponyc itself. The [Pony build guidance](https://www.ponylang.io/contribute/compiler/building-ponyc-from-source/) documents parallel compiler builds and instrumentation options, but those options concern building/debugging ponyc and are not proof that a target compilation should use fewer threads. LTO is likewise a compiler-build experiment, not a bridge-level fix.

### TypeScript V8 findings and mitigations

The V8 profile has 2,228 samples across 7,453 nodes. Garbage collection, compiler internals, scanning, binding, symbol lookup, and structural type comparisons are all represented; no single pathological user function dominates. A follow-up `--extendedDiagnostics` run measured 64 files, 56,131 library-declaration lines, 1.42 seconds of checking, and only 0.01 seconds of emit in the normal fixture. `--noEmit` saved just 0.13 seconds, so it does not address the main cost.

The highest-value change is to preserve and reuse compiler state: enable an opt-in incremental mode with a controlled `tsBuildInfoFile`, and support project references with `tsc --build` for multi-project inputs. On this fixture, the first incremental build remained about 2.13 seconds, but an unchanged second build fell to 0.68 seconds wall time and 0.53 seconds of TypeScript-reported time. The [TypeScript performance guide](https://github.com/microsoft/TypeScript/wiki/Performance), [incremental option documentation](https://www.typescriptlang.org/tsconfig/incremental.html), and [project references documentation](https://www.typescriptlang.org/docs/handbook/project-references.html) support these approaches.

Implement freshness caching only with a deterministic invalidation key covering `tsconfig.json`, all source and declaration inputs, compiler path and version, relevant compiler options, environment-sensitive resolution inputs, and the Node boundary configuration. An explicit validation-only/no-emit mode can be useful when callers do not need JavaScript artifacts, but it must be documented because it still type-checks and should not be confused with skipping compilation. `skipLibCheck` may be offered as an opt-in tradeoff after correctness review; it can reduce declaration checking but weakens diagnostics. Project references should be introduced at meaningful boundaries, not by splitting into many tiny projects whose shared declarations are repeatedly checked.

## Evidence from the baseline

| Operation | Median |
|---|---:|
| SQLite discovery | 9.36 ms |
| Python discovery | 44.50 ms |
| JavaScript discovery | 49.30 ms |
| Rust production | 71.17 ms |
| Go production | 216.20 ms |
| TypeScript compile plus discovery | 1,990.83 ms |
| Pony compile: SQLite | 3,598.38 ms |
| Pony compile: TypeScript | 3,751.78 ms |
| Pony compile: JavaScript | 3,736.94 ms |

The Go and Rust production timings include native build tools. Their variance is larger than the simple discovery frontends because compiler caches, linker work, and generated artifact checks affect each run.

## Bottleneck 1: repeated Pony compiler startup

All five Pony fixture builds cluster around 3.6–3.8 seconds. The fixture sizes differ, but their total compile times are close. That pattern indicates that builtin package compilation and compiler startup dominate these small projects.

Potential actions:

1. Measure a no-bridge Pony hello-world project to establish the fixed compiler floor.
2. Compare a warm output directory with a fresh output directory.
3. Reuse Pony package caches where the compiler supports it.
4. Add a benchmark for generated source size and reachability separately from process startup.
5. Avoid recompiling unchanged generated bridges in CI when only a consumer actor changed.

A cache would help CI and iterative development more than the resolver itself. It requires a correctness key containing Pony compiler version, target architecture, generated source hash, library paths, and relevant compiler flags.

## Bottleneck 2: TypeScript compilation on every resolve

The TypeScript frontend averages 1,990.83 ms because it always invokes `tsc --project`. This is correct for stale-output protection, but it makes repeated resolution expensive.

Potential actions:

- check `tsconfig.json`, source, and compiler version fingerprints before invoking `tsc`;
- allow an explicit `incremental` or `no_emit` policy when the caller controls freshness;
- use TypeScript project references or `tsc --build` for multi-project workspaces;
- expose the compiler command and elapsed time in manifest provenance;
- separate “validate project” from “resolve Node-API boundary” in the Python API so callers can avoid redundant work.

Do not reuse compiled output without a deterministic invalidation rule. A stale TypeScript build is worse than a slower resolver.

## Bottleneck 3: Go and Rust production toolchains

Go production averages 216.20 ms. Rust production averages 71.17 ms after the fixture and Cargo build state are already present. These times include external command startup and artifact validation.

Potential actions:

- record whether the build was incremental or clean;
- avoid rebuilding when the package content, toolchain version, and output artifact hash are unchanged;
- offer a caller-selected output directory for stable cache reuse;
- include compiler and linker command versions in provenance;
- benchmark clean and warm builds separately.

The current three-iteration sample is too small for a release threshold. Use at least 10 iterations for warm builds and 5 for clean builds before changing behavior.

## Bottleneck 4: subprocess probes in discovery frontends

Python discovery averages 44.50 ms and JavaScript discovery averages 49.30 ms. Both launch an external interpreter to obtain installation metadata. This is acceptable for a one-time CLI operation, but repeated API calls pay the full cost.

Potential actions:

- add an in-process cache keyed by executable path and relevant environment variables;
- expose a `ResolvedTarget` cache only for immutable path and version data;
- avoid caching failure results for long periods because installations can change;
- add a `--no-cache` diagnostic switch if caching is introduced.

The cache must include the executable’s modification metadata, environment variables such as `NODE_HOME`, and the frontend version.

## Bottleneck 5: libclang parsing and generated source size

The current report does not isolate parse and emit time. SQL headers produce hundreds of bindable functions and constants, while Node-API produces a much smaller subset. The full Pony compile numbers do not reveal how much time libclang parsing contributes.

Add separate measurements for:

- `parse_header()` only;
- `emit_pony()` only;
- generated source bytes and declaration counts;
- `ponyc` compile of a hand-written equivalent with the same package structure.

If parsing becomes material, narrow facades should be preferred over entire umbrella headers. That improves ABI review quality and reduces generated source size at the same time.

## Benchmark design improvements

The baseline should be extended with:

- a no-bridge Pony baseline;
- cold versus warm toolchain runs;
- clean versus incremental Go and Rust builds;
- TypeScript no-op rebuild behavior;
- source size and declaration counts;
- resident memory for resolver and compiler processes;
- a local runtime call benchmark for one representative generated function;
- 10 or more iterations for stable warm-build estimates.

Each result should retain architecture, operating system, compiler versions, fixture commit, and cache state.

## Priority order

1. Establish the Pony compiler floor and warm/cold distinction.
2. Add parse/emit timing so generated-source cost is visible.
3. Add safe cache fingerprints for TypeScript, Go, Rust, Python, and JavaScript resolution.
4. Add a TypeScript incremental-build option with stale-output tests.
5. Evaluate Pony compile caching or CI artifact reuse.
6. Measure runtime FFI overhead only after the generated package and wrapper APIs are stable.

## Regression thresholds

Keep the existing same-host rule of twice the median baseline for resolver and compiler operations. For TypeScript, report project compilation separately from Node-API discovery before applying the threshold. For runtime calls, define a workload and payload size first; compiler timings cannot serve as a proxy for runtime performance.
