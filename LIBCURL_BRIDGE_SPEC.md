# libcurl bridge technical specification

## Decision

The next native target after the OpenSSL wrapper is libcurl. libcurl adds HTTP(S), proxy, upload, redirect, timeout, authentication, and protocol support that would otherwise require every Pony application to design its own native networking boundary. It is a high-value Phase 1 target in `LANGUAGE_ROADMAP.md`.

libcurl must not be treated as a simple full-header binding. Its central configuration API, `curl_easy_setopt`, is variadic, and several inspection APIs are also variadic. The bridge therefore uses the shim/protocol pattern: a small reviewed fixed-signature C shim over selected libcurl operations, followed by generated raw bindings and a Pony ownership wrapper.

## Boundary

```text
installed libcurl headers + shared library
        ↓
libcurl resolver
        ↓
reviewed fixed-signature curl shim header/source
        ↓
libclang parser + Pony emitter
        ↓
raw shim bindings
        ↓
actor-safe Pony request wrapper
```

The resolver may locate an installed libcurl but must not download, build, or silently select a static archive. The shim must be compiled with the discovered include and library paths and must record libcurl version and feature information in provenance.

## Version 1 scope

The first release should support a bounded synchronous request worker with:

- URL and HTTP method selection (HTTP and HTTPS only in v1);
- bounded request and response bodies, with an owned request-body setter capped at 1 MiB;
- connect, total, and low-speed timeouts;
- CA verification enabled by default;
- explicit opt-in insecure TLS mode that is visibly named and documented;
- HTTP status and libcurl result reporting;
- deterministic cleanup of the easy handle and response buffer.

Redirects, proxy configuration, uploads, cookies, authentication, and the multi interface should follow only after ownership and cancellation tests exist. The first wrapper must not expose `curl_easy_setopt` or any raw variadic API to Pony.

## Proposed files

```text
pony_bridge/frontends/curl.py       # discovery and shim build resolution
pony_bridge/curl_shim.h             # fixed-signature declarations
pony_bridge/curl_shim.c             # reviewed shim implementation
pony_bridge/curl_types.pony         # typed result and error types
pony_bridge/curl_http.pony          # worker-oriented request wrapper
bridges/curl/                       # generated raw output in user projects
tests/test_frontend_curl.py         # resolver and refusal tests
tests/test_curl_integration.py      # conditional compile/runtime smoke tests
LIBCURL_BRIDGE_SPEC.md              # this design record
LIBCURL_NEXT_MILESTONE.md           # staged implementation plan
```

## Safety and ownership rules

- Each request owns exactly one easy handle and releases it exactly once.
- The response buffer has a configured maximum; exceeding it aborts the transfer.
- The wrapper owns response bytes after the worker copies them into a bounded Pony value.
- File descriptors and callbacks are not exposed in version 1.
- TLS peer and host verification are enabled by default.
- The shim sets `CURLOPT_NOSIGNAL` and performs no signal-based timeout handling;
  this is required for threaded Pony workers.
- Insecure TLS requires a distinct constructor or explicit policy object.
- Blocking `curl_easy_perform` must not run on an unrelated actor's scheduler path.
- Cancellation is a worker operation with a bounded join/cleanup policy; it must not leave a native handle reachable after the Pony request completes.
- Error messages must not include authorization headers, cookies, or request bodies.

## Resolver contract

`resolve(spec: str = "", **opts) -> ResolvedTarget` should search an explicit prefix, environment variables, `pkg-config`, `curl-config`, and standard system paths in that order. It must locate `curl/curl.h`, a shared `libcurl`, and a compiler capable of building the shim. The resolver should record:

- libcurl version;
- feature and protocol flags when available;
- header and library paths;
- discovery method and exact probe commands;
- shim compiler and linker command;
- whether TLS support is present.

A libcurl build without TLS support should fail the HTTPS-capable frontend unless an explicitly HTTP-only mode is selected. Static-only installations should be rejected by the default shared-linking path.

## Test plan

Unit tests should cover valid prefixes, missing headers, missing shared libraries, static-only layouts, pkg-config/curl-config precedence, unsupported or malformed version probes, and a no-TLS feature refusal.

Shim tests should verify that no variadic declaration is parsed into the generated Pony package, fixed-signature setters are deterministic, response limits are enforced, and TLS verification defaults cannot be disabled accidentally.

Integration tests should compile a clean generated package with ponyc, run a local deterministic HTTP server, verify a bounded response, verify an HTTPS request against a test CA, reject an invalid certificate, and exercise timeout and cancellation cleanup. Runtime tests must be skipped with an actionable reason when libcurl development files or ponyc are unavailable.

## Deferred work

Do not expose the curl multi interface, custom callbacks, streaming bodies, arbitrary `CURLOPT_*` passthrough, cookie jars, credential stores, or protocol-specific extension APIs in the first milestone. Each requires separate lifetime, cancellation, and secret-handling review.
