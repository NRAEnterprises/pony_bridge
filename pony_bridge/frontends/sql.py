"""SQL client library frontend — locate SQLite, PostgreSQL, MySQL, ODBC.

These are C-ABI client libraries, not a query language. "SQL support" for
Pony means binding the C client for whichever database is being talked to.
Each dialect has its own library and header — this frontend knows where
they live on common systems and returns a ResolvedTarget for the pipeline.

Dialects:
- sqlite3   → sqlite3.h     + libsqlite3.so
- postgres  → libpq-fe.h    + libpq.so
- mysql     → mysql.h       + libmysqlclient.so / libmariadb.so
- odbc      → sqlext.h      + libodbc.so   (sqlext.h pulls in sql.h)

Discovery order:
1. pkg-config (if available) — the most reliable source on Debian/Ubuntu
   where libpq-fe.h lives in /usr/include/postgresql/ (non-standard)
2. Standard include and lib paths — tries all common locations per dialect

Aliases are accepted ('pq' == 'postgres', 'sqlite' == 'sqlite3', etc.).
The spec argument is the dialect name; the returned link_name may differ
from the spec (e.g. spec='postgres' → link_name='pq').
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from pony_bridge.frontends import FrontendError, ResolvedTarget, host_c_include_args

__all__ = ["resolve"]


_DIALECTS: dict[str, dict] = {
    "sqlite3": {
        "aliases": ["sqlite3", "sqlite", "libsqlite3"],
        "headers": ["sqlite3.h"],
        "pkg_config": ["sqlite3"],
        "link_names": ["sqlite3"],
        "include_dirs": ["/usr/include", "/usr/local/include",
                         "/opt/homebrew/include", "/opt/homebrew/opt/sqlite/include"],
    },
    "postgres": {
        "aliases": ["postgres", "postgresql", "libpq", "pq"],
        "headers": ["libpq-fe.h"],
        "pkg_config": ["libpq"],
        "link_names": ["pq"],
        "include_dirs": ["/usr/include", "/usr/include/postgresql",
                         "/usr/local/include", "/usr/local/pgsql/include",
                         "/opt/homebrew/include", "/opt/homebrew/opt/libpq/include"],
    },
    "mysql": {
        "aliases": ["mysql", "mariadb", "libmysqlclient", "libmariadb"],
        "headers": ["mysql.h"],
        "pkg_config": ["mysqlclient", "mariadb"],
        "link_names": ["mysqlclient", "mariadb"],
        "include_dirs": ["/usr/include", "/usr/include/mysql", "/usr/include/mariadb",
                         "/usr/local/include", "/usr/local/mysql/include",
                         "/opt/homebrew/include", "/opt/homebrew/opt/mysql/include",
                         "/opt/homebrew/opt/mariadb/include"],
    },
    "odbc": {
        "aliases": ["odbc", "libodbc", "unixodbc"],
        "headers": ["sqlext.h"],   # includes sql.h internally
        "pkg_config": ["odbc"],
        "link_names": ["odbc"],
        "include_dirs": ["/usr/include", "/usr/local/include",
                         "/opt/homebrew/include", "/opt/homebrew/opt/unixodbc/include"],
    },
}


def _dialect_from_spec(spec: str) -> tuple[str, dict]:
    key = spec.lower().strip()
    for canonical, info in _DIALECTS.items():
        if key == canonical or key in info["aliases"]:
            return canonical, info
    raise FrontendError(
        f"unknown SQL dialect: {spec!r}. "
        f"Known: {', '.join(sorted(_DIALECTS))}"
    )


def _pkg_config_lookup(pkg_names: list[str]) -> Optional[tuple[list[Path], list[Path]]]:
    """Try pkg-config for the first available package name.

    Returns (include_dirs, lib_dirs) or None if pkg-config isn't installed
    or none of the names resolve.
    """
    if shutil.which("pkg-config") is None:
        return None
    for pkg in pkg_names:
        try:
            proc = subprocess.run(
                ["pkg-config", "--cflags", "--libs", pkg],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if proc.returncode != 0:
            continue
        include_dirs: list[Path] = []
        lib_dirs: list[Path] = []
        for token in proc.stdout.split():
            if token.startswith("-I"):
                include_dirs.append(Path(token[2:]))
            elif token.startswith("-L"):
                lib_dirs.append(Path(token[2:]))
        if include_dirs or lib_dirs:
            return include_dirs, lib_dirs
    return None


def _multiarch_lib_dirs() -> list[Path]:
    machine = platform.machine().lower()
    aliases = {
        "x86_64": "x86_64-linux-gnu",
        "amd64": "x86_64-linux-gnu",
        "aarch64": "aarch64-linux-gnu",
        "arm64": "aarch64-linux-gnu",
    }
    dirs = [Path("/usr/lib64"), Path("/usr/lib"), Path("/usr/local/lib")]
    multi = aliases.get(machine)
    if multi:
        dirs.insert(0, Path(f"/usr/lib/{multi}"))
    dirs.extend([
        Path("/opt/homebrew/lib"),
        Path("/opt/homebrew/opt/libpq/lib"),
        Path("/opt/homebrew/opt/mysql/lib"),
        Path("/opt/homebrew/opt/mariadb/lib"),
        Path("/opt/homebrew/opt/unixodbc/lib"),
    ])
    return dirs


def _find_header(header_name: str, search_dirs: list[Path]) -> Optional[Path]:
    for d in search_dirs:
        if not d.is_dir():
            continue
        candidate = d / header_name
        if candidate.is_file():
            return candidate
    return None


def _find_library(link_names: list[str], search_dirs: list[Path]) -> Optional[Path]:
    for name in link_names:
        for d in search_dirs:
            if not d.is_dir():
                continue
            for ext in (".so", ".dylib"):
                candidate = d / f"lib{name}{ext}"
                if candidate.is_file() or candidate.is_symlink():
                    return candidate
    return None


def resolve(spec: str = "", **opts) -> ResolvedTarget:
    """Resolve a SQL dialect name to header + library.

    spec: dialect name — 'sqlite3', 'postgres', 'mysql', 'odbc' (aliases
          accepted: 'pq', 'sqlite', 'mariadb', 'unixodbc', etc.)
    """
    if not spec:
        raise FrontendError(
            "sql frontend requires a dialect: sqlite3, postgres, mysql, or odbc "
            "(e.g. 'pony-bridge add sqlite3 --frontend sql')"
        )

    canonical, info = _dialect_from_spec(spec)

    # --- Header lookup ---
    header_path: Optional[Path] = None

    # 1. pkg-config (best for non-standard include dirs like Debian's postgresql/)
    pkg_result = _pkg_config_lookup(info["pkg_config"])
    if pkg_result is not None:
        pkg_include_dirs, _ = pkg_result
        header_path = _find_header(info["headers"][0], pkg_include_dirs)

    # 2. Standard include dirs per dialect
    if header_path is None:
        std_include = [Path(p) for p in info["include_dirs"]]
        header_path = _find_header(info["headers"][0], std_include)

    if header_path is None:
        searched = ", ".join(info["include_dirs"])
        install_hint = {
            "sqlite3":  "libsqlite3-dev (Debian/Ubuntu) or sqlite (Arch)",
            "postgres": "libpq-dev (Debian/Ubuntu) or postgresql-libs (Arch)",
            "mysql":    "libmysqlclient-dev or libmariadb-dev (Debian/Ubuntu) / mariadb-libs (Arch)",
            "odbc":     "unixodbc-dev (Debian/Ubuntu) or unixodbc (Arch)",
        }[canonical]
        raise FrontendError(
            f"{canonical}: header {info['headers'][0]} not found. "
            f"Searched: {searched}. Install the development package "
            f"({install_hint})."
        )

    # --- Library lookup ---
    lib_path: Optional[Path] = None

    # 1. pkg-config lib dirs
    if pkg_result is not None:
        _, pkg_lib_dirs = pkg_result
        lib_path = _find_library(info["link_names"], pkg_lib_dirs)

    # 2. Standard lib dirs
    if lib_path is None:
        lib_path = _find_library(info["link_names"], _multiarch_lib_dirs())

    if lib_path is None:
        names = ", ".join(f"lib{n}.so" for n in info["link_names"])
        raise FrontendError(
            f"{canonical}: library not found ({names}). "
            f"Install the runtime package or run `ldconfig`."
        )

    # Derive the actual link name from the discovered library filename
    discovered_link_name = lib_path.name[3:].split(".")[0]

    clang_args = ["-x", "c", f"-I{header_path.parent}", *host_c_include_args()]
    # MySQL/MariaDB on Debian: header is in /usr/include/mysql/ but that dir
    # also contains other headers mysql.h #includes; the parent include dir
    # should already be on the search path from header_path.parent. For
    # postgres on Debian header is /usr/include/postgresql/libpq-fe.h and
    # libpq-fe.h includes postgres_ext.h from the same dir — header_path.parent
    # covers it.

    notes = [
        f"SQL dialect: {canonical}",
        f"header: {header_path}",
        f"library: {lib_path}",
        f"link name: {discovered_link_name}",
    ]
    if pkg_result is not None:
        notes.append("discovered via: pkg-config")

    return ResolvedTarget(
        header_path=header_path,
        link_name=discovered_link_name,
        search_paths=[lib_path.parent],
        clang_args=clang_args,
        notes=notes,
    )
