"""OpenSSL 3.x discovery frontend.

This frontend resolves an installed development environment only. It never
builds or downloads OpenSSL and refuses installations that provide only static
libraries for the shared-linking path.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable

from pony_bridge.frontends import FrontendError, ResolvedTarget, host_c_include_args

__all__ = ["resolve"]

_SHARED_SUFFIXES = (".so", ".dylib", ".dll")
_MULTIARCH = {
    "aarch64": "aarch64-linux-gnu",
    "arm64": "aarch64-linux-gnu",
    "x86_64": "x86_64-linux-gnu",
    "amd64": "x86_64-linux-gnu",
}


def _unique_paths(paths: Iterable[Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        try:
            resolved = path.expanduser().resolve()
        except OSError:
            continue
        if resolved not in seen and resolved.is_dir():
            seen.add(resolved)
            result.append(resolved)
    return result


def _run(command: list[str], label: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise FrontendError(f"could not run {label}: {exc}") from exc


def _pkg_config() -> tuple[list[Path], list[Path], list[str], str] | None:
    executable = shutil.which("pkg-config")
    if not executable:
        return None
    for package in ("openssl", "libssl", "libcrypto"):
        probe = _run([executable, "--modversion", package], "pkg-config")
        if probe.returncode != 0:
            continue
        cflags = _run([executable, "--cflags", package], "pkg-config")
        libs = _run([executable, "--libs", package], "pkg-config")
        if cflags.returncode != 0 or libs.returncode != 0:
            continue
        include_dirs = [Path(arg[2:]) for arg in cflags.stdout.split() if arg.startswith("-I")]
        search_dirs = [Path(arg[2:]) for arg in libs.stdout.split() if arg.startswith("-L")]
        link_names = [arg[2:] for arg in libs.stdout.split() if arg.startswith("-l")]
        system_includes, system_libs = _system_dirs()
        return (
            _unique_paths(include_dirs or system_includes),
            _unique_paths(search_dirs or system_libs),
            link_names,
            f"pkg-config {package} ({probe.stdout.strip()})",
        )
    return None


def _prefix_dirs(prefix: Path) -> tuple[list[Path], list[Path]]:
    include_dirs = [prefix / "include"]
    lib_dirs = [prefix / "lib", prefix / "lib64", prefix / "bin"]
    return _unique_paths(include_dirs), _unique_paths(lib_dirs)


def _system_dirs() -> tuple[list[Path], list[Path]]:
    multiarch = _MULTIARCH.get(platform.machine().lower())
    lib_dirs = [Path("/usr/lib"), Path("/usr/local/lib"), Path("/lib")]
    if multiarch:
        lib_dirs = [Path("/usr/lib") / multiarch, Path("/lib") / multiarch, *lib_dirs]
    include_dirs = [Path("/usr/local/include"), Path("/usr/include")]
    return _unique_paths(include_dirs), _unique_paths(lib_dirs)


def _find_header(include_dirs: Iterable[Path], name: str) -> Path | None:
    for directory in include_dirs:
        candidate = directory / "openssl" / name
        if candidate.is_file():
            return candidate.resolve()
    return None


def _find_shared(lib_dirs: Iterable[Path], name: str) -> Path | None:
    for directory in lib_dirs:
        try:
            entries = sorted(directory.iterdir())
        except OSError:
            continue
        candidates = [
            path for path in entries
            if path.name == f"lib{name}.so"
            or path.name.startswith(f"lib{name}.so.")
            or path.name == f"lib{name}.dylib"
            or path.name == f"lib{name}.dll"
        ]
        if candidates:
            return candidates[0].resolve()
    return None


def _openssl_version(prefix: Path | None = None) -> str:
    candidates = []
    if prefix:
        candidates.append(prefix / "bin" / "openssl")
    else:
        found = shutil.which("openssl")
        if found:
            candidates.append(Path(found))
    for executable in candidates:
        if not executable.is_file() and shutil.which(str(executable)) is None:
            continue
        probe = _run([str(executable), "version"], "openssl")
        if probe.returncode == 0:
            match = re.search(r"OpenSSL\s+(\d+)\.(\d+)\.(\d+)", probe.stdout)
            if match:
                return f"{match.group(1)}.{match.group(2)}.{match.group(3)}"
    return "unknown"


def _version_is_supported(version: str) -> bool:
    return version != "unknown" and version.split(".", 1)[0] == "3"


def resolve(spec: str = "", **opts) -> ResolvedTarget:
    """Resolve OpenSSL 3.x headers and both shared libraries.

    ``spec`` is an installation prefix. If empty, environment variables,
    pkg-config, and standard system paths are considered in that order.
    """
    include_dirs: list[Path] = []
    lib_dirs: list[Path] = []
    method = ""
    prefix: Path | None = None
    pkg_link_names: list[str] = []

    if spec:
        prefix = Path(spec).expanduser().resolve()
        if not prefix.is_dir():
            raise FrontendError(f"OpenSSL prefix not found: {prefix}")
        include_dirs, lib_dirs = _prefix_dirs(prefix)
        method = f"explicit prefix {prefix}"
    else:
        for key in ("OPENSSL_HOME", "OPENSSL_ROOT_DIR"):
            value = os.environ.get(key)
            if value:
                candidate = Path(value).expanduser().resolve()
                if candidate.is_dir():
                    prefix = candidate
                    include_dirs, lib_dirs = _prefix_dirs(candidate)
                    method = f"{key}={candidate}"
                    break
        if not method:
            pkg = _pkg_config()
            if pkg:
                include_dirs, lib_dirs, pkg_link_names, method = pkg
        if not method:
            include_dirs, lib_dirs = _system_dirs()
            method = "standard system paths"

    # An explicit prefix or pkg-config result must remain coherent. Falling
    # back to /usr here could silently pair selected headers with unrelated
    # system libraries. Standard-path discovery already returns system dirs.
    if method == "standard system paths":
        include_dirs, lib_dirs = _system_dirs()
    else:
        include_dirs = _unique_paths(include_dirs)
        lib_dirs = _unique_paths(lib_dirs)

    ssl_header = _find_header(include_dirs, "ssl.h")
    crypto_header = _find_header(include_dirs, "crypto.h")
    if ssl_header is None:
        raise FrontendError(
            f"OpenSSL ssl.h not found via {method}. Install the OpenSSL development headers "
            "or pass --spec /path/to/openssl."
        )
    if crypto_header is None:
        raise FrontendError(
            f"OpenSSL crypto.h not found via {method}. Install the OpenSSL development headers "
            "or pass --spec /path/to/openssl."
        )

    ssl_library = _find_shared(lib_dirs, "ssl")
    crypto_library = _find_shared(lib_dirs, "crypto")
    if ssl_library is None:
        raise FrontendError(
            f"shared libssl not found via {method}; static-only OpenSSL installations are "
            "not supported by the default bridge"
        )
    if crypto_library is None:
        raise FrontendError(
            f"shared libcrypto not found via {method}; static-only OpenSSL installations are "
            "not supported by the default bridge"
        )

    version = _openssl_version(prefix)
    if not _version_is_supported(version):
        raise FrontendError(
            f"unsupported or undetectable OpenSSL version {version!r}; "
            "the OpenSSL frontend requires OpenSSL 3.x"
        )

    link_names = ["ssl", "crypto"]
    if pkg_link_names and all(name in pkg_link_names for name in link_names):
        link_names = [name for name in link_names if name in pkg_link_names]

    notes = [
        f"OpenSSL {version}",
        f"Discovery: {method}",
        f"SSL header: {ssl_header}",
        f"Crypto header: {crypto_header}",
        f"libssl: {ssl_library}",
        f"libcrypto: {crypto_library}",
    ]
    facade = Path(__file__).resolve().parents[1] / "openssl_facade.h"
    if not facade.is_file():
        raise FrontendError(f"packaged OpenSSL facade is missing: {facade}")
    return ResolvedTarget(
        header_path=facade,
        link_name="ssl",
        link_names=link_names,
        search_paths=_unique_paths([ssl_library.parent, crypto_library.parent]),
        clang_args=["-x", "c", *sum((["-I", str(path)] for path in include_dirs), []), *host_c_include_args()],
        notes=notes,
    )
