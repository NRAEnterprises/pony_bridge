# OpenSSL/TLS bridge technical specification

## Decision

The next language-and-ecosystem module should be an OpenSSL/TLS discovery frontend. OpenSSL exposes a mature C ABI and supplies cryptographic primitives, certificate parsing, TLS sessions, and provider-backed algorithms that are useful to Pony applications. The bridge should target supported OpenSSL 3.x installations first and should keep generated raw FFI declarations separate from reviewed Pony safety wrappers.

This module should bind selected OpenSSL APIs rather than emit the entire OpenSSL header graph. A narrow surface is easier to compile across distributions, easier to audit, and less likely to expose incompatible ownership rules.

The staged implementation plan for the first milestone is in [OPENSSL_NEXT_MILESTONE.md](OPENSSL_NEXT_MILESTONE.md).

## Boundary pattern

OpenSSL uses the discovery pattern:

```text
installed headers + shared libraries
        ↓
OpenSSL resolver
        ↓
selected C facade header
        ↓
libclang parser and Pony emitter
        ↓
generated raw FFI package
        ↓
reviewed Pony TLS wrapper
```

The resolver must not build OpenSSL, download packages, select a static archive silently, or infer a safe API from arbitrary headers. It must identify the installed major version and reject unsupported layouts with an actionable error.

## User-facing command

The target CLI shape is:

```sh
pony-bridge add openssl --frontend openssl
```

The optional spec should accept an installation prefix or a specific `pkg-config` package family:

```sh
pony-bridge add openssl --frontend openssl --spec /opt/openssl-3
```

The first implementation may support only the default system installation and an explicit prefix. Package-manager download and source builds are out of scope.

## Supported scope for version 1

The first release should expose a small C facade that includes only APIs needed by the reviewed Pony wrapper. The facade can be generated in a temporary build directory or committed as a hand-written compatibility header if the project chooses a stable public module boundary.

### TLS context and connection lifecycle

Bind the minimum functions needed to create, configure, connect, read, write, and free a TLS connection:

- library initialization compatible with OpenSSL 3.x;
- `SSL_CTX` creation and release;
- client method selection;
- `SSL` creation and release;
- association with a file descriptor or BIO;
- connect and handshake status;
- read and write operations;
- shutdown;
- error-code retrieval.

The Pony wrapper must own the lifecycle. The raw binding must not expose a constructor without a matching release path.

### Certificate and trust configuration

Bind only the configuration calls required for normal client verification:

- default trust-store loading;
- explicit trust-file and trust-directory configuration;
- peer verification mode;
- certificate-chain and peer-certificate inspection;
- certificate and verification-result error reporting.

The wrapper must default to peer verification enabled. An insecure mode must require an explicit constructor or configuration choice and must be documented as unsafe.

### Cryptographic primitives

Defer general EVP coverage until the TLS path compiles and has ownership tests. A later increment may add selected EVP digest, HMAC, and random-byte APIs behind Pony-specific wrappers.

Do not bind low-level legacy algorithms or deprecated OpenSSL 1.1 APIs in the first release. Do not promise a stable API for provider internals.

## Proposed module layout

```text
pony_bridge/frontends/openssl.py       # discovery and target resolution
pony_bridge/openssl_facade.h           # selected C declarations, if committed
pony_bridge/openssl_types.pony         # reviewed opaque types and aliases
pony_bridge/openssl_tls.pony           # actor-safe TLS wrapper
bridges/openssl/                        # generated output in user projects
tests/test_frontend_openssl.py         # resolver and refusal tests
tests/test_openssl_integration.py      # conditional ponyc/runtime smoke tests
OPENSSL_BRIDGE_SPEC.md                 # this design record
```

The generated bridge should remain in `bridges/openssl`. Hand-written safety wrappers should not be overwritten by regeneration. If the repository later adds a package template mechanism, the generated package and wrapper package should be separate modules.

## Resolver contract

Implement:

```python
def resolve(spec: str = "", **opts) -> ResolvedTarget
```

The resolver should:

1. choose an installation prefix from an explicit `spec`, `OPENSSL_HOME`, `OPENSSL_ROOT_DIR`, `pkg-config`, and standard paths in that order;
2. locate `openssl/ssl.h` and `openssl/crypto.h`;
3. locate `libssl.so` and `libcrypto.so` or platform equivalents;
4. verify that headers and libraries belong to the same installation and major version where possible;
5. reject static-only installations for the default shared-linking path;
6. add include directories and host compiler system include directories to `clang_args`;
7. return both required link names or extend the target contract to support multiple libraries;
8. record OpenSSL version, prefix, header paths, library paths, discovery method, and verification commands in `notes`.

The current `ResolvedTarget` has one `link_name`. OpenSSL requires at least `ssl` and `crypto`, so the implementation must choose one of these designs before coding:

- extend `ResolvedTarget` and the manifest schema with `link_names: list[str]`; or
- create a single facade/shim library with a stable link name that links against both OpenSSL libraries.

The preferred design is a backward-compatible `link_names` field. The emitter can continue to emit one `use "lib:..."` line for existing frontends and emit one line per library for multi-library targets.

## ABI and ownership requirements

The wrapper must define these rules before exposing a public API:

- `SSL_CTX` is owned by one TLS client object and is released exactly once;
- `SSL` is owned by one connection object and is released before its context;
- file descriptors remain owned by Pony unless the wrapper explicitly transfers ownership;
- OpenSSL error queues are thread-local and must be read immediately after a failed operation;
- blocking socket operations must not run on an actor path that can stall unrelated work;
- nonblocking handshakes must map `SSL_ERROR_WANT_READ` and `SSL_ERROR_WANT_WRITE` to explicit actor states;
- peer certificate verification must be enabled by default;
- certificate and key material must not be copied into unbounded Pony strings;
- all native pointers become invalid after their corresponding release operation;
- callbacks and custom BIOs are deferred until a thread and lifetime design is reviewed.

The first safe wrapper should prefer a blocking helper over a callback-heavy API only for a clearly isolated worker actor. A production asynchronous wrapper should use nonblocking sockets and actor messages for readiness and cancellation.

## Version policy

Version 1 targets OpenSSL 3.x. The resolver should report the detected version and reject OpenSSL 1.0 and 1.1 unless a separate compatibility facade is implemented.

Use feature checks rather than version-string assumptions when a declaration differs across minor releases. Avoid deprecated symbols that compile only when compatibility macros are enabled.

The CI matrix should include at least one OpenSSL 3.x Linux environment. macOS and Windows support should be added only after the linker names, header layout, and `ponyc` integration are verified on those platforms.

## Test plan

### Resolver unit tests

Use temporary directory fixtures to cover:

- a valid prefix containing headers and shared-library symlinks;
- missing `ssl.h`;
- missing `crypto.h`;
- missing `libssl`;
- missing `libcrypto`;
- static-only libraries;
- conflicting header and library prefixes;
- explicit-prefix precedence;
- `pkg-config` discovery and refusal output;
- OpenSSL 1.x rejection;
- malformed or unavailable version probes.

### Generated-source tests

Parse the facade and assert that:

- only selected declarations are emitted;
- opaque types use valid Pony names;
- both libraries appear in generated link directives;
- unsupported callbacks and variadic functions are recorded;
- the manifest contains version and path provenance.

### Pony compiler test

Build a clean temporary project with `ponyc`. The project must import the generated bridge and the reviewed wrapper. It must link against both OpenSSL libraries.

The test must compile with warnings treated as review failures where the platform supports that policy. It must not rely on a developer’s global project files.

### Runtime smoke test

Run a local TLS client against a deterministic test server. The smoke test should:

1. create a context;
2. load the default trust store or a test CA;
3. connect to a local server;
4. complete a verified handshake;
5. exchange a bounded request and response;
6. close the connection and context;
7. report the peer verification result.

A second test must verify that an invalid certificate fails. A third test must cancel or time out a nonblocking handshake if the asynchronous wrapper is included in the same release.

## Performance measurements

Measure the following independently:

- resolver wall-clock time;
- facade parse and generation time;
- Pony compilation time;
- TLS context construction time;
- handshake latency against a local server;
- steady-state read and write throughput;
- allocation count if a suitable profiler is available.

Record tool versions, CPU architecture, OpenSSL version, payload size, iteration count, and whether the run uses a debug or release build. Do not compare raw numbers across machines without recording those variables.

The first release should set regression thresholds relative to a checked-in baseline rather than promising absolute latency. A resolver regression above 2x baseline or a handshake regression above 20% on the same host should fail review and trigger investigation.

## Security review checklist

Before release, review:

- certificate verification defaults;
- hostname verification;
- minimum protocol and cipher policy;
- private-key ownership and zeroization expectations;
- error-message handling that may expose secrets;
- cancellation during handshake and shutdown;
- file-descriptor ownership;
- native pointer invalidation;
- OpenSSL provider and configuration loading;
- FIPS or system-policy interactions;
- license and redistribution obligations.

The bridge must not claim that raw generated bindings provide a secure TLS client. Security properties belong to the reviewed wrapper and its tests.

## Build order

1. Extend the target and manifest model for multiple libraries.
2. Add the resolver and version/path refusal tests.
3. Add the minimal facade and generated-source tests.
4. Implement the raw generated bridge.
5. Implement context and connection ownership wrappers.
6. Add verified local TLS runtime smoke tests.
7. Add nonblocking handshake and cancellation support.
8. Add selected EVP primitives only after the TLS surface is stable.
9. Add Linux CI, then evaluate macOS and Windows support.

## Acceptance criteria

The OpenSSL module is ready for release when:

- the resolver discovers a supported OpenSSL 3.x installation deterministically;
- the manifest records all required libraries and tool versions;
- the generated Pony package compiles on a clean Linux checkout;
- a verified local TLS handshake and bounded data exchange succeed;
- invalid certificate verification fails;
- resource release is exercised in tests;
- missing SDKs and unsupported versions produce actionable errors;
- the security checklist and platform/license note are committed;
- benchmark results are recorded against the same-host baseline.
