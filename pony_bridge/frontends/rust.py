"""Rust crate frontend — invoke cbindgen to produce a C header.

Given a path to a Rust crate (a directory containing Cargo.toml), this
frontend builds the crate in release mode, runs cbindgen to emit a C
header from the crate's `pub extern "C"` exports, locates the built
cdylib/staticlib, and returns a ResolvedTarget for the existing
header_parse → emit_pony → manifest pipeline.

Requirements:
- The crate must declare a C-ABI-compatible library target in Cargo.toml:

      [lib]
      crate-type = ["cdylib"]     # produces lib<crate>.so / .dylib
      # or
      crate-type = ["staticlib"]  # produces lib<crate>.a

- Public C-ABI exports must be marked `#[no_mangle] pub extern "C" fn`.

- Rust toolchain (cargo) must be in PATH.
- cbindgen must be in PATH (cargo install cbindgen).

Optional spec values:
- '/path/to/crate'        → that crate directory
- './crate'               → relative crate directory
- '.'                    → current directory if it contains Cargo.toml

Cargo workspaces: point at a member crate's directory, not the workspace
root. The workspace root's Cargo.toml does not identify a single crate
for cbindgen to generate a header from.

If the caller passes `header_output`, the generated header is written
there (creating parent dirs as needed). Otherwise a temp directory is
used and left on disk for the caller to consume.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from pony_bridge.frontends import FrontendError, ResolvedTarget, host_c_include_args

__all__ = ["resolve"]


def _check_tool(name: str, hint: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise FrontendError(f"{name} not found in PATH. {hint}")
    return path


def _read_crate_name(crate_dir: Path) -> str:
    """Ask cargo for the package name (no parsing of Cargo.toml)."""
    try:
        proc = subprocess.run(
            ["cargo", "metadata", "--format-version", "1", "--no-deps"],
            cwd=crate_dir,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FrontendError(f"cargo metadata failed: {exc}") from exc
    if proc.returncode != 0:
        raise FrontendError(
            f"cargo metadata failed in {crate_dir}: "
            f"{proc.stderr.strip() or proc.stdout.strip()}"
        )
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise FrontendError(
            f"cargo metadata returned invalid JSON: {exc}"
        ) from exc

    packages = data.get("packages", [])
    if not packages:
        raise FrontendError(f"cargo metadata returned no packages for {crate_dir}")

    # Prefer the package whose manifest matches our crate_dir, to avoid
    # confusion in workspaces where `--no-deps` may still return siblings.
    manifest_match = str((crate_dir / "Cargo.toml").resolve())
    for pkg in packages:
        if pkg.get("manifest_path") == manifest_match:
            name = pkg.get("name")
            if name:
                return name
    name = packages[0].get("name")
    if not name:
        raise FrontendError(f"crate name not found in metadata for {crate_dir}")
    return name


def _find_library(crate_dir: Path, crate_name: str) -> tuple[Path, str]:
    """Locate lib<crate>.so/.dylib or .a in target/release."""
    target_release = crate_dir / "target" / "release"
    if not target_release.is_dir():
        raise FrontendError(
            f"{target_release}: not found after cargo build"
        )
    underscored = crate_name.replace("-", "_")
    for ext in (".so", ".dylib"):
        candidate = target_release / f"lib{underscored}{ext}"
        if candidate.exists() or candidate.is_symlink():
            return candidate, "shared"
    candidate_a = target_release / f"lib{underscored}.a"
    if candidate_a.exists():
        return candidate_a, "static"
    available = sorted(p.name for p in target_release.glob("lib*"))
    raise FrontendError(
        f"no lib{underscored}.so/.dylib/.a found in {target_release}. "
        "The crate must declare `[lib] crate-type = [\"cdylib\"]` or "
        "`[\"staticlib\"]` in Cargo.toml. "
        f"Found: {', '.join(available) or '(no lib files)'}"
    )


def resolve(
    spec: str = "",
    header_output: Optional[Path] = None,
    **opts,
) -> ResolvedTarget:
    """Resolve a Rust crate path to a generated C header + built library.

    spec:           path to the crate directory (contains Cargo.toml)
    header_output:  if given, write the cbindgen header here; otherwise
                    a temp directory is used and left on disk
    """
    if not spec:
        raise FrontendError(
            "rust frontend requires a crate path "
            "(e.g. 'pony-bridge add mycrate --frontend rust ./my-crate')"
        )

    crate_dir = Path(spec).expanduser().resolve()
    if not crate_dir.is_dir():
        raise FrontendError(f"crate directory not found: {crate_dir}")
    if not (crate_dir / "Cargo.toml").is_file():
        raise FrontendError(f"{crate_dir}: no Cargo.toml (not a Rust crate)")

    _check_tool("cargo", "Install the Rust toolchain: https://rustup.rs")
    _check_tool("cbindgen", "Install cbindgen: cargo install cbindgen")

    crate_name = _read_crate_name(crate_dir)
    underscored = crate_name.replace("-", "_")

    # Build the crate. `cargo build --release` is incremental — fast if the
    # library is already up to date — and ensures the artifact exists.
    try:
        proc = subprocess.run(
            ["cargo", "build", "--release"],
            cwd=crate_dir,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise FrontendError(f"cargo build failed: {exc}") from exc
    if proc.returncode != 0:
        stderr = proc.stderr.strip() or proc.stdout.strip()
        raise FrontendError(
            f"cargo build --release failed in {crate_dir} "
            f"(exit {proc.returncode}): {stderr[-2000:]}"
        )

    library_path, library_kind = _find_library(crate_dir, crate_name)

    tmpdir: Optional[Path] = None
    if header_output is not None:
        header_path = Path(header_output)
        header_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        tmpdir = Path(tempfile.mkdtemp(prefix="pony_bridge_rust_"))
        header_path = tmpdir / f"{underscored}.h"

    try:
        proc = subprocess.run(
            ["cbindgen", "--lang", "c", "--output", str(header_path)],
            cwd=crate_dir,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if proc.returncode != 0:
            stderr = proc.stderr.strip() or proc.stdout.strip()
            raise FrontendError(
                f"cbindgen failed in {crate_dir} (exit {proc.returncode}): "
                f"{stderr[-2000:]}"
            )
        if not header_path.is_file():
            raise FrontendError(
                f"cbindgen reported success but {header_path} does not exist. "
                "The crate likely has no `#[no_mangle] pub extern \"C\"` "
                "items to export, or cbindgen could not find its config."
            )
        if header_path.stat().st_size == 0:
            raise FrontendError(
                f"cbindgen produced an empty header at {header_path}. "
                "The crate may export no C-ABI symbols."
            )
    except Exception:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)
        raise

    notes = [
        f"Rust crate: {crate_name}",
        f"crate path: {crate_dir}",
        f"library: {library_path} ({library_kind})",
        f"cbindgen header: {header_path}",
        "regenerate: rerun `pony-bridge add` (cargo + cbindgen produce the header)",
    ]

    return ResolvedTarget(
        header_path=header_path,
        link_name=underscored,
        search_paths=[library_path.parent],
        clang_args=["-x", "c", *host_c_include_args()],
        notes=notes,
    )
