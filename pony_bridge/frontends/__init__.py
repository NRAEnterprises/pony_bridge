"""Frontends for pony-bridge.

A frontend resolves a spec (like "python3", a crate path, or "cuda") to a
C header + link name + search paths, then hands off to the existing
header_parse → emit_pony → manifest pipeline.

Three kinds:

- Discovery      — locate an installed header + library (CPython, CUDA, SQL)
- Production     — run an external tool that emits a header (cbindgen for
                   Rust, go build -buildmode=c-shared, or tsc plus Node-API)
- Shim generation — build a C ABI layer over a library that doesn't expose
                   one (C++ shim generator; not in v1)

Every frontend exposes:

    def resolve(spec: str, **opts) -> ResolvedTarget

and raises FrontendError on failure.

Frontends are loaded lazily so missing optional dependencies (cbindgen,
cargo, go, tsc, nvcc, Node headers, or SQL headers) don't break importing the package.
"""

from __future__ import annotations

import importlib
import platform
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, cast

__all__ = [
    "FrontendError",
    "ResolvedTarget",
    "get_frontend",
    "list_frontends",
    "host_c_include_args",
]


class FrontendError(Exception):
    """Raised when a frontend cannot resolve a spec to a header + library."""


@dataclass
class ResolvedTarget:
    """A header + library pair resolved by a frontend.

    Everything the existing pipeline needs to generate bindings.

    - header_path   — the C header the parser will read
    - link_name     — link name WITHOUT 'lib' prefix (e.g. "z" for libz)
    - search_paths  — directories containing the library for use "path:..."
    - clang_args    — extra arguments passed to libclang (e.g. -I/usr/include)
    - link_names    — optional additional libraries, retaining link_name for compatibility
    - notes         — provenance for the generated bridge.json (e.g.
                      "cbindgen 0.26", "CPython 3.12", "CUDA 12.3")
    """
    header_path: Path
    link_name: str
    search_paths: list[Path] = field(default_factory=list)
    clang_args: list[str] = field(default_factory=lambda: ["-x", "c"])
    notes: list[str] = field(default_factory=list)
    link_names: list[str] = field(default_factory=list)


def host_c_include_args() -> list[str]:
    """Return host compiler system include directories for bundled libclang."""
    compiler = shutil.which("cc") or shutil.which("clang")
    directories: list[Path] = []
    if compiler:
        try:
            proc = subprocess.run(
                [compiler, "-E", "-v", "-"], input="", capture_output=True,
                text=True, timeout=10, check=False,
            )
            in_search = False
            for line in proc.stderr.splitlines():
                if line.strip() == "#include <...> search starts here:":
                    in_search = True
                    continue
                if in_search and line.strip() == "End of search list.":
                    break
                if in_search and line.strip():
                    candidate = Path(line.strip())
                    if candidate.is_dir():
                        directories.append(candidate)
        except (OSError, subprocess.SubprocessError):
            pass
    machine = platform.machine().lower()
    multiarch = {"aarch64": "aarch64-linux-gnu", "arm64": "aarch64-linux-gnu",
                 "x86_64": "x86_64-linux-gnu", "amd64": "x86_64-linux-gnu"}.get(machine)
    if multiarch:
        directories.append(Path("/usr/include") / multiarch)
    directories.extend([Path("/usr/local/include"), Path("/usr/include")])
    result: list[str] = []
    seen: set[Path] = set()
    for directory in directories:
        try:
            resolved = directory.resolve()
        except OSError:
            continue
        if resolved.is_dir() and resolved not in seen:
            seen.add(resolved)
            result.extend(["-isystem", str(resolved)])
    return result


# Names of frontends shipped in this package. Imported lazily so missing
# external tools (cbindgen, cargo, go, nvcc) don't break startup.
_KNOWN_FRONTENDS: frozenset[str] = frozenset({
    "python",
    "rust",
    "go",
    "cuda",
    "sql",
    "javascript",
    "typescript",
    "openssl",
})


def list_frontends() -> list[str]:
    """Names of frontends shipped with this package."""
    return sorted(_KNOWN_FRONTENDS)


def get_frontend(name: str) -> Callable[..., ResolvedTarget]:
    """Load and return the resolve() callable for a named frontend.

    Raises FrontendError if the name is unknown or the module cannot be
    imported (e.g. missing optional dependency).
    """
    if name not in _KNOWN_FRONTENDS:
        raise FrontendError(
            f"unknown frontend: {name!r}. "
            f"Available: {', '.join(list_frontends())}"
        )
    try:
        module = importlib.import_module(f"pony_bridge.frontends.{name}")
    except ImportError as exc:
        raise FrontendError(
            f"frontend '{name}' failed to import: {exc}"
        ) from exc
    resolve = getattr(module, "resolve", None)
    if not callable(resolve):
        raise FrontendError(
            f"frontend '{name}' does not expose a resolve() function"
        )
    return cast(Callable[..., ResolvedTarget], resolve)
