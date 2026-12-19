"""JavaScript frontend for Node-API based native integration.

This frontend deliberately targets Node-API, not arbitrary JavaScript packages.
Node-API provides a C ABI for native addons, but a Node executable alone is not
a linkable library. Resolution therefore succeeds only when node_api.h and a
linkable libnode shared library are available.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from pony_bridge.frontends import FrontendError, ResolvedTarget, host_c_include_args

__all__ = ["resolve"]


def _node_info(executable: str) -> dict[str, str]:
    script = (
        "const c=process.config.variables;"
        "console.log(JSON.stringify({exec:process.execPath,prefix:process.config.prefix,"
        "nodedir:c.nodedir||'',version:process.versions.node}))"
    )
    try:
        proc = subprocess.run(
            [executable, "-e", script],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FrontendError(f"could not run Node executable {executable!r}: {exc}") from exc
    if proc.returncode != 0:
        raise FrontendError(
            f"Node probe failed ({proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    import json
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise FrontendError(f"Node probe returned invalid JSON: {exc}") from exc


def _node_roots(info: dict[str, str]) -> list[Path]:
    roots: list[Path] = []
    for key in ("NODE_HOME", "NODE_PATH"):
        value = os.environ.get(key)
        if value:
            roots.append(Path(value))
    for key in ("nodedir", "prefix"):
        value = info.get(key)
        if value:
            roots.append(Path(value))
    executable = Path(info["exec"]).resolve()
    roots.extend([executable.parent.parent, Path("/usr"), Path("/usr/local")])
    result: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if resolved not in seen and resolved.is_dir():
            seen.add(resolved)
            result.append(resolved)
    return result


def _find_header(roots: list[Path]) -> Optional[Path]:
    candidates: list[Path] = []
    for root in roots:
        candidates.extend([root / "include" / "node_api.h", root / "include" / "node" / "node_api.h"])
    candidates.extend([Path("/usr/include/node/node_api.h"), Path("/usr/local/include/node/node_api.h")])
    return next((path for path in candidates if path.is_file()), None)


def _find_library(roots: list[Path]) -> Optional[Path]:
    names = ("libnode.so", "libnode.dylib", "libnode.dll")
    candidates: list[Path] = []
    for root in roots:
        for directory in (root / "lib", root / "lib64", root / "bin", root):
            candidates.extend(directory / name for name in names)
    candidates.extend(Path("/usr/lib") / name for name in names)
    candidates.extend(Path("/usr/lib/aarch64-linux-gnu") / name for name in names)
    candidates.extend(Path("/usr/lib/x86_64-linux-gnu") / name for name in names)
    return next((path for path in candidates if path.is_file() or path.is_symlink()), None)


def resolve(spec: str = "", **opts) -> ResolvedTarget:
    """Resolve Node-API headers and libnode for a JavaScript bridge.

    ``spec`` may be a Node executable path or an executable name. The emitted
    binding targets the Node-API C surface; it does not bind arbitrary npm
    functions.
    """
    executable = spec or "node"
    if not Path(executable).is_file() and shutil.which(executable) is None:
        raise FrontendError(
            f"Node executable not found: {executable}. Install Node.js or pass its path."
        )
    info = _node_info(executable)
    roots = _node_roots(info)
    header = _find_header(roots)
    if header is None:
        raise FrontendError(
            "node_api.h not found. Install Node.js development headers or set NODE_HOME."
        )
    library = _find_library(roots)
    if library is None:
        raise FrontendError(
            "libnode is not linkable on this installation. Install a Node.js "
            "development package that provides libnode.so/.dylib."
        )
    return ResolvedTarget(
        header_path=header.resolve(),
        link_name="node",
        search_paths=[library.parent.resolve()],
        clang_args=["-x", "c", f"-I{header.parent}", *host_c_include_args()],
        notes=[
            f"Node.js {info.get('version', 'unknown')}",
            f"Node executable: {info['exec']}",
            f"Node-API header: {header}",
            f"libnode: {library}",
        ],
    )
