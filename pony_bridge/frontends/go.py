"""Go frontend — invoke go build -buildmode=c-shared.

Given a path to a Go package (directory with .go files), this frontend runs
`go build -buildmode=c-shared` to produce a C-ABI shared library and the
header cgo generates from `//export` annotations. Then it hands the header
to the existing header_parse → emit_pony → manifest pipeline.

Requirements:
- Go toolchain (go) must be in PATH.
- The target package must be `package main` with a `func main()` (may be
  empty). Go's c-shared mode requires this; library packages need a
  wrapper main package that re-exports them.
- Exported functions must have:

      import "C"

      //export Foo
      func Foo(arg C.int) C.int { ... }

  cgo type rules apply: only C-compatible types in exported signatures.

Library naming:
- Go writes `lib<name>.so` (Linux), `lib<name>.dylib` (macOS), or
  `lib<name>.dll` (Windows; untested) at the -o path, plus `<name>.h`
  alongside it (same basename, .h suffix).
- `<name>` defaults to the directory basename, hyphen-normalised to
  underscores. Override with lib_name=... .
- Outputs land in `<pkg>/target/` (matches the Rust frontend convention
  so target/ can be gitignored consistently).

Note: even with no //export functions, cgo emits a header containing
boilerplate types (GoString, GoInt, ...). The downstream parser will
register those as opaque structs. Ignore them in the generated .pony —
they are harmless and not user code.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from pony_bridge.frontends import FrontendError, ResolvedTarget, host_c_include_args

__all__ = ["resolve"]


def _check_go() -> str:
    path = shutil.which("go")
    if path is None:
        raise FrontendError(
            "go not found in PATH. Install the Go toolchain: https://go.dev/dl/"
        )
    return path


def _shared_ext() -> str:
    sysname = platform.system().lower()
    if sysname == "darwin":
        return ".dylib"
    if sysname == "windows":
        return ".dll"
    return ".so"


def _package_name(pkg_dir: Path) -> str:
    """Ask `go list` for the package name (main vs library)."""
    try:
        proc = subprocess.run(
            ["go", "list", "-f", "{{.Name}}", "."],
            cwd=pkg_dir,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FrontendError(f"go list failed: {exc}") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.strip() or proc.stdout.strip()
        raise FrontendError(
            f"go list failed in {pkg_dir}: {stderr}"
        )
    name = proc.stdout.strip()
    if not name:
        raise FrontendError(f"go list returned no package name for {pkg_dir}")
    return name


def resolve(
    spec: str = "",
    lib_name: Optional[str] = None,
    header_output: Optional[Path] = None,
    **opts,
) -> ResolvedTarget:
    """Resolve a Go package path to a cgo-generated header + c-shared library.

    spec:           path to the Go package directory (containing .go files)
    lib_name:       optional override for the library base name
                    (default: the directory basename, hyphens → underscores)
    header_output:  if given, copy the cgo header to this path and return
                    that as the header_path; otherwise the header stays
                    at <pkg>/target/lib<name>.h
    """
    if not spec:
        raise FrontendError(
            "go frontend requires a package path "
            "(e.g. 'pony-bridge add mylib --frontend go ./my-go-pkg')"
        )

    pkg_dir = Path(spec).expanduser().resolve()
    if not pkg_dir.is_dir():
        raise FrontendError(f"package directory not found: {pkg_dir}")

    if not any(pkg_dir.glob("*.go")):
        raise FrontendError(f"{pkg_dir}: no .go files (not a Go package)")

    _check_go()

    pkg_name = _package_name(pkg_dir)
    if pkg_name != "main":
        raise FrontendError(
            f"Go package in {pkg_dir} is `package {pkg_name}` — "
            "c-shared mode requires `package main` with a `func main()` "
            "(which may be empty). Create a wrapper main package that "
            "re-exports the library's functions with `//export` "
            "annotations and `import \"C\"`, or point at an existing "
            "wrapper."
        )

    library_base = (lib_name or pkg_dir.name).replace("-", "_")
    ext = _shared_ext()
    target_dir = pkg_dir / "target"
    target_dir.mkdir(exist_ok=True)
    output_lib = target_dir / f"lib{library_base}{ext}"
    # cgo writes the header at <output_without_ext>.h — so for -o
    # target/libfoo.so the header lands at target/libfoo.h.
    output_header = target_dir / f"lib{library_base}.h"

    try:
        proc = subprocess.run(
            ["go", "build", "-buildmode=c-shared", "-o", str(output_lib), "."],
            cwd=pkg_dir,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FrontendError(f"go build failed: {exc}") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.strip() or proc.stdout.strip()
        raise FrontendError(
            f"go build -buildmode=c-shared failed in {pkg_dir} "
            f"(exit {proc.returncode}): {stderr[-2000:]}"
        )

    if not output_lib.is_file():
        raise FrontendError(
            f"go build reported success but {output_lib} does not exist. "
            "c-shared mode should have produced the shared library."
        )
    if not output_header.is_file():
        raise FrontendError(
            f"go build reported success but {output_header} does not exist. "
            "cgo always emits a header for c-shared — this usually means "
            "the package is missing `import \"C\"` in the file with the "
            "//export annotations."
        )

    final_header = output_header
    if header_output is not None:
        requested = Path(header_output).expanduser().resolve()
        if requested != output_header.resolve():
            requested.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(output_header, requested)
            final_header = requested

    notes = [
        f"Go package: {pkg_dir.name}",
        f"package path: {pkg_dir}",
        f"library: {output_lib}",
        f"cgo header: {output_header}",
        "regenerate: rerun `pony-bridge add` "
        "(go build regenerates header alongside the .so)",
    ]

    return ResolvedTarget(
        header_path=final_header,
        link_name=library_base,
        search_paths=[output_lib.parent],
        clang_args=["-x", "c", *host_c_include_args()],
        notes=notes,
    )
