# Pony Bridge Architecture

## Scope

`pony-bridge` is a binding generator. It does not make Pony understand another language’s source syntax, package manager, or runtime automatically. It resolves a target ecosystem to a stable boundary, parses the boundary’s C declarations, and emits a small Pony package plus a provenance manifest.

The generated package is intentionally a boundary layer. It is not a memory-safe wrapper for the foreign library unless the author adds one above the generated declarations.

## The three patterns used in this repository

### 1. Discovery frontend

A discovery frontend locates an already-installed C-ABI library and its headers. It returns a `ResolvedTarget` containing:

- `header_path`: the header to parse;
- `link_name`: the name used by Pony’s `use "lib:..."` directive;
- `search_paths`: directories used by Pony’s `use "path:..."` directive;
- `clang_args`: include paths and language flags for libclang;
- `notes`: reproducibility and provenance information written to `bridge.json`.

Current examples are `python`, `cuda`, `sql`, and `javascript`. They do not build or download the ecosystem. They inspect the local installation and fail with an actionable error when the development headers or linkable library are absent.

Use this pattern when the ecosystem already exposes a stable native ABI and the user is expected to install a system or vendor development package.

### 2. Production frontend

A production frontend runs the source ecosystem’s official toolchain to produce a C-compatible library and header, then hands those artifacts to the same parser/emitter pipeline.

Current examples are:

- `go`: `go build -buildmode=c-shared`, requiring a `package main` with C-exported functions;
- `rust`: `cargo build --release` plus `cbindgen`, requiring `#[no_mangle] pub extern "C"` exports;
- `typescript`: `tsc --project tsconfig.json`, followed by the Node-API discovery boundary.

Use this pattern when the source language can produce a stable C ABI as a first-class build artifact. The frontend must pin or record the toolchain and artifact provenance and must never infer a safe ABI from arbitrary language symbols.

### 3. Shim/protocol frontend

Some ecosystems do not expose a usable C ABI. A shim or protocol bridge is then required:

- a native shim translates a difficult but embeddable API into a small `extern "C"` surface; or
- an actor-owned process/protocol bridge communicates with a separately managed runtime using a bounded, versioned protocol.

The current repository describes this pattern but does not yet implement a generic shim generator or process bridge. JavaScript and TypeScript are intentionally limited to Node-API when used through the current C-ABI pipeline; arbitrary npm packages require a future protocol package rather than pretending that Node source exports are native symbols.

## Adding a new frontend

1. **Write the boundary decision first.** State why the target is meaningful to Pony, which of the three patterns applies, why the other two do not, and what the user must install.
2. **Create `pony_bridge/frontends/<name>.py`.** Export `resolve(spec: str = "", **opts) -> ResolvedTarget` and raise `FrontendError` for every missing or ambiguous prerequisite.
3. **Resolve, do not guess.** Locate headers, libraries, generated artifacts, and tool versions with the ecosystem’s own tooling where possible. Never silently select a static library when the bridge requires shared linking.
4. **Register the name** in `_KNOWN_FRONTENDS` in `pony_bridge/frontends/__init__.py`. Keep imports lazy so optional ecosystems do not make the base package unusable.
5. **Use the CLI contract:**
   ```sh
   pony-bridge add <bridge-name> --frontend <name> [frontend-spec]
   ```
   Direct C headers remain supported with:
   ```sh
   pony-bridge add <link-name> --header <header> [--lib-path <directory>]
   ```
6. **Add tests at three levels.** Unit-test deterministic path/version/error logic with temporary fixtures; test the resolver against a real toolchain when available; and test the generated package through `ponyc` with a small real library or runtime boundary.
7. **Record provenance.** Put tool versions, source paths, selected library paths, and regeneration commands in `ResolvedTarget.notes`; these become `bridge.json.platform_notes`.
8. **Document non-goals.** Explicitly list unsupported ABI types, callbacks, ownership cases, platforms, runtime versions, and package-manager behaviors.

## ABI safety rules

- Bind only symbols with a stable C-compatible ABI.
- Reject variadic functions, callbacks, by-value structs, and unsupported pointer targets unless a reviewed shim handles them.
- Never treat a raw pointer as Pony-owned without a documented release function and lifetime rule.
- Bound lengths and translate strings deliberately; do not assume a foreign string is NUL-terminated unless the API guarantees it.
- Treat blocking calls, callback threads, process failures, timeouts, and cancellation as part of the public API design.
- Keep generated output deterministic and auditable. Refusals must be visible rather than silently downgraded.

## Verification contract

A frontend is complete only when:

1. its resolver has unit and failure-path tests;
2. the generated Pony source is checked by `ponyc` on at least one supported target;
3. a real boundary invocation succeeds;
4. the clean-checkout command is documented;
5. unavailable optional toolchains produce a skip or an actionable error, never a false pass.
