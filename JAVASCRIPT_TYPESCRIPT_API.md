# JavaScript and TypeScript bridge API reference

## Scope and boundary

The JavaScript frontend binds the Node-API C surface. It does not turn arbitrary JavaScript source or npm package exports into Pony functions. The TypeScript frontend first compiles a TypeScript project with `tsc`, then resolves the same Node-API C boundary.

The generated package follows the repository’s normal pipeline:

1. resolve headers, libraries, and toolchain artifacts;
2. parse the selected C header with libclang;
3. emit Pony FFI declarations and a public primitive;
4. write a `bridge.json` provenance manifest;
5. compile and link through `ponyc`.

The Node-API boundary is useful for native Node addons and host/runtime integration. Ordinary JavaScript or TypeScript application logic needs a future process or protocol bridge.

Runnable Pony consumer examples are in [JAVASCRIPT_TYPESCRIPT_CLIENT_EXAMPLES.md](JAVASCRIPT_TYPESCRIPT_CLIENT_EXAMPLES.md).

## Frontend registry

Both frontends are registered under these names:

| Frontend | Pattern | Input | Boundary | Output |
|---|---|---|---|---|
| `javascript` | Discovery | Node executable name or path | `node_api.h` plus linkable `libnode` | `ResolvedTarget` for Node-API |
| `typescript` | Production plus discovery | Project directory containing `tsconfig.json` | `tsc` output plus Node-API | `ResolvedTarget` for Node-API |

The registry loads frontend modules lazily. Missing Node tooling does not prevent importing the base `pony_bridge` package.

## CLI usage

### JavaScript

```sh
pony-bridge add node --frontend javascript
```

Use a specific Node executable when several installations exist:

```sh
pony-bridge add node --frontend javascript --spec /opt/node/bin/node
```

The positional form is equivalent:

```sh
pony-bridge add node --frontend javascript /opt/node/bin/node
```

`node` is the default executable spec. The frontend accepts an executable name resolved through `PATH` or an executable file path.

### TypeScript

A project must contain a `tsconfig.json` file. Generate a bridge with:

```sh
pony-bridge add node_ts --frontend typescript --spec ./typescript-project
```

The positional form is also supported:

```sh
pony-bridge add node_ts --frontend typescript ./typescript-project
```

The TypeScript frontend invokes:

```sh
tsc --project /absolute/path/to/project/tsconfig.json
```

The CLI currently resolves the compiler from `PATH`. The Python API supports an explicit `tsc` option for callers that need a particular compiler executable.

## Python API

### `pony_bridge.frontends.javascript.resolve`

```python
def resolve(spec: str = "", **opts) -> ResolvedTarget
```

`spec` is a Node executable name or path. An empty string selects `node`.

The resolver performs these steps:

1. verify that the executable exists or is available through `PATH`;
2. execute a short Node probe;
3. read the executable path, Node prefix, internal Node directory, and Node version;
4. search for `node_api.h`;
5. search for a linkable `libnode.so`, `libnode.dylib`, or `libnode.dll`;
6. return the resolved target.

The Node probe does not execute a project and does not install packages.

### `pony_bridge.frontends.typescript.resolve`

```python
def resolve(spec: str = "", **opts) -> ResolvedTarget
```

`spec` is a project directory. An empty string selects the current directory.

Recognized options are:

| Option | Type | Default | Effect |
|---|---|---|---|
| `tsc` | `str` | `"tsc"` | Compiler executable used for the project build |
| `node_spec` | `str` | `"node"` | Node executable passed to the JavaScript resolver |

The resolver verifies the project directory and `tsconfig.json`, runs `tsc`, and then calls the JavaScript resolver. It does not download packages, run the compiled application, or infer a C ABI from TypeScript exports.

### `ResolvedTarget`

Both frontends return the shared dataclass:

```python
@dataclass
class ResolvedTarget:
    header_path: Path
    link_name: str
    search_paths: list[Path]
    clang_args: list[str]
    notes: list[str]
```

For a successful Node target:

- `header_path` points to `node_api.h`.
- `link_name` is `node`.
- `search_paths` contains the directory holding `libnode`.
- `clang_args` includes C mode, the Node header directory, and host compiler system include directories.
- `notes` records Node version, executable path, header path, and library path.

For TypeScript, `notes` also records the project path and the command used to compile it.

## Discovery behavior

### Node executable probe

The JavaScript frontend runs a small script with the selected executable. It reads:

- `process.execPath`;
- `process.config.prefix`;
- `process.config.variables.nodedir` when present;
- `process.versions.node`.

A failed process or invalid JSON response raises `FrontendError` with the command failure details.

### Header search

The resolver searches installation roots derived from:

- `NODE_HOME`;
- `NODE_PATH`;
- the Node probe’s `nodedir`;
- the Node probe’s prefix;
- the executable’s parent installation root;
- `/usr`;
- `/usr/local`.

Within each root it checks both layouts:

```text
<root>/include/node_api.h
<root>/include/node/node_api.h
```

It also checks the common system locations `/usr/include/node/node_api.h` and `/usr/local/include/node/node_api.h`.

### Library search

The resolver searches for these library names under each discovered root’s `lib`, `lib64`, `bin`, and root directories:

```text
libnode.so
libnode.dylib
libnode.dll
```

It also checks `/usr/lib`, `/usr/lib/aarch64-linux-gnu`, and `/usr/lib/x86_64-linux-gnu`.

A Node executable without a linkable development library is rejected. A runtime executable alone is not enough for this C-ABI frontend.

## Generated Pony package

The CLI creates a directory such as:

```text
bridges/node/
├── bridge.json
└── node.pony
```

The generated source contains:

```pony
use "path:/directory/containing/libnode"
use "lib:node"
```

It then emits the supported declarations discovered in `node_api.h` and exposes them through a primitive derived from the bridge name. For example, a bridge named `node` normally produces `LibNode`.

Consumers import the generated package:

```pony
use "bridges/node"

actor Main
  new create(env: Env) =>
    env.out.print("Node bridge loaded")
```

The public primitive contains generated wrappers for bindable functions and constants. The parser records unsupported declarations in the generated source comment instead of silently dropping them.

## ABI and ownership rules

The generated bridge is a raw FFI boundary. It is not a memory-safe Node addon wrapper.

Callers must define:

- which actor owns each Node-API environment and value;
- whether a function may run on a Pony scheduler thread;
- how Node-API handles and references remain valid;
- how Node-API status values become Pony errors;
- which native resources require explicit release calls;
- whether callbacks can arrive from foreign threads;
- how shutdown and runtime teardown are ordered.

The current parser refuses or skips unsupported declarations such as variadic functions, callbacks, by-value structs, and unsupported pointer targets. A generated binding that compiles still requires a reviewed Pony safety wrapper before application use.

## Error contract

Both resolvers raise `pony_bridge.frontends.FrontendError` for expected environment and input failures.

Typical JavaScript errors include:

```text
Node executable not found: ...
Node probe failed (...): ...
Node probe returned invalid JSON: ...
node_api.h not found. Install Node.js development headers or set NODE_HOME.
libnode is not linkable on this installation. Install a Node.js development package that provides libnode.so/.dylib.
```

Typical TypeScript errors include:

```text
TypeScript project directory not found: ...
.../tsconfig.json not found
tsc not found in PATH. Install TypeScript with npm.
tsc failed in ... (exit ...): ...
```

The CLI prints these errors and exits with status `1`.

## Manifest provenance

A successful CLI invocation writes `bridge.json`. The manifest records:

- bridge name and generated primitive;
- Node link name and library search path;
- source header path;
- libclang arguments;
- frontend notes, including tool versions and selected artifacts;
- generated Pony files;
- pony-bridge version.

The TypeScript manifest identifies both the project directory and the `tsc --project tsconfig.json` build step.

## Version and platform behavior

The frontend relies on the local Node installation and its development files. It does not vendor Node headers or `libnode`.

The implementation searches Linux and macOS-style library names and includes common Linux multiarch directories. Windows support requires a Node installation whose import or shared library can be consumed by the local Pony toolchain.

The generated header must be compatible with the libclang version used by `pony-bridge`. The generated library must be linkable by the same platform and architecture targeted by `ponyc`.

## Verification procedure

Run unit tests:

```sh
python -m pytest tests/ -q
```

Resolve JavaScript:

```sh
pony-bridge add node --frontend javascript --project-root /tmp/node-bridge-smoke
```

Resolve TypeScript:

```sh
pony-bridge add node_ts --frontend typescript --spec /tmp/typescript-project \
  --project-root /tmp/node-bridge-smoke
```

Then import the generated bridge from a small Pony actor and compile it with `ponyc`. A valid verification must include a runtime execution, not only source generation.

## Non-goals

The frontends do not provide direct bindings for:

- arbitrary npm packages;
- JavaScript functions or TypeScript exports;
- the Node module loader as a Pony package manager;
- automatic conversion of JavaScript objects to Pony objects;
- safe callback scheduling across Node and Pony runtimes;
- Node runtime startup and shutdown orchestration;
- a general JavaScript worker or RPC protocol.

Those capabilities belong in a future actor-owned protocol bridge.
