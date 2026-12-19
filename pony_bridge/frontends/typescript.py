"""TypeScript frontend.

TypeScript has no native ABI of its own. This frontend compiles a TypeScript
project with ``tsc`` and then resolves the Node-API C boundary used to host the
result. It intentionally does not claim that ordinary TypeScript exports can
become direct Pony FFI functions.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Optional

from pony_bridge.frontends import FrontendError, ResolvedTarget
from pony_bridge.frontends.javascript import resolve as resolve_javascript

__all__ = ["resolve"]


def resolve(spec: str = "", **opts) -> ResolvedTarget:
    """Compile a TypeScript project and resolve the Node-API boundary.

    ``spec`` is a project directory containing ``tsconfig.json``. The optional
    ``node_spec`` keyword selects the Node executable used for the runtime
    boundary. ``tsc`` must be installed explicitly; this frontend never
    downloads packages or executes an untrusted project during resolution.
    """
    project = Path(spec or ".").expanduser().resolve()
    if not project.is_dir():
        raise FrontendError(f"TypeScript project directory not found: {project}")
    config = project / "tsconfig.json"
    if not config.is_file():
        raise FrontendError(f"{project}: tsconfig.json not found")
    tsc = shutil.which(str(opts.get("tsc", "tsc")))
    if tsc is None:
        raise FrontendError("tsc not found in PATH. Install TypeScript with npm.")
    try:
        proc = subprocess.run(
            [tsc, "--project", str(config)],
            cwd=project, capture_output=True, text=True, timeout=900, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FrontendError(f"tsc failed to start: {exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise FrontendError(f"tsc failed in {project} (exit {proc.returncode}): {detail[-3000:]}")

    target = resolve_javascript(str(opts.get("node_spec", "node")))
    target.notes.insert(0, f"TypeScript project: {project}")
    target.notes.append("compiled with: tsc --project tsconfig.json")
    return target
