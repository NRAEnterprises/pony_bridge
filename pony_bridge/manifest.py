"""Read and write bridge.json manifests.

A manifest describes one bridge in a consuming project's bridges/ directory.
It records what was generated, where the library came from, and enough
metadata for future pony-bridge versions to detect old manifests.

Schema is versioned (`"schema"` field) so a newer pony-bridge can refuse
to operate on a manifest format it doesn't understand. Unknown top-level
keys are preserved on round-trip, so fields added by hand or by future
versions of the tool survive a read/write cycle.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "BridgeManifest",
    "HeaderRef",
    "LibraryRef",
    "ManifestError",
    "SCHEMA_VERSION",
    "discover_bridges",
    "read_manifest",
    "write_manifest",
]

SCHEMA_VERSION = 1


class ManifestError(Exception):
    """Raised when bridge.json is missing, malformed, or fails validation."""


@dataclass
class LibraryRef:
    link_name: str
    search_paths: list[str] = field(default_factory=list)
    link_names: list[str] = field(default_factory=list)


@dataclass
class HeaderRef:
    name: str
    source_path: str
    clang_args: list[str] = field(default_factory=lambda: ["-x", "c"])


@dataclass
class BridgeManifest:
    name: str
    pony_primitive: str
    library: LibraryRef
    header: HeaderRef
    generated_files: list[str] = field(default_factory=list)
    pony_bridge_version: str = "0.1.0"
    generated_at: str = ""
    platform_notes: list[str] = field(default_factory=list)
    schema: int = SCHEMA_VERSION
    extras: dict[str, Any] = field(default_factory=dict)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate(data: dict[str, Any], path: Path) -> None:
    if not isinstance(data, dict):
        raise ManifestError(f"{path}: manifest must be a JSON object")

    for key in ("name", "pony_primitive", "library", "header"):
        if key not in data:
            raise ManifestError(f"{path}: missing required field '{key}'")

    if not isinstance(data["name"], str) or not data["name"]:
        raise ManifestError(f"{path}: 'name' must be a non-empty string")

    if not isinstance(data["pony_primitive"], str) or not data["pony_primitive"]:
        raise ManifestError(f"{path}: 'pony_primitive' must be a non-empty string")

    lib = data["library"]
    if not isinstance(lib, dict) or not lib.get("link_name"):
        raise ManifestError(f"{path}: 'library.link_name' is required")
    if "link_names" in lib and (
        not isinstance(lib["link_names"], list)
        or not all(isinstance(name, str) and name for name in lib["link_names"])
    ):
        raise ManifestError(f"{path}: 'library.link_names' must be a list of strings")

    hdr = data["header"]
    if not isinstance(hdr, dict) or not hdr.get("name") or not hdr.get("source_path"):
        raise ManifestError(
            f"{path}: 'header.name' and 'header.source_path' are required"
        )

    schema = data.get("schema", SCHEMA_VERSION)
    if not isinstance(schema, int) or schema < 1:
        raise ManifestError(f"{path}: 'schema' must be a positive integer")
    if schema > SCHEMA_VERSION:
        raise ManifestError(
            f"{path}: manifest schema {schema} is newer than this pony-bridge "
            f"supports ({SCHEMA_VERSION}); upgrade pony-bridge"
        )


_KNOWN_KEYS = frozenset({
    "schema",
    "name",
    "pony_primitive",
    "library",
    "header",
    "generated_files",
    "pony_bridge_version",
    "generated_at",
    "platform_notes",
})


def _to_dict(manifest: BridgeManifest) -> dict[str, Any]:
    library_payload: dict[str, Any] = {
        "link_name": manifest.library.link_name,
        "search_paths": list(manifest.library.search_paths),
    }
    if manifest.library.link_names:
        library_payload["link_names"] = list(manifest.library.link_names)

    payload: dict[str, Any] = {
        "schema": manifest.schema,
        "name": manifest.name,
        "pony_primitive": manifest.pony_primitive,
        "library": library_payload,
        "header": {
            "name": manifest.header.name,
            "source_path": manifest.header.source_path,
            "clang_args": list(manifest.header.clang_args),
        },
        "generated_files": list(manifest.generated_files),
        "pony_bridge_version": manifest.pony_bridge_version,
        "generated_at": manifest.generated_at,
        "platform_notes": list(manifest.platform_notes),
    }
    for key, value in manifest.extras.items():
        if key not in payload:
            payload[key] = value
    return payload


def read_manifest(path: Path) -> BridgeManifest:
    """Read and validate a bridge.json. Raises ManifestError on any problem."""
    path = Path(path)
    if not path.is_file():
        raise ManifestError(f"{path}: file not found")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{path}: invalid JSON: {exc}") from exc

    _validate(data, path)

    extras = {k: v for k, v in data.items() if k not in _KNOWN_KEYS}

    return BridgeManifest(
        name=data["name"],
        pony_primitive=data["pony_primitive"],
        library=LibraryRef(
            link_name=data["library"]["link_name"],
            search_paths=list(data["library"].get("search_paths", [])),
            link_names=list(data["library"].get("link_names", [])),
        ),
        header=HeaderRef(
            name=data["header"]["name"],
            source_path=data["header"]["source_path"],
            clang_args=list(data["header"].get("clang_args", ["-x", "c"])),
        ),
        generated_files=list(data.get("generated_files", [])),
        pony_bridge_version=data.get("pony_bridge_version", ""),
        generated_at=data.get("generated_at", ""),
        platform_notes=list(data.get("platform_notes", [])),
        schema=int(data.get("schema", SCHEMA_VERSION)),
        extras=extras,
    )


def write_manifest(path: Path, manifest: BridgeManifest) -> None:
    """Write a manifest atomically. Fills generated_at if blank."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if not manifest.generated_at:
        manifest.generated_at = _utc_now_iso()

    serialized = json.dumps(_to_dict(manifest), indent=2, sort_keys=False) + "\n"

    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(serialized, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise ManifestError(f"{path}: write failed: {exc}") from exc


def discover_bridges(project_root: Path) -> list[tuple[str, BridgeManifest]]:
    """Return (subdir_name, manifest) for every valid bridges/*/bridge.json.

    Silently skips directories whose manifest is missing or fails validation,
    so a single corrupt bridge does not hide the rest.
    """
    bridges_dir = Path(project_root) / "bridges"
    if not bridges_dir.is_dir():
        return []

    found: list[tuple[str, BridgeManifest]] = []
    for child in sorted(bridges_dir.iterdir()):
        if not child.is_dir():
            continue
        manifest_path = child / "bridge.json"
        if not manifest_path.is_file():
            continue
        try:
            found.append((child.name, read_manifest(manifest_path)))
        except ManifestError:
            continue
    return found
