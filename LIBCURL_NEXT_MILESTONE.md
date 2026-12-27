# libcurl bridge: next milestone

## Milestone goal

Deliver deterministic libcurl discovery and a reviewed fixed-signature shim foundation without exposing variadic curl APIs or an unsafe request client. The milestone ends when an installed TLS-capable libcurl can be resolved, the shim can be built and parsed, the generated raw package compiles with ponyc, and provenance records the native toolchain.

## Implementation order

1. **Settle the shim contract.** Define fixed-signature operations for easy-handle creation, URL/method configuration, timeout policy, CA verification, bounded body collection, perform, status retrieval, and cleanup. Do not pass arbitrary option IDs or variadic arguments from Pony.
2. **Implement deterministic discovery.** Add `pony_bridge/frontends/curl.py` with explicit-prefix, environment, pkg-config, curl-config, and standard-path resolution. Reject missing `curl/curl.h`, missing shared libcurl, malformed versions, static-only layouts, and builds without required TLS features.
3. **Build the shim as a reviewed native artifact.** Compile the shim with the resolved include/library paths, record compiler and libcurl versions, and make the output location explicit. Do not use a global or stale shim binary.
4. **Generate and validate raw bindings.** Parse only `curl_shim.h`, assert that no variadic APIs enter the generated package, emit deterministic link directives, and preserve shim/library provenance in the manifest.
5. **Add the Pony ownership wrapper.** Create typed request, response, timeout, cancellation, and error types. Keep blocking transfer work in an isolated worker abstraction and enforce a response-size bound.
6. **Add runtime smoke coverage.** Run against a local HTTP server and a local HTTPS server with a test CA. Verify a successful request, invalid-certificate rejection, timeout, response limit, explicit cleanup, and cancellation.
7. **Record platform and licensing decisions.** Document Linux package names, TLS backend assumptions, libcurl feature detection, license notices, and unsupported platforms.

## Acceptance criteria

- `python -m pytest tests/ -q` passes with resolver and shim tests.
- Existing frontend manifests and generated outputs remain compatible.
- A coherent shared libcurl with TLS support is selected deterministically.
- The generated package contains only fixed-signature shim declarations.
- A clean generated package compiles with ponyc on Linux where prerequisites exist.
- HTTP success, HTTPS verification success, invalid certificate failure, timeout, response limit, and cleanup are tested.
- Missing SDKs and unsupported feature sets fail clearly or are recorded as explicit skips.
- No raw variadic setter, callback pointer, file descriptor, credential, or unbounded response buffer crosses the Pony API.
- Benchmark results record libcurl version, TLS backend, host, payload size, and warm/cold state.

## Roadmap decision

libcurl is prioritized over libuv because it offers immediate HTTP/TLS/proxy capability while reusing the OpenSSL discovery and wrapper lessons. libuv should follow only after the project has a clear event-loop ownership design that does not compete with Pony's scheduler. Protocol libraries and graphics targets remain lower priority until a concrete Pony consumer demonstrates demand.
