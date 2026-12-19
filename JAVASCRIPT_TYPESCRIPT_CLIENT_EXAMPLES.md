# JavaScript and TypeScript client usage examples

## What these examples use

The current frontends expose the Node-API C boundary. They do not expose arbitrary JavaScript functions or TypeScript exports as Pony methods.

The examples therefore show two supported client actions:

- generating a Node-API bridge and consuming the generated Pony primitive;
- compiling a TypeScript project before consuming the same Node-API bridge.

A real JavaScript or TypeScript application API needs a native Node-API addon or a future process/protocol worker. The frontend does not invent that boundary.

## JavaScript bridge: generate and consume a Node-API package

Create a clean Pony project and generate the bridge:

```sh
mkdir -p /tmp/pony-node-client
pony-bridge add node --frontend javascript \
  --project-root /tmp/pony-node-client
```

The command creates:

```text
/tmp/pony-node-client/
├── bridges/
│   └── node/
│       ├── bridge.json
│       └── node.pony
└── main.pony
```

Use the generated package from `main.pony`:

```pony
use "bridges/node"

actor Main
  new create(env: Env) =>
    // This constant is emitted by the current Node-API smoke header.
    env.out.print(LibNode.napi_module_version().string())
```

Compile and run it with the same Node library installation used during resolution:

```sh
ponyc -o /tmp/pony-node-client/bin /tmp/pony-node-client
LD_LIBRARY_PATH=/usr/lib/aarch64-linux-gnu \
  /tmp/pony-node-client/bin/pony-node-client
```

The generated primitive name is derived from the bridge name. A bridge named `node` produces `LibNode`; a bridge named `node_api` produces `LibNodeApi`.

## JavaScript bridge: choose a specific Node installation

When the runtime and development files are not the default installation, pass the executable path:

```sh
pony-bridge add node --frontend javascript \
  --spec /opt/node-22/bin/node \
  --project-root ./pony-node-client
```

The resolver probes that executable, searches its installation roots, and records the selected executable, header, library, and Node version in `bridges/node/bridge.json`.

Set `NODE_HOME` when the headers are installed in a separate prefix:

```sh
NODE_HOME=/opt/node-22-dev \
  pony-bridge add node --frontend javascript \
  --spec /opt/node-22/bin/node \
  --project-root ./pony-node-client
```

The selected installation still needs a linkable `libnode` library. A Node executable alone is insufficient.

## JavaScript bridge: use a native addon boundary

The generated bridge is most useful with a reviewed native addon facade. The facade should expose a small C ABI and keep Node-API handles inside one owner actor.

A conceptual wrapper layout is:

```text
native-addon/
├── addon.c       # Node-API implementation
├── addon.h       # selected C ABI consumed by Pony
└── binding.gyp   # or the project’s native build configuration
```

The Pony side should bind `addon.h`, not the entire Node-API header, when the application needs a stable operation such as `image_resize`, `crypto_sign`, or `http_request`. The generated Node-API bridge remains the runtime integration layer. The application-specific C facade is the reviewed API layer.

A small facade might expose:

```c
#ifdef __cplusplus
extern "C" {
#endif

// Returns 0 on success. The output buffer belongs to the caller.
int addon_transform(const unsigned char* input, unsigned long input_len,
                    unsigned char* output, unsigned long output_capacity,
                    unsigned long* output_len);

#ifdef __cplusplus
}
#endif
```

The Pony wrapper must validate lengths, define buffer ownership, and ensure that the function is called only from the actor or worker that owns the native runtime state.

## TypeScript bridge: prepare a project

Create a TypeScript project with an explicit source and output layout:

```sh
mkdir -p /tmp/pony-ts-client/src
cat > /tmp/pony-ts-client/tsconfig.json <<'EOF'
{
  "compilerOptions": {
    "target": "ES2022",
    "module": "commonjs",
    "rootDir": "src",
    "outDir": "dist",
    "strict": true
  },
  "include": ["src/**/*.ts"]
}
EOF

cat > /tmp/pony-ts-client/src/index.ts <<'EOF'
export const answer: number = 42;
EOF
```

Compile the project and generate the bridge:

```sh
pony-bridge add node_ts --frontend typescript \
  --spec /tmp/pony-ts-client \
  --project-root /tmp/pony-ts-client
```

The TypeScript frontend runs:

```sh
tsc --project /tmp/pony-ts-client/tsconfig.json
```

It then resolves the Node-API header and linkable `libnode` using the JavaScript frontend. The manifest records both the project path and the TypeScript compilation command.

## TypeScript bridge: consume the generated package from Pony

Create `/tmp/pony-ts-client/main.pony`:

```pony
use "bridges/node_ts"

actor Main
  new create(env: Env) =>
    env.out.print(LibNodeTs.napi_module_version().string())
```

Compile and run:

```sh
ponyc -o /tmp/pony-ts-client/bin /tmp/pony-ts-client
LD_LIBRARY_PATH=/usr/lib/aarch64-linux-gnu \
  /tmp/pony-ts-client/bin/pony-ts-client
```

The TypeScript source export `answer` is not callable as `LibNodeTs.answer()`. TypeScript compilation validates and emits the project, but it does not create a native ABI for its exports.

## TypeScript bridge: select tools through the Python API

The CLI resolves `tsc` from `PATH`. A Python caller can select a compiler and Node executable explicitly:

```python
from pony_bridge.frontends.typescript import resolve

target = resolve(
    "/opt/projects/pony-ts-client",
    tsc="/opt/typescript/bin/tsc",
    node_spec="/opt/node-22/bin/node",
)

print(target.header_path)
print(target.link_name)
for note in target.notes:
    print(note)
```

The resolver raises `FrontendError` when the project, `tsconfig.json`, compiler, Node executable, Node-API header, or linkable Node library is unavailable.

## A small Pony client wrapper

Generated bindings expose raw pointers and status values. Application code should place them behind a small Pony type that owns the boundary. The following example shows the shape without pretending that the current generated Node-API subset provides a complete application API:

```pony
use "bridges/node"

primitive NodeRuntime
  fun version(): I32 => LibNode.napi_module_version()

actor Main
  new create(env: Env) =>
    let version = NodeRuntime.version()
    if version == 1 then
      env.out.print("Node-API bridge is available")
    else
      env.out.print("unsupported Node-API bridge version")
    end
```

A production wrapper should add explicit error mapping, bounded buffers, shutdown behavior, and actor ownership before exposing operations to application actors.

## Regeneration and clean builds

Regenerate a bridge after changing the selected Node or TypeScript installation:

```sh
rm -rf ./bridges/node ./bridges/node_ts
pony-bridge add node --frontend javascript --project-root .
pony-bridge add node_ts --frontend typescript --spec ./typescript-project \
  --project-root .
```

Then compile a fresh Pony output directory:

```sh
rm -rf ./bin
ponyc -o ./bin .
```

Inspect `bridge.json` before committing generated output. It records the selected toolchain paths and helps identify accidental cross-installation bindings.

## Failure examples

A runtime-only Node installation produces an error similar to:

```text
libnode is not linkable on this installation. Install a Node.js development package that provides libnode.so/.dylib.
```

A TypeScript project without configuration produces:

```text
/path/to/project: tsconfig.json not found
```

A TypeScript type error stops bridge generation. The frontend returns the `tsc` diagnostics instead of emitting a bridge from stale output.
