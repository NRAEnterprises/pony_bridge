# Next pony_bridge build targets

## Current decision

Finish the reviewed OpenSSL and libcurl foundations before adding another language frontend. The repository already has discovery or production frontends for the initial language set. The highest remaining risk is native lifetime, generated-package compilation, and runtime integration.

## Target 0: close PR #1 cleanly

The feature branch now addresses the actionable review findings.

- OpenSSL sends SNI separately from hostname verification.
- `SSL_write` treats zero and negative results as OpenSSL I/O outcomes.
- Connection finalization releases its context reference exactly once.
- `OpenSSLContext(false)` provides a private-only trust-store mode.
- `verify_result()` reports `-1` before a completed handshake.
- libcurl global initialization is serialized and idempotent.
- libcurl disables signals, restricts protocols to HTTP and HTTPS, validates method tokens, and supports an owned request body capped at 1 MiB.
- The local TLS test fixture requires TLS 1.2 or newer.

Acceptance gate: review the pushed branch on PR #1, run the CI matrix with `ponyc`, and merge only after the review is resolved. This task does not merge the pull request.

## Target 1: add a real ponyc integration gate

`tests/test_ponyc_integration.py` now generates clean OpenSSL and libcurl packages in temporary directories, builds the curl shim, and compiles small Pony programs when `ponyc` is available. Provision a pinned Pony compiler in CI to make this conditional gate required rather than skipped.

The gate should record explicit skips when an SDK is absent. A successful Python or C test run must not substitute for a missing Pony compile.

Acceptance checks:

- OpenSSL generated bindings compile and link against `libssl` and `libcrypto`.
- libcurl generated bindings compile and link against the resolved shared libcurl.
- The Pony wrappers compile without scheduler or capability errors.
- A local HTTP request and a local CA-signed HTTPS request complete through the generated packages.

## Target 2: finish the libcurl v1 contract

Add runtime tests for the new request-body setter, invalid method rejection, HTTP(S)-only URL rejection, repeated global initialization, and cleanup after failed configuration. Add resolver and provenance support if the curl frontend is not yet present in the branch.

Keep the v1 boundary synchronous and bounded. Defer redirects, proxies, uploads, cookies, authentication, and the multi interface until worker cancellation and handle ownership have dedicated tests.

## Target 3: harden the OpenSSL wrapper boundary

Add a native SNI test that observes the ClientHello server name. Add private-trust tests that prove a custom CA is accepted without loading the platform roots. Add handshake-state tests for pre-verification results and retry outcomes.

Do not add callbacks, custom BIOs, cipher-policy controls, or actor scheduler integration in this target. Those changes would expand the security review surface.

## Target 4: build the next native library bridge

Prioritize libuv after the HTTP and TLS foundations are stable. libuv provides evented I/O, but its loop ownership must remain separate from Pony's scheduler. Start with a reviewed fixed-signature shim for loop creation, handles, timers, and close callbacks. Do not expose arbitrary callbacks or raw event-loop pointers to Pony.

The alternative is MessagePack or Protocol Buffers C runtime support if a concrete Pony consumer needs serialization first. Select one protocol library rather than implementing both in parallel.

## Target 5: add the reusable managed-runtime worker

Build the process-bridge substrate before adding more npm, Python, JVM, or .NET package coverage. It should define framed messages, schema and version negotiation, bounded payloads, request IDs, timeouts, cancellation, health checks, crash restart, and a Pony actor API.

After that substrate exists, add workers for high-value packages such as NumPy or pandas and npm libraries. Do not embed a managed runtime directly into the C-ABI generator.

## Later compiled-language candidates

Consider Zig first among additional compiled-language frontends because its exported C ABI can fit the existing production pattern. Evaluate Swift and Kotlin/Native only with platform-specific build evidence. Defer D, Fortran, and Ada until a concrete library demand justifies their toolchain and ABI work.

Keep C++, JVM languages, .NET, Ruby, PHP, R, and MATLAB on the protocol-worker or explicitly deferred paths described in `LANGUAGE_ROADMAP.md`.

## Required artifact sequence for every target

1. Design note naming the capability and boundary pattern.
2. Resolver or worker implementation with explicit prerequisites.
3. Unit tests for discovery and refusal cases.
4. Clean-checkout example.
5. Pony compile test.
6. Native runtime smoke test.
7. Platform, licensing, and provenance notes.
8. Decision record for the next target.
