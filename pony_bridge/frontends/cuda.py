"""CUDA frontend — locate CUDA toolkit headers and libraries.

NVIDIA's CUDA toolkit is a family of libraries with known header names and
library filenames, but the mapping isn't 1:1 (cusolver's public header is
cusolverDn.h, cublas's is cublas_v2.h, etc.). This frontend is a discovery
preset — given a short library name or a path, it locates the .h and .so
and returns a ResolvedTarget for the existing pipeline.

Requirements:
- The CUDA toolkit (headers + shared libs) installed somewhere findable.
- cuDNN, NCCL, NVML, nvJPEG may need separate packages — they are NOT
  part of the CUDA toolkit; on Ubuntu they come from libcudnn8-dev,
  libnccl2/2-dev, nvidia-utils (nvml), etc.

Search order for the CUDA root:
1. CUDA_HOME or CUDA_PATH environment variable
2. The nvcc in PATH (typically /usr/local/cuda/bin/nvcc → /usr/local/cuda)
3. Standard locations: /usr/local/cuda, /opt/cuda (Arch's `cuda` package),
   /usr/local/cuda-* (versioned installs)

Header lookup order:
- <root>/include/<header>
- <root>/targets/*/include/<header>
- /usr/include/<header>
- /usr/local/include/<header>

Library lookup order:
- <root>/lib64/lib<name>.so
- <root>/lib/lib<name>.so
- /usr/lib/x86_64-linux-gnu/lib<name>.so (and aarch64)
- /usr/lib64/, /usr/lib/, /usr/local/lib/
"""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path
from typing import Optional

from pony_bridge.frontends import FrontendError, ResolvedTarget, host_c_include_args

__all__ = ["resolve"]


# Known CUDA library short names → (header filename, library link name).
# The link name is usually identical to the short name; it differs where
# CUDA ships a metapackage (cusolver) or the short name is an alias.
_LIBRARY_MAP: dict[str, tuple[str, str]] = {
    "cudart":     ("cuda_runtime.h",  "cudart"),
    "cuda":       ("cuda.h",          "cuda"),       # driver API
    "cublas":     ("cublas_v2.h",     "cublas"),
    "cublaslt":   ("cublasLt.h",      "cublasLt"),
    "curand":     ("curand.h",        "curand"),
    "cudnn":      ("cudnn.h",         "cudnn"),
    "nvrtc":      ("nvrtc.h",         "nvrtc"),
    "cufft":      ("cufft.h",         "cufft"),
    "cusparse":   ("cusparse.h",      "cusparse"),
    "cusolver":   ("cusolverDn.h",    "cusolver"),
    "cusolverdn": ("cusolverDn.h",    "cusolver"),
    "cusolversp": ("cusolverSp.h",    "cusolver"),
    "cusolverrf": ("cusolverRf.h",    "cusolver"),
    "nvml":       ("nvml.h",          "nvml"),
    "nccl":       ("nccl.h",          "nccl"),
    "nvjpeg":     ("nvjpeg.h",        "nvjpeg"),
    "nvblas":     ("nvblas.h",        "nvblas"),
    "npp":        ("nppi.h",          "nppc"),       # npp is split across nppc/nppial/nppi...
}


def _candidate_cuda_roots() -> list[Path]:
    """Standard locations for the CUDA toolkit, in priority order."""
    roots: list[Path] = []

    for var in ("CUDA_HOME", "CUDA_PATH"):
        val = os.environ.get(var)
        if val:
            roots.append(Path(val))

    nvcc = shutil.which("nvcc")
    if nvcc:
        resolved = Path(nvcc).resolve()
        roots.append(resolved.parent.parent)

    for candidate in ("/usr/local/cuda", "/opt/cuda"):
        roots.append(Path(candidate))

    for pattern_root in (Path("/usr/local"), Path("/opt")):
        if pattern_root.is_dir():
            for child in sorted(pattern_root.glob("cuda-*"), reverse=True):
                roots.append(child)

    # Dedupe while preserving order
    seen: set[Path] = set()
    result: list[Path] = []
    for r in roots:
        try:
            r_resolved = r.resolve()
        except OSError:
            continue
        if r_resolved not in seen and r.is_dir():
            seen.add(r_resolved)
            result.append(r)
    return result


def _header_search_dirs(roots: list[Path]) -> list[Path]:
    dirs: list[Path] = []
    for root in roots:
        dirs.append(root / "include")
        targets_dir = root / "targets"
        if targets_dir.is_dir():
            for target in sorted(targets_dir.iterdir()):
                inc = target / "include"
                if inc.is_dir():
                    dirs.append(inc)
    dirs.append(Path("/usr/include"))
    dirs.append(Path("/usr/local/include"))
    return dirs


def _library_search_dirs(roots: list[Path]) -> list[Path]:
    machine = platform.machine().lower()
    multiarch_aliases = {
        "x86_64": "x86_64-linux-gnu",
        "amd64": "x86_64-linux-gnu",
        "aarch64": "aarch64-linux-gnu",
        "arm64": "aarch64-linux-gnu",
    }
    multiarch = multiarch_aliases.get(machine)

    dirs: list[Path] = []
    for root in roots:
        dirs.append(root / "lib64")
        dirs.append(root / "lib")
    if multiarch:
        dirs.append(Path(f"/usr/lib/{multiarch}"))
    dirs.append(Path("/usr/lib64"))
    dirs.append(Path("/usr/lib"))
    dirs.append(Path("/usr/local/lib"))
    return dirs


def _find_header(header_name: str, dirs: list[Path]) -> Optional[Path]:
    for d in dirs:
        if not d.is_dir():
            continue
        candidate = d / header_name
        if candidate.is_file():
            return candidate
    return None


def _find_library(link_name: str, dirs: list[Path]) -> tuple[Optional[Path], Optional[Path]]:
    """Return (linker_path, versioned_path).

    linker_path is lib<name>.so (what the linker needs for -l<name>).
    versioned_path is lib<name>.so.N if only a versioned file exists —
    returned so the caller can print a useful error.
    """
    for d in dirs:
        if not d.is_dir():
            continue
        direct = d / f"lib{link_name}.so"
        if direct.is_file() or direct.is_symlink():
            return direct, None
        # Look for versioned file to give a better error message
        versioned = sorted(d.glob(f"lib{link_name}.so.*"))
        if versioned:
            return None, versioned[0]
    return None, None


def _detect_cuda_version(root: Optional[Path]) -> Optional[str]:
    """Read CUDA version from version.json or nvcc, best effort."""
    if root is not None:
        version_json = root / "version.json"
        if version_json.is_file():
            try:
                import json
                data = json.loads(version_json.read_text())
                cudart = data.get("cuda_cudart", {})
                if isinstance(cudart, dict) and cudart.get("version"):
                    return str(cudart["version"])
                if data.get("cuda_runtime_version"):
                    return str(data["cuda_runtime_version"])
            except Exception:
                pass
    nvcc = shutil.which("nvcc")
    if nvcc:
        try:
            import subprocess
            proc = subprocess.run(
                [nvcc, "--version"],
                capture_output=True, text=True, timeout=10, check=False,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if "release" in line and "V" in line:
                        # "Cuda compilation tools, release 12.3, V12.3.101"
                        parts = line.split("release")
                        if len(parts) >= 2:
                            ver = parts[1].strip().split(",")[0].strip()
                            return ver
        except Exception:
            pass
    return None


def resolve(spec: str = "", **opts) -> ResolvedTarget:
    """Resolve a CUDA library name or path to header + library.

    spec: empty (default 'cudart'), a known short name ('cublas', 'cudnn',
          'curand', 'nvrtc', 'nccl', 'nvml', ...), a path to a CUDA root
          directory, or a path to a .h file.
    """
    roots = _candidate_cuda_roots()

    # --- Case 1: spec looks like a header path ---
    if spec and ("/" in spec or spec.endswith(".h")):
        candidate = Path(spec).expanduser()
        if candidate.is_file() and candidate.suffix == ".h":
            header_path = candidate.resolve()
            # Derive link name from the header filename
            stem = header_path.stem
            # common mappings: cuda_runtime → cudart
            reverse_map = {
                "cuda_runtime": "cudart",
                "cuda_runtime_api": "cudart",
                "cuda": "cuda",
                "cublas_v2": "cublas",
                "cublas": "cublas",
                "cudnn": "cudnn",
            }
            link_name = reverse_map.get(stem, stem)
            lib_dirs = _library_search_dirs(roots)
            lib_path, versioned = _find_library(link_name, lib_dirs)
            if lib_path is None:
                if versioned is not None:
                    raise FrontendError(
                        f"library lib{link_name}.so not found (only versioned "
                        f"{versioned.name} exists). The linker needs the "
                        f"unversioned symlink. Install the dev package or run "
                        f"`ldconfig`."
                    )
                raise FrontendError(
                    f"library lib{link_name}.so not found. Is the CUDA "
                    f"toolkit installed?"
                )
            return ResolvedTarget(
                header_path=header_path,
                link_name=link_name,
                search_paths=[lib_path.parent],
                clang_args=["-x", "c", f"-I{header_path.parent}", *host_c_include_args()],
                notes=[
                    f"CUDA header: {header_path}",
                    f"library: {lib_path}",
                ],
            )
        elif candidate.is_dir():
            # Treat as a CUDA root; default to cudart
            roots = [candidate.resolve()] + [r for r in roots if r != candidate.resolve()]
            spec = spec if spec in _LIBRARY_MAP else "cudart"
            if spec not in _LIBRARY_MAP:
                spec = "cudart"

    # --- Case 2: spec is a known short name or empty ---
    if not spec:
        spec = "cudart"

    key = spec.lower()
    if key not in _LIBRARY_MAP:
        raise FrontendError(
            f"unknown CUDA library name: {spec!r}. "
            f"Known: {', '.join(sorted(_LIBRARY_MAP))}. "
            "Alternatively pass a path to a CUDA root directory or a .h file."
        )

    header_name, link_name = _LIBRARY_MAP[key]

    header_dirs = _header_search_dirs(roots)
    header_path = _find_header(header_name, header_dirs)
    if header_path is None:
        searched = ", ".join(str(d) for d in header_dirs if d.is_dir())
        raise FrontendError(
            f"CUDA header {header_name} not found. Searched: {searched}. "
            "Install the CUDA toolkit (nvidia-cuda-toolkit on Debian/Ubuntu, "
            "cuda on Arch), or set CUDA_HOME to the toolkit directory."
        )

    lib_dirs = _library_search_dirs(roots)
    lib_path, versioned = _find_library(link_name, lib_dirs)
    if lib_path is None:
        if versioned is not None:
            raise FrontendError(
                f"lib{link_name}.so not found (only versioned "
                f"{versioned.name} exists at {versioned.parent}). The linker "
                f"needs the unversioned symlink. Install the dev package "
                f"(cuda-*-dev on Ubuntu, cuda-tools on Arch) or run "
                f"`ldconfig`."
            )
        searched = ", ".join(str(d) for d in lib_dirs if d.is_dir())
        raise FrontendError(
            f"lib{link_name}.so not found. Searched: {searched}. "
            "Install the CUDA toolkit shared libraries."
        )

    cuda_version = _detect_cuda_version(roots[0] if roots else None)

    clang_args = ["-x", "c", f"-I{header_path.parent}", *host_c_include_args()]
    # If header_path's parent differs from the primary include dir, add both
    primary_include = (roots[0] / "include") if roots else None
    if primary_include and primary_include.is_dir() and primary_include != header_path.parent:
        clang_args.append(f"-I{primary_include}")
    else:
        platinc = header_path.parent
        if platinc.is_dir() and platinc != header_path.parent:
            clang_args.append(f"-I{platinc}")

    notes = [
        f"CUDA library: {link_name}",
        f"header: {header_path}",
        f"library: {lib_path}",
    ]
    if cuda_version:
        notes.append(f"CUDA version: {cuda_version}")

    return ResolvedTarget(
        header_path=header_path,
        link_name=link_name,
        search_paths=[lib_path.parent],
        clang_args=clang_args,
        notes=notes,
    )
