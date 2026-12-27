"""CPython frontend — locate Python.h + libpython via sysconfig.

Given a Python spec ('python3', '3.12', or a path to an interpreter), runs
the interpreter to query sysconfig for the header path, library path, and
version, then returns a ResolvedTarget the existing parser/emitter pipeline
can consume.

Requirements:
- Python development headers (Python.h) must be installed:
  python3.X-dev on Debian/Ubuntu, python3-devel on Fedora/RHEL.
- The linker must find libpython via a .so or .dylib symlink (provided by
  the dev package). Static-only (.a) libpython is refused — static
  embedding is a different problem.
- Py_ENABLE_SHARED must be true (the interpreter was built with shared
  library support).

Optional spec values:
- ''        → python3
- 'python3' → system python3
- '3'       → python3
- '3.12'    → python3.12
- 'python3.12' → python3.12
- '/path/to/python3.12' → that interpreter
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from pony_bridge.frontends import FrontendError, ResolvedTarget, host_c_include_args

__all__ = ["resolve"]


_PROBE_SCRIPT = r"""
import sys
import sysconfig
import json

cfg = sysconfig.get_config_vars()
paths = sysconfig.get_paths()

out = {
    "version": "%d.%d.%d" % sys.version_info[:3],
    "version_short": "%d.%d" % sys.version_info[:2],
    "include": paths.get("include"),
    "platinclude": paths.get("platinclude"),
    "libdir": cfg.get("LIBDIR") or cfg.get("libdir"),
    "ldlibrary": cfg.get("LDLIBRARY"),
    "instsoname": cfg.get("INSTSONAME"),
    "ldversion": cfg.get("LDVERSION"),
    "shared": bool(cfg.get("Py_ENABLE_SHARED")),
    "prefix": sys.prefix,
    "executable": sys.executable,
}
print(json.dumps(out))
"""


def _interpreter_for_spec(spec: str) -> str:
    """Turn the user's spec into an interpreter we can invoke."""
    if not spec or spec in ("python3", "3"):
        return "python3"
    if spec in ("python", "python2", "2"):
        raise FrontendError(
            "Python 2 is not supported; use 'python3' or an explicit version like '3.12'"
        )
    if spec.startswith("/"):
        return spec
    if spec.startswith("python"):
        return spec
    # Bare version like "3.12" or "3"
    if re.match(r"^3(\.\d+)?$", spec):
        return f"python{spec}"
    raise FrontendError(
        f"cannot interpret Python spec {spec!r}; use 'python3', a version like "
        "'3.12', or a path to an interpreter"
    )


def _probe(interpreter: str) -> dict:
    """Run the probe script under the interpreter and return parsed JSON."""
    if shutil.which(interpreter) is None and not Path(interpreter).is_file():
        raise FrontendError(f"interpreter not found: {interpreter}")
    try:
        proc = subprocess.run(
            [interpreter, "-c", _PROBE_SCRIPT],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FrontendError(
            f"could not run interpreter {interpreter!r}: {exc}"
        ) from exc
    if proc.returncode != 0:
        raise FrontendError(
            f"{interpreter} -c <probe> failed ({proc.returncode}): "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise FrontendError(
            f"{interpreter}: probe did not produce valid JSON: {exc}"
        ) from exc


def _link_name_from_lib(filename: str) -> str:
    """libpython3.12.so.1.0 → python3.12; libpython3.12.a → python3.12."""
    base = filename
    if base.startswith("lib"):
        base = base[3:]
    for marker in (".so", ".dylib", ".dll", ".a"):
        idx = base.find(marker)
        if idx != -1:
            base = base[:idx]
            break
    return base


def _find_linker_library(link_name: str, libdir: Path) -> tuple[Path, str]:
    """Locate a linkable libpython in libdir. Returns (path, kind).

    kind is 'shared' (has .so/.dylib symlink the linker can resolve) or
    'static' (.a only). Raises FrontendError if neither exists.
    """
    for ext in (".so", ".dylib"):
        candidate = libdir / f"lib{link_name}{ext}"
        if candidate.exists() or candidate.is_symlink():
            return candidate, "shared"
    candidate_a = libdir / f"lib{link_name}.a"
    if candidate_a.exists():
        return candidate_a, "static"
    raise FrontendError(
        f"linker cannot find lib{link_name}.so (or .dylib) in {libdir}; "
        "install the Python development package (python3.X-dev on Debian/Ubuntu, "
        "python3-devel on Fedora/RHEL) which provides the linker symlink"
    )


def resolve(spec: str = "", **opts) -> ResolvedTarget:
    """Resolve a Python spec to Python.h + libpython.

    spec: '', 'python3', '3', '3.12', 'python3.12', or a path to an interpreter.
    """
    interpreter = _interpreter_for_spec(spec)
    info = _probe(interpreter)

    if not info.get("shared"):
        raise FrontendError(
            f"{interpreter} was built without shared library support "
            "(Py_ENABLE_SHARED is false). A shared libpython is required "
            "to link from Pony."
        )

    include_path = None
    python_h = None
    for candidate_dir in (info.get("include"), info.get("platinclude")):
        if not candidate_dir:
            continue
        candidate_path = Path(candidate_dir)
        candidate_python_h = candidate_path / "Python.h"
        if candidate_python_h.is_file():
            include_path = candidate_path
            python_h = candidate_python_h
            break
    if include_path is None or python_h is None:
        searched = [d for d in (info.get("include"), info.get("platinclude")) if d]
        raise FrontendError(
            f"Python.h not found (searched: {', '.join(searched) or '(no paths)'}). "
            "Install the Python development package: python3.X-dev on "
            "Debian/Ubuntu, python3-devel on Fedora/RHEL."
        )

    libdir = info.get("libdir")
    if not libdir:
        raise FrontendError(f"sysconfig did not report LIBDIR for {interpreter}")
    libdir_path = Path(libdir)

    ldlibrary = info.get("ldlibrary")
    instsoname = info.get("instsoname")
    candidates = [name for name in (ldlibrary, instsoname) if name]
    if not candidates:
        raise FrontendError(
            f"sysconfig did not report LDLIBRARY or INSTSONAME for {interpreter}"
        )

    library_path = None
    library_name = None
    for name in candidates:
        candidate = libdir_path / name
        if candidate.exists() or candidate.is_symlink():
            library_path = candidate
            library_name = name
            break
    if library_path is None or library_name is None:
        raise FrontendError(
            f"libpython library not found in {libdir_path} "
            f"(looked for: {', '.join(candidates)}). "
            "Install the Python development package "
            "(python3.X-dev / python3-devel)."
        )

    link_name = _link_name_from_lib(library_name)
    if not link_name:
        raise FrontendError(
            f"could not derive a link name from library {library_name!r}"
        )

    linker_path, linker_kind = _find_linker_library(link_name, libdir_path)
    if linker_kind == "static":
        raise FrontendError(
            f"only static {linker_path} is present; embedding a static "
            "libpython requires extra link flags and is not supported by "
            "v1. Install the Python dev package to get a shared libpython."
        )

    clang_args = ["-x", "c", f"-I{include_path}", *host_c_include_args()]
    platinc_str = info.get("platinclude")
    if platinc_str:
        platinc_path = Path(platinc_str)
        if platinc_path != include_path:
            clang_args.append(f"-I{platinc_path}")

    notes = [
        f"CPython {info.get('version', 'unknown')}",
        f"interpreter: {info.get('executable', interpreter)}",
        f"header: {python_h}",
        f"library: {library_path}",
        f"linker target: {linker_path}",
    ]

    return ResolvedTarget(
        header_path=python_h,
        link_name=link_name,
        search_paths=[libdir_path],
        clang_args=clang_args,
        notes=notes,
    )
