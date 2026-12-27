# OpenSSL 3.x TLS wrapper for Pony

`pony-bridge` can generate a narrow OpenSSL 3.x FFI facade and pair it with a reviewed Pony ownership wrapper. The facade keeps the native API surface small; `openssl_tls.pony` adds context and connection lifetime tracking, hostname verification, typed handshake states, bounded I/O checks, and explicit cleanup.

## Prerequisites

The target machine needs:

- OpenSSL 3.x development headers, including `openssl/ssl.h` and `openssl/err.h`;
- shared `libssl` and `libcrypto` libraries discoverable by the compiler/linker;
- `ponyc` 0.78.2 or a compatible Pony compiler;
- a caller-owned, already-connected TCP file descriptor.

The wrapper does not create sockets and does not take ownership of the file descriptor. Its blocking operations must run in an isolated worker rather than directly on an actor scheduler path.

## Generate the raw bridge

From a Pony project, resolve the installed OpenSSL development prefix and generate the reviewed facade:

```sh
pony-bridge add openssl --frontend openssl
# Or select an explicit installation prefix:
pony-bridge add openssl --frontend openssl --spec /opt/openssl-3
```

The command writes a generated `bridges/openssl/openssl.pony` and manifest. Copy the wrapper support files into that same generated package directory:

```sh
cp pony_bridge/openssl_types.pony bridges/openssl/
cp pony_bridge/openssl_tls.pony bridges/openssl/
```

The generated package links `libssl` and `libcrypto`; the runtime loader must also be able to find those shared libraries.

## Basic client flow

The Pony constructor declared as `new create` is invoked as `OpenSSLContext()` and `OpenSSLConnection(...)`. The following example assumes `fd` is an already-connected socket for `example.com:443`:

```pony
use "../bridges/openssl"

actor Main
  new create(env: Env) =>
    // The TCP socket is created and connected by the application or worker.
    // This example intentionally omits platform-specific socket setup.
    let fd: I32 = obtain_connected_socket()

    try
      let context = OpenSSLContext()

      // Optional: add a CA file or directory to the platform trust configuration.
      match context.load_verify_locations("./ca-bundle.pem", None)
      | None => None
      | let problem: TlsError =>
          env.err.print("CA setup failed: " + problem.message)
          context.close()
          return
      end

      let connection = OpenSSLConnection(context, fd, "example.com")?
      context.close() // Defers native SSL_CTX release while connection is active.

      match connection.connect()
      | TlsReady =>
          if connection.certificate_verified() then
            env.out.print("TLS handshake and certificate verification succeeded")
            // A production client should use a worker loop for read/write.
            let written = connection.write("GET / HTTP/1.1\r\nHost: example.com\r\n\r\n")
            match written
            | let count: USize => env.out.print("wrote " + count.string() + " bytes")
            | TlsWantRead => env.out.print("write needs read readiness")
            | TlsWantWrite => env.out.print("write needs write readiness")
            | let problem: TlsIoError => env.err.print(problem.message)
            end
          else
            env.err.print("peer certificate did not verify")
          end
      | TlsWantRead => env.out.print("wait for socket read readiness, then retry connect")
      | TlsWantWrite => env.out.print("wait for socket write readiness, then retry connect")
      | let problem: TlsError => env.err.print(problem.message)
      end

      connection.shutdown()
      connection.close()
    else
      env.err.print("could not create the TLS connection")
    end

  fun obtain_connected_socket(): I32 =>
    // Replace with the application's socket/worker implementation.
    -1
```

`TlsWantRead` and `TlsWantWrite` are normal nonblocking-style retry results from the OpenSSL state machine. The current wrapper does not provide an actor scheduler integration, socket readiness watcher, callback, or BIO implementation; the application worker must supply that policy.

For a default-trust connection, omit `load_verify_locations` and let `OpenSSLContext()` load the platform trust paths. Custom locations supplied to `load_verify_locations` supplement those defaults. For a private-only trust store, construct `OpenSSLContext(false)` and then load the required file or directory before creating a connection; this mode does not load platform default roots. `SSL_VERIFY_PEER` is enabled by the wrapper, `OpenSSLConnection` configures both hostname verification with `SSL_set1_host` and SNI for the ClientHello, and `certificate_verified()` requires a completed handshake, a peer certificate, and an OpenSSL verification result of `X509_V_OK`. `verify_result()` returns `-1` until the handshake has completed.

## Ownership and cleanup

`OpenSSLContext` owns its `SSL_CTX` through an internal reference-counted state. Calling `close()` marks the context closed immediately but defers the native `SSL_CTX_free` until all connections release their references. Each `OpenSSLConnection` owns one `SSL*` and releases it exactly once. Calling `close()` repeatedly is safe.

The wrapper does not own or close the caller's file descriptor. The caller must close that descriptor after the TLS connection has been shut down and released. Error messages contain the operation and OpenSSL error text, not request bodies or credentials.

## Current scope

This is an OpenSSL 3.x ownership and certificate-verification foundation, not a complete asynchronous HTTP client. It intentionally excludes custom callbacks, BIOs, protocol tuning, socket creation, cancellation policy, and actor scheduling. Blocking `connect`, `read`, `write`, and `shutdown` calls must be isolated from the actor scheduler. The libcurl fixed-signature shim is being developed separately for bounded HTTP(S) requests.
