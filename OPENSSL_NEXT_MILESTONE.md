# OpenSSL/TLS bridge: next milestone

## Milestone goal

Deliver the OpenSSL discovery and raw-binding foundation without exposing an unsafe TLS client API. The milestone ends when a supported OpenSSL 3.x installation can be resolved deterministically, a selected facade can be generated and compiled by Pony, and the manifest records both required libraries.

The verified TLS wrapper and runtime handshake belong to the following milestone. Keeping this boundary narrow prevents library discovery, ABI modeling, ownership design, and security policy from being merged as one unreviewable change.

## Foundation status

The discovery and raw-binding foundation is implemented. `ResolvedTarget` and
the manifest now retain the original `link_name` while optionally recording
deterministic `link_names`; the emitter produces one Pony link directive per
library; and `pony-bridge add openssl --frontend openssl` resolves OpenSSL 3.x
through an explicit prefix, supported environment variables, `pkg-config`, or
standard system paths. The resolver parses the committed
`pony_bridge/openssl_facade.h`, not the full installed OpenSSL header graph.

The implementation has resolver refusal tests, facade parsing tests, manifest
round-trip tests, and CLI generation coverage. The reviewed ownership and
verification wrapper is implemented on the review branch. A clean ponyc
compile remains a CI acceptance gate when the Pony compiler is available.

## Reviewed wrapper status

The reviewed wrapper is now implemented as `openssl_types.pony` and
`openssl_tls.pony`, copied into the generated OpenSSL package beside
`openssl.pony`. It provides:

- deferred context release while live connections retain the context;
- explicit, idempotent connection and context close operations;
- no file-descriptor ownership transfer;
- peer verification enabled by default and hostname configuration before
  handshake;
- typed `TlsReady`, `TlsWantRead`, `TlsWantWrite`, and error outcomes;
- immediate OpenSSL error-queue conversion after failed operations;
- bounded read/write sizes and certificate-result inspection.

The runtime smoke test completed a local CA-signed `localhost` handshake with
OpenSSL 3.0.13, loaded the test CA, passed hostname and peer verification, and
closed the connection and context. The facade uses OpenSSL 3.x's owned
`SSL_get1_peer_certificate` API rather than the unavailable legacy symbol.

The review follow-up adds separate SNI configuration through `SSL_ctrl`, a
private-only trust-store mode, pre-handshake verification-state gating, strict
zero-byte write handling, and context release from the connection finalizer.
The next OpenSSL target is a generated-package ponyc gate plus native tests for
SNI selection and private trust stores.

Callbacks, custom BIOs, asynchronous actor scheduling, certificate-chain
object graphs, and private-key APIs remain outside this milestone. Blocking
operations must run in an isolated worker rather than on an actor path that
could stall unrelated work. The wrapper has static invariant tests, compiles
with the generated OpenSSL 3.0.13 bridge under ponyc 0.78.2, and passes a
runtime verified-handshake and close smoke test.

## Step 1: settle the multi-library target contract

OpenSSL requires both `libssl` and `libcrypto`, while the current `ResolvedTarget` carries one `link_name`. Extend the target and manifest models in a backward-compatible way.

Proposed model:

```python
@dataclass
class ResolvedTarget:
    header_path: Path
    link_name: str                 # retained for existing frontends
    link_names: list[str] = field(default_factory=list)
    search_paths: list[Path] = field(default_factory=list)
    clang_args: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
```

Use `link_names` when present and retain `link_name` as the first library for compatibility. Update the manifest schema so existing manifests remain readable. The emitter should emit one `use "lib:..."` directive for each distinct link name.

Acceptance checks:

- existing C, Go, Rust, SQL, JavaScript, and TypeScript fixtures produce byte-for-byte equivalent link directives;
- a synthetic multi-library target emits both libraries in deterministic order;
- old manifests load without migration;
- new manifests preserve all library names and search paths.

## Step 2: implement deterministic OpenSSL discovery

Create `pony_bridge/frontends/openssl.py` with:

```python
def resolve(spec: str = "", **opts) -> ResolvedTarget
```

Discovery order:

1. explicit prefix from `spec`;
2. `OPENSSL_HOME`;
3. `OPENSSL_ROOT_DIR`;
4. `pkg-config` packages `openssl`, `libssl`, or `libcrypto`;
5. standard system include and library directories.

The resolver must locate both `openssl/ssl.h` and `openssl/crypto.h`, then locate shared `libssl` and `libcrypto` files. It must reject a mixed header/library installation when version evidence conflicts.

Record these notes:

- OpenSSL version from `openssl version` or a compile-time probe;
- selected prefix;
- both header paths;
- both library paths;
- discovery method;
- relevant `pkg-config` output or probe command.

Failure paths must identify the missing artifact and the platform package category needed to install it.

## Step 3: define a minimal facade

Do not parse the full OpenSSL header graph. Add a small facade containing only declarations needed for context and connection construction in the next wrapper milestone.

The initial facade should cover:

- `SSL_CTX` and `SSL` opaque types;
- client context construction and release;
- connection construction and release;
- file-descriptor or BIO association;
- handshake initiation;
- read, write, shutdown, and error retrieval;
- trust-store loading and peer verification configuration.

Avoid callbacks, variadic functions, provider internals, deprecated OpenSSL 1.1 APIs, and low-level cipher functions. Keep the facade C-compatible and include version feature checks where OpenSSL minor releases differ.

Decide whether the facade is a committed header or a generated temporary header. Prefer a committed, reviewed facade if it becomes part of the stable wrapper contract. The resolver must still record the installed OpenSSL artifacts separately.

## Step 4: add resolver and source-generation tests

Add `tests/test_frontend_openssl.py` with temporary fixtures for:

- valid headers and shared-library symlinks;
- missing `ssl.h`;
- missing `crypto.h`;
- missing `libssl`;
- missing `libcrypto`;
- static-only libraries;
- explicit prefix precedence;
- `pkg-config` discovery;
- conflicting header and library roots;
- OpenSSL 1.x rejection;
- malformed version output.

Add tests that parse the facade and verify:

- opaque names are valid Pony identifiers;
- selected functions are present;
- unsupported declarations are recorded;
- both link names are preserved in the target and manifest;
- output is deterministic across repeated generation.

## Step 5: register the CLI frontend

Register `openssl` in `_KNOWN_FRONTENDS` and the CLI frontend choices. Support:

```sh
pony-bridge add openssl --frontend openssl
pony-bridge add openssl --frontend openssl --spec /opt/openssl-3
```

Keep imports lazy. A machine without OpenSSL development headers must still be able to run unrelated frontends.

## Step 6: compile a clean generated package

Add a temporary integration project that imports the generated OpenSSL package and compiles with `ponyc`. The project must use the selected include and library paths from the resolver. It must link both `ssl` and `crypto`.

The integration should be conditional on the SDK being installed. An absent SDK is a recorded skip with the resolver’s actionable message. It is not a passing compile result.

The test must use a clean output directory and must not depend on an unrelated global OpenSSL installation after resolution.

## Step 7: prepare the reviewed wrapper boundary

Create the wrapper skeleton without enabling network I/O yet:

```text
pony_bridge/openssl_types.pony
pony_bridge/openssl_tls.pony
```

Define ownership and error types before adding operations:

- context owner;
- connection owner;
- handshake result;
- OpenSSL error queue conversion;
- explicit close operation;
- invalid-state behavior after close.

Keep raw generated declarations private to the wrapper package. Application actors should receive a typed result rather than a raw pointer or integer status.

## Step 8: security and platform review

Before the wrapper milestone begins, record decisions for:

- peer verification default;
- hostname verification;
- minimum protocol version;
- trust-store source;
- file-descriptor ownership;
- blocking versus nonblocking calls;
- cancellation and timeout behavior;
- private-key material handling;
- OpenSSL provider and system policy behavior;
- Linux packaging and license obligations.

The milestone cannot be marked complete if these decisions are left implicit.

## Implementation order

1. Multi-library target and manifest compatibility.
2. OpenSSL resolver and failure-path tests.
3. Reviewed facade header.
4. Facade parsing and generated-output tests.
5. CLI registration and provenance checks.
6. Conditional `ponyc` compile test.
7. Wrapper type and ownership skeleton.
8. Security/platform decision record.

## Milestone exit criteria

The milestone is complete when:

- `python -m pytest tests/ -q` passes with the new resolver tests;
- existing frontend manifests and outputs remain compatible;
- the OpenSSL resolver selects a single coherent OpenSSL 3.x installation;
- both required libraries appear in the manifest and generated Pony package;
- a clean generated package compiles with `ponyc` where OpenSSL development files exist;
- absent, static-only, mixed-version, and unsupported installations fail clearly;
- the wrapper skeleton documents ownership but does not claim a verified TLS client;
- the implementation notes include the exact OpenSSL version and platform tested.

## Deferred work

Do not add general EVP bindings, callback-based BIOs, asynchronous handshake state machines, certificate-chain object graphs, or cross-platform packaging in this milestone. Those features require separate ownership and security tests after the multi-library contract is stable.
