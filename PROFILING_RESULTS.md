# Automated profiling results

## Session summary

The profiling session ran on the Linux arm64 sandbox on 2026-12-19 with Pony 0.78.2, Node.js 22.23.4, and TypeScript 6.0.3. It measured three fresh `ponyc` builds for an empty project and three generated bridge projects. It also measured three cold and three warm TypeScript compilations, captured a V8 CPU profile, and collected syscall summaries with `strace -f -c`.

The session confirms two separate costs:

- Pony compilation has a large fixed cost that is present even for an empty project.
- TypeScript compilation performs substantial JavaScript CPU work and allocation for a very small project.

The profiling harness was `/tmp/pony_bridge_profile.py`. Structured results were written to `/tmp/pony_bridge_profile_results/results.json`. The TypeScript V8 profile was written to `/tmp/pony_bridge_profile_results/typescript.cpuprofile`.

## Pony compiler results

| Project | Mean wall time | Mean user CPU | Mean system CPU | RSS range |
|---|---:|---:|---:|---:|
| Empty Pony project | 3,669.5 ms | 3.59 s | 0.07 s | 219–222 MiB |
| JavaScript bridge | 3,712.6 ms | 3.63 s | 0.07 s | 236–236 MiB |
| SQLite bridge | 3,691.3 ms | 3.61 s | 0.07 s | 235–235 MiB |
| TypeScript/Node-API bridge | 3,719.4 ms | 3.63 s | 0.09 s | 236–236 MiB |

The bridge builds differ from the empty project by only tens of milliseconds. The generated bindings do not explain the approximately 3.7-second compile time for these small fixtures. The dominant cost is the Pony compiler and builtin/runtime work.

The average process consumed approximately 3.6 seconds of user CPU and less than 0.1 seconds of system CPU. This points away from filesystem or kernel time as the primary wall-clock bottleneck.

## Pony syscall profile

`strace -f -c` reported the following dominant syscall:

| Project | `futex` share of traced syscall time | Futex calls | Total traced syscall time |
|---|---:|---:|---:|
| Empty Pony project | 98.94% | 1,273 | 230.5 ms |
| JavaScript bridge | 99.00% | 1,101 | 396.4 ms |

The futex activity is consistent with multithreaded compiler/runtime synchronization. It does not imply that futex calls account for the full 3.7-second wall time. The traced syscall time is only about 0.23–0.40 seconds, while most time is user-space CPU work.

The empty project created 3,407 traced syscalls. The JavaScript project created 3,389. The similar counts support the fixed-cost conclusion.

## TypeScript process results

| Mode | Mean wall time | Mean user CPU | Mean system CPU | RSS range |
|---|---:|---:|---:|---:|
| Cold output directory | 1,890.3 ms | 3.86 s | 0.10 s | 194–198 MiB |
| Warm output directory | 1,907.4 ms | 3.86 s | 0.11 s | 192–197 MiB |

The warm run is not materially faster than the cold run. The frontend invokes a fresh `tsc` process each time, so the existing output directory does not avoid compiler startup, program creation, binding, or type checking.

User CPU time is about twice wall time because the compiler uses parallel work in the Node process or its worker activity. The process still consumes nearly 200 MiB RSS for the tiny fixture.

## TypeScript diagnostic split

An additional run used `--extendedDiagnostics` and compared normal output, `--noEmit`, and an incremental configuration with `.tsbuildinfo`:

| Mode | Wall time | TypeScript total | Check time | RSS | Types |
|---|---:|---:|---:|---:|---:|
| Normal | 2.19 s | 1.98 s | 1.42 s | 193 MiB | 27,946 |
| `--noEmit` | 2.05 s | 1.85 s | 1.33 s | 194 MiB | 27,946 |
| Incremental first build | 2.13 s | 1.91 s | 1.37 s | 197 MiB | 27,946 |
| Incremental unchanged build | 0.68 s | 0.53 s | not reported | 126 MiB | 85 |

The fixture contains only two TypeScript lines but loads 64 files and 56,131 lines of library declarations. Type checking, rather than JavaScript emission, is the main measured TypeScript cost. `--noEmit` saves only about 0.13 seconds because it still performs program construction, binding, and checking.

The incremental result is the strongest optimization signal. The first build has normal cost, but the unchanged second build is about three times faster wall-clock and uses substantially less memory. TypeScript documents that `incremental` persists project state in `.tsbuildinfo`, and its project-reference build mode uses up-to-date checks to rebuild only affected projects ([incremental option](https://www.typescriptlang.org/tsconfig/incremental.html), [project references](https://www.typescriptlang.org/docs/handbook/project-references.html)).

## TypeScript V8 CPU profile

The profile contained 2,228 samples across 7,453 nodes. The most frequently sampled categories were:

| Samples | Category or function | Interpretation |
|---:|---|---|
| 108 | V8 garbage collector | Allocation and reclamation are a visible part of the run. |
| 84 | Unnamed `_tsc.js` frames | Compiler startup and internal dispatch. |
| 40 | `scan` | Lexical scanning of source and declaration text. |
| 37 | `addInheritedMembers` | Type/member construction. |
| 36 | `getPropertyOfType` | Type lookup. |
| 26 | `recursiveTypeRelatedTo` | Type relation checking. |
| 26 | `propertiesRelatedTo` | Structural type comparison. |
| 25 | `resolveNameHelper` | Symbol/name resolution. |
| 25 | `isRelatedTo` | Type compatibility checking. |
| 20 | `bindChildren` | Binder traversal. |
| 20 | `checkSourceElementWorker` | Type-checking source elements. |

The profile does not show a single pathological user function. It shows normal TypeScript compiler phases plus garbage collection. The main optimization opportunity is therefore avoiding unnecessary compiler invocations, not tuning the example source.

The official [TypeScript performance guidance](https://github.com/microsoft/TypeScript/wiki/Performance) recommends `--extendedDiagnostics` for phase timing and supports project references for reducing repeated checking across project boundaries.

## Bottleneck ranking

### 1. Pony compiler fixed startup and builtin work

An empty Pony project takes essentially as long as the generated bridge projects. Reducing generated declarations will not materially reduce this cost for small bridges. The next experiment should compare compiler versions, warm versus fresh package state, and any supported incremental or package-cache mechanism.

### 2. Repeated TypeScript process creation and checking

Cold and warm output times are almost identical. The frontend should use a content-and-toolchain fingerprint before rerunning `tsc`, or expose a clearly documented validated-output mode for callers that already ran the compiler.

A safe fingerprint should include:

- `tsconfig.json` content;
- all included source and declaration file metadata or hashes;
- TypeScript compiler path and version;
- relevant environment and compiler options;
- the Node boundary configuration.

A stale-output test is required before adding reuse.

### 3. TypeScript allocation and type checking

Garbage collection and checker functions are prominent in the CPU profile. For large projects, project references and incremental compilation are likely more effective than changing the Pony bridge. The frontend should support `tsc --build` or a caller-selected project build policy only after the output and manifest semantics are defined.

### 4. Pony compiler synchronization

Futex waits dominate the traced syscall time. This is a compiler/runtime synchronization detail rather than evidence that bridge discovery is slow. A lower-level CPU profiler such as `perf` would be needed to attribute user-space CPU time to Pony compiler phases.

## Recommended next experiments

1. Profile an empty Pony project with a warm compiler/package cache and compare it with the current fresh-output result.
2. Run `ponyc` under a supported sampling profiler to separate frontend, reachability, LLVM, and linker CPU time.
3. Add a no-op TypeScript compilation benchmark with `--noEmit` to separate emit cost from program/checker cost.
4. Compare `tsc --incremental` and `tsc --build` on a multi-file fixture.
5. Add TypeScript resolver fingerprinting and measure cache-hit versus cache-miss latency.
6. Measure `parse_header()` and `emit_pony()` separately; the current compiler profile does not cover those Python stages.
7. Repeat all measurements on a clean checkout and record cache state explicitly.

## Conclusions

The current benchmark baseline should not be optimized by narrowing JavaScript or SQL generated declarations alone. The immediate engineering value is in avoiding redundant TypeScript compiler work and investigating Pony compiler cache or startup behavior. Runtime FFI overhead remains unmeasured and needs a separate benchmark that invokes representative generated functions.
