# Language and Ecosystem Bridge Roadmap

## Planning principles

The project should prioritize ecosystems that add capabilities Pony users cannot reasonably obtain from the existing standard library and mature Pony packages. A language is not selected merely because it is popular. It must provide a stable boundary, a maintainable release model, and a useful capability category such as databases, machine learning, graphics, cryptography, observability, browser automation, or a well-established systems library.

The current generator is strongest when the target exposes a C ABI. Managed runtimes should be added through a separate protocol-bridge layer rather than by forcing unsafe runtime embedding into the C-ABI generator.

## Current coverage

| Module | Pattern | Boundary | Status | Main prerequisite |
|---|---|---|---|---|
| Python | Discovery | CPython `Python.h` + shared `libpython` | Implemented | Python development package with shared libpython |
| CUDA | Discovery | CUDA headers + shared toolkit libraries | Implemented | CUDA toolkit and matching development libraries |
| SQL | Discovery | SQLite, PostgreSQL, MySQL/MariaDB, or ODBC C clients | Implemented | Database client development package |
| Go | Production | `go build -buildmode=c-shared` + cgo header | Implemented | Go package with C-exported API |
| Rust | Production | Cargo library + `cbindgen` header | Implemented | Rust crate with C ABI exports and cbindgen |
| JavaScript | Discovery | Node-API header + linkable `libnode` | Implemented | Node development headers and linkable runtime |
| TypeScript | Production + discovery | `tsc` output + Node-API boundary | Implemented | TypeScript compiler plus Node development files |
| OpenSSL / TLS | Discovery + reviewed wrapper | OpenSSL 3.x facade, shared `libssl` + `libcrypto`, typed TLS ownership layer | Implemented on review branch | OpenSSL 3.x development headers and shared libraries |

“Implemented” here means a resolver module and CLI path exist. It does not mean every host has the required external SDK or that every foreign declaration is bindable.

## Build order

### Phase 0 — Stabilize the generator

Before broadening language coverage, finish the shared contract:

- add resolver tests for every existing frontend;
- add a `ponyc` integration harness with explicit skip reasons for absent SDKs;
- add a generated-output validation step that compiles a tiny real C library;
- add frontend provenance and tool-version reporting to the CLI;
- keep `libclang`, Pony compiler, and optional toolchains versioned in CI where licenses permit;
- separate generated C-ABI bindings from hand-written Pony safety wrappers.

### Phase 1 — High-value native libraries

These give Pony immediate practical reach while reusing the discovery pattern:

1. **libcurl** — HTTP, proxy, TLS, upload, and protocol support. A thin raw binding is insufficient; pair it with an actor-safe Pony wrapper and cancellation rules. See `LIBCURL_BRIDGE_SPEC.md` and `LIBCURL_NEXT_MILESTONE.md`.
2. **OpenSSL / TLS follow-ons** — selected uncovered cryptographic primitives after the reviewed TLS surface is stable. Prefer existing Pony SSL packages where they already cover the need.
3. **libuv** — evented I/O and integration with existing native services. Carefully document event-loop ownership because Pony already has its own scheduler.
4. **MessagePack / Protocol Buffers C runtimes** — efficient cross-language serialization. Prefer a protocol-level package when a pure Pony implementation is adequate.
5. **Graphics and media** — SDL2, GLFW, Vulkan loader, FFmpeg, or OpenAL, selected by actual Pony project demand rather than as a broad batch.

Each module needs platform matrices, system-package names, license review, and smoke programs that link and execute on Linux at minimum.

### Phase 2 — Data and scientific ecosystems

1. **BLAS/LAPACK** — numerical computing with stable Fortran/C surfaces; start with CBLAS to avoid Fortran ABI variability.
2. **ONNX Runtime** — portable inference without binding every ML framework; use its C API and document provider libraries.
3. **SQLite extensions and PostgreSQL advanced APIs** — add only capabilities not covered by the current SQL frontend.
4. **Apache Arrow C Data Interface** — zero-copy data exchange between Pony and Python/Rust/Go/Java ecosystems.
5. **HDF5 or NetCDF** — scientific storage if Pony users demonstrate demand; both require careful native resource lifetimes.

### Phase 3 — Managed-runtime protocol bridges

These should not be implemented as direct C-ABI frontends:

- Python package workers for NumPy, pandas, PyTorch, and scientific packages;
- JavaScript/TypeScript workers for npm-only libraries;
- JVM workers for Apache Kafka clients, Spark-adjacent tooling, or Java-only SDKs;
- .NET workers for enterprise SDKs;
- Ruby or PHP workers only when a specific high-value library justifies the operational dependency.

The shared process bridge should define framed messages, schema/version negotiation, bounded payloads, startup health checks, request IDs, timeouts, cancellation, crash restart policy, and a Pony actor API. Build that substrate once, then add language-specific worker packages.

### Phase 4 — Additional compiled languages

Add a frontend only when its C ABI production workflow is sufficiently standard:

- **Zig** — likely a discovery/production frontend around `export` functions and generated headers; verify stable shared-library output first.
- **Swift** — C-compatible `public` exports are possible, but platform/toolchain availability makes this macOS/Linux-specific initially.
- **Kotlin/Native** — use generated C headers where the target can produce a stable native library; do not confuse this with JVM Kotlin.
- **D** — consider only after confirming a stable `extern(C)` shared-library workflow and a maintained header-generation tool.
- **Fortran** — prefer C interoperability (`ISO_C_BINDING`) and CBLAS-like interfaces over compiler-specific Fortran ABI bindings.
- **Ada** — use explicit C exports only; defer until a concrete safety-critical or systems use case exists.

## Explicitly deferred or rejected by default

- **C++:** use hand-written `extern "C"` shims for selected libraries; do not attempt general C++ header translation.
- **Java/JVM:** protocol worker, not direct JNI binding in the generator.
- **C#/.NET:** protocol worker or a deliberately scoped C ABI library; no general CLR embedding.
- **Ruby/PHP:** protocol worker only, and only for a named high-value dependency.
- **Kotlin/JVM, Scala, Groovy:** covered by the JVM worker rather than separate native frontends.
- **R:** protocol worker for R-specific statistical packages; use Arrow or C libraries for shared data exchange.
- **MATLAB:** defer; licensing and deployment make a generic bridge unsuitable.
- **Haskell, OCaml, Erlang/Elixir:** evaluate only for a specific library with an explicit C ABI; language popularity alone is not enough.

## Module checklist

Every roadmap item must produce these artifacts in order:

1. a design note naming the capability and boundary pattern;
2. a resolver or protocol worker with explicit prerequisites;
3. a manifest schema extension only if existing provenance fields are insufficient;
4. unit tests for path discovery and refusal cases;
5. one clean-checkout example;
6. a `ponyc` compile test;
7. an actual runtime smoke test;
8. a platform and licensing note;
9. a decision record explaining why the next module should be prioritized.

This order keeps the project coherent: stabilize the generator, add high-value native capabilities, build one reusable managed-runtime protocol substrate, then expand selectively into additional compiled ecosystems.
