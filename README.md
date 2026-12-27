# pony-bridge

Generate Pony FFI bindings for libraries that expose a C ABI.

`pony-bridge` parses a C header, emits a `.pony` package with the FFI declarations, and records a `bridge.json` manifest so the binding can be regenerated and audited. It follows Pony's philosophy at the boundary: bindings are generated for symbols that meet the bar; anything out of scope is refused with a specific reason rather than silently downgraded to an unsafe call.

## Install

### Desktop (Linux / macOS)

Prerequisites:

- Python 3.10 or newer
- `pip` (or `pipx` for isolated installs)

Install for development:

```sh
git clone https://github.com/<you>/pony-bridge.git
cd pony-bridge
pip install -e .
```

Or from PyPI (once published):

```sh
pip install pony-bridge
# or
pipx install pony-bridge
```

Verify:

```sh
pony-bridge --version
```

`libclang` is installed automatically as a Python dependency. It bundles its own shared library, so no system `libclang.so` is required.

### Termux (optional)

`pony-bridge` is a Python tool and behaves identically on Termux. Install Python and pip first:

```sh
pkg install python
pip install -e .
```

## Usage

### Add a bridge

```sh
pony-bridge add z --header /usr/include/zlib.h
```

This generates `bridges/z/z.pony` and `bridges/z/bridge.json` in the current project.

For the supported OpenSSL 3.x foundation, resolve the installed development
headers and shared libraries with the reviewed narrow facade:

```sh
pony-bridge add openssl --frontend openssl
pony-bridge add openssl --frontend openssl --spec /opt/openssl-3
```

The generated manifest records both `libssl` and `libcrypto`. The resolver does
not download or build OpenSSL, and it rejects unsupported versions, missing
headers, mixed installations, and static-only libraries. The TLS safety wrapper
and runtime handshake are documented in
[OPENSSL_TLS_USAGE.md](OPENSSL_TLS_USAGE.md). Copy the reviewed
`openssl_types.pony` and `openssl_tls.pony` support files beside the generated
`openssl.pony` before compiling the consuming Pony package.

The wrapper enables peer and hostname verification by default, tracks
`SSL_CTX`/`SSL` ownership, and exposes typed handshake retry states. It does not
create sockets or own file descriptors; blocking operations must run in an
isolated worker.

Options:

```sh
pony-bridge add <lib> --header <path> [options]

  --header <path>        C header to parse (required)
  --lib-path <dir>       directory containing the library (adds use "path:...")
  --primitive <name>     override the generated primitive name (default: Lib<Name>)
  --project-root <dir>   project directory (default: cwd)
  --clang-arg <arg>      extra clang argument, repeatable (e.g. -I/usr/include)
  --force                overwrite an existing bridge
```

`<lib>` is the link name **without** the `lib` prefix. For `libz.so`, use `z`.

### List bridges

```sh
pony-bridge list
```

### Remove a bridge

```sh
pony-bridge remove z
```

Prompts for confirmation unless `--force` is given.

### Use the generated bindings

In the consuming project's Pony code:

```pony
use "../bridges/z"

actor Main
  new create(env: Env) =>
    env.out.print(String.copy_cstring(LibZ.zlibVersion()))
```

The generated package exposes one `primitive` (named `Lib<Cap>` by default, e.g. `LibZ`) with a public method for every bound function and constant. The raw `use @func[...]` declarations live at package scope and are used by the primitive's methods.

## What is bound (v1)

- Functions with scalar or pointer arguments and scalar or pointer return types
- Opaque pointer types (declared as `struct Foo`)
- `#define` integer constants and single-literal string constants
- Enum definitions (values become constants on the primitive)

## What is refused

The parser and emitter refuse these and record each refusal with a specific reason in the generated `.pony` file's trailing comment block. Nothing is silently downgraded.

- Variadic functions
- By-value struct passing or return
- Function pointers and callbacks
- Function-like macros and expression macros
- C++ mangled symbols
- Non-external linkage (static / internal)
- Types out of the LP64 mapping (`long double`, etc.)

Platform assumption: LP64 integer widths (Linux, macOS). On Windows (LLP64), `long` is 32-bit; bindings generated against a Windows library may need manual adjustment.

## How it fits into Pony

Pony's compiler does not resolve package or native dependencies. Corral resolves `.pony` packages; `ponyc` compiles a directory and honors `use "path:..."` and `use "lib:..."` at link time.

`pony-bridge` sits **before** the compiler:

1. Parses the header (via `libclang`)
2. Emits a `.pony` package into `bridges/<name>/`
3. Writes `bridge.json` describing what was bound and where it came from

The consuming project then references the generated package with `use "../bridges/<name>"`. `corral fetch` sees the bridge as a local dependency once it is listed in `corral.json`, and `ponyc` links against the native library through the emitted `use "lib:..."` directive.

The bridge does not need to modify `ponyc` or Corral. It runs before the compiler and produces Pony source the compiler already knows how to consume.

## Ecosystem scope

`pony-bridge` is a C-ABI binding generator. That covers:

- **C** — direct
- **C++** — via an `extern "C"` shim authored by the library (Pony does not link C++ symbols directly)
- **Rust** — via `crate-type = ["cdylib"]` or `["staticlib"]` and `cbindgen`-generated headers
- **Zig, Go (cgo export), Fortran, Ada** — via their C-ABI export surfaces

It does not cover interpreted runtimes. Python, Ruby, Node, JVM, .NET are not linkable in the way Pony links a C ABI target. Bridging those would require either embedding their C API (a different product) or runtime subprocess IPC (a different architecture).

## Design

The generated bindings wrap the raw FFI declarations in a namespace primitive. Consumers call `LibZ.zlibVersion()`, not `@zlibVersion()`, because Pony's `use @` declarations are package-scoped and are not part of a package's public interface.

Every generated `.pony` file is deterministic: same header, same library name, same output. The trailing comment block lists every symbol the parser or emitter refused, so a reviewer can audit what was not bound.

`bridge.json` records a `schema` field so future versions of `pony-bridge` can refuse manifests they do not understand. Unknown top-level keys in existing manifests are preserved on round-trip.

## Platform notes

`pony-bridge` itself is plain Python — it runs anywhere Python 3.10+ runs. The *library being bound* is what carries platform assumptions. The generated bindings assume LP64 (`long` = 64-bit) and C ABI calling conventions on the target platform.

Bindings are safe to generate on one platform and compile on another, but the linker must be able to find the library on the target platform at `ponyc` time. `--lib-path` records a search path in the generated `use "path:..."`; whether the library exists there is checked by the linker.

## Limitations and non-goals

- Bindings are not memory-safe wrappers. Every `use @` call crosses Pony's reference-capability boundary; the consumer owns lifetime, threading, and error handling.
- The bridge does not provision libraries. It assumes the native library is built and available at the path given (or on the linker search path). Provisioning is a separate concern and a later layer.
- No central registry. `pony-bridge add` operates on headers and libraries the caller supplies. A registry over `bridge.json` manifests would be a later layer on the same schema.
- No binding for symbols the parser cannot verify. Refusal is deliberate and logged.

## Development

```sh
git clone https://github.com/<you>/pony-bridge.git
cd pony-bridge
pip install -e .
python -m pytest tests/
```

## License

MIT
