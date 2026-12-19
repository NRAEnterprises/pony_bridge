"""CLI entry point for pony-bridge.

Subcommands:
  add     parse a C header, emit Pony bindings, write bridge.json
  list    show bridges registered in the current project
  remove  delete a bridge (prompts unless --force)
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from pony_bridge.emit_pony import _capitalize_lib, emit_pony
from pony_bridge.frontends import FrontendError, get_frontend
from pony_bridge.header_parse import ParseError, parse_header
from pony_bridge.manifest import (
    BridgeManifest,
    HeaderRef,
    LibraryRef,
    ManifestError,
    discover_bridges,
    write_manifest,
)

PONY_BRIDGE_VERSION = "0.1.0"


def _sanitize_primitive(name: str) -> str:
    """Turn an arbitrary name into a valid Pony identifier.

    Pony identifiers: letters, digits, underscores; must start with a letter
    or underscore. Hyphens, plus signs, dots, etc. become underscores.
    """
    cleaned = "".join(c if (c.isalnum() or c == "_") else "_" for c in name)
    if not cleaned or not (cleaned[0].isalpha() or cleaned[0] == "_"):
        cleaned = "Lib" + cleaned
    return cleaned


def _cmd_add(args: argparse.Namespace) -> int:
    lib_name: str = args.lib_name

    if not lib_name or lib_name in (".", "..") or "/" in lib_name or "\\" in lib_name:
        print(f"ERROR: invalid lib name: {lib_name!r}", file=sys.stderr)
        return 1

    if args.frontend and args.header:
        print("ERROR: --header cannot be combined with --frontend", file=sys.stderr)
        return 1

    target = None
    if args.frontend:
        try:
            frontend_spec = args.frontend_spec or args.frontend_spec_option or ""
            target = get_frontend(args.frontend)(frontend_spec)
        except FrontendError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        header_path = target.header_path
        link_name = target.link_name
        lib_path = target.search_paths[0] if target.search_paths else None
        link_names = list(target.link_names)
        clang_args = target.clang_args
    else:
        if not args.header:
            print("ERROR: --header is required unless --frontend is used", file=sys.stderr)
            return 1
        header_path = Path(args.header).expanduser().resolve()
        link_name = lib_name
        lib_path = Path(args.lib_path).expanduser().resolve() if args.lib_path else None
        link_names = []
        clang_args = args.clang_arg or None
    project_root = (
        Path(args.project_root).expanduser().resolve()
        if args.project_root
        else Path.cwd()
    )
    bridge_dir = project_root / "bridges" / lib_name

    if bridge_dir.exists() and not args.force:
        print(f"ERROR: bridge '{lib_name}' already exists at {bridge_dir}", file=sys.stderr)
        print("       use --force to overwrite", file=sys.stderr)
        return 1

    try:
        parsed = parse_header(header_path, clang_args=clang_args)
    except ParseError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    total_bound = (
        len(parsed.functions)
        + len(parsed.constants)
        + sum(len(e.values) for e in parsed.enums)
        + len(parsed.structs)
    )
    if total_bound == 0:
        print(f"ERROR: nothing bindable in {header_path}", file=sys.stderr)
        if parsed.skipped:
            print("  skipped:", file=sys.stderr)
            for name, reason in parsed.skipped:
                print(f"    {name}: {reason}", file=sys.stderr)
        return 1

    primitive = args.primitive or _sanitize_primitive(_capitalize_lib(lib_name))
    lib_search_paths = (
        [str(path) for path in target.search_paths]
        if target
        else ([str(lib_path)] if lib_path else [])
    )

    pony_source = emit_pony(
        parsed,
        lib_name=link_name,
        lib_path=str(lib_path) if lib_path else None,
        primitive_name=primitive,
        lib_names=link_names,
    )

    bridge_dir.mkdir(parents=True, exist_ok=True)
    pony_file = bridge_dir / f"{lib_name}.pony"
    pony_file.write_text(pony_source, encoding="utf-8")

    manifest = BridgeManifest(
        name=lib_name,
        pony_primitive=primitive,
            library=LibraryRef(
                link_name=link_name,
                search_paths=lib_search_paths,
                link_names=link_names,
            ),
        header=HeaderRef(
            name=header_path.name,
            source_path=str(header_path),
            clang_args=list(clang_args) if clang_args else ["-x", "c"],
        ),
        generated_files=[pony_file.name],
        pony_bridge_version=PONY_BRIDGE_VERSION,
        platform_notes=list(target.notes) if target else [],
    )
    write_manifest(bridge_dir / "bridge.json", manifest)

    enum_value_count = sum(len(e.values) for e in parsed.enums)
    print(f"Generated {pony_file}")
    print(f"  primitive: {primitive}")
    print(f"  functions: {len(parsed.functions)}")
    print(f"  constants: {len(parsed.constants)}")
    print(f"  enums:     {len(parsed.enums)} ({enum_value_count} values)")
    print(f"  structs:   {len(parsed.structs)}")
    if parsed.skipped:
        print(f"  skipped:   {len(parsed.skipped)}")
        for name, reason in parsed.skipped:
            print(f"    {name}: {reason}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    project_root = (
        Path(args.project_root).expanduser().resolve()
        if args.project_root
        else Path.cwd()
    )
    bridges = discover_bridges(project_root)

    if not bridges:
        print("No bridges found.")
        return 0

    print(f"{'NAME':<20} {'PRIMITIVE':<20} {'LINK':<15} GENERATED")
    print("-" * 78)
    for _subdir, manifest in bridges:
        print(
            f"{manifest.name:<20} {manifest.pony_primitive:<20} "
            f"{manifest.library.link_name:<15} {manifest.generated_at}"
        )
    return 0


def _cmd_remove(args: argparse.Namespace) -> int:
    lib_name: str = args.lib_name
    project_root = (
        Path(args.project_root).expanduser().resolve()
        if args.project_root
        else Path.cwd()
    )
    bridge_dir = project_root / "bridges" / lib_name

    if not bridge_dir.is_dir():
        print(f"ERROR: no bridge named '{lib_name}' at {bridge_dir}", file=sys.stderr)
        return 1

    if not args.force:
        print(f"Remove bridge '{lib_name}' at {bridge_dir}? [y/N] ", end="", flush=True)
        try:
            answer = input().strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("Canceled.")
            return 1

    shutil.rmtree(bridge_dir)
    print(f"Removed {bridge_dir}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pony-bridge",
        description="Generate Pony FFI bindings for C-ABI libraries.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"pony-bridge {PONY_BRIDGE_VERSION}",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    add_p = sub.add_parser("add", help="generate bindings for a header or frontend")
    add_p.add_argument(
        "lib_name",
        help="bridge directory/name (or link name for direct header mode)",
    )
    add_p.add_argument(
        "frontend_spec",
        nargs="?",
        help="frontend-specific spec, such as a crate, Go package, or SQL dialect",
    )
    add_p.add_argument(
        "--spec",
        dest="frontend_spec_option",
        default=None,
        help="frontend-specific spec; equivalent to the optional positional spec",
    )
    add_p.add_argument("--header", default=None, help="path to the C header (.h)")
    add_p.add_argument(
        "--frontend",
        choices=("cuda", "go", "javascript", "openssl", "python", "rust", "sql", "typescript"),
        default=None,
        help="resolve the target using an installed ecosystem frontend",
    )
    add_p.add_argument(
        "--lib-path",
        default=None,
        help="optional directory containing the library",
    )
    add_p.add_argument(
        "--primitive",
        default=None,
        help="override generated primitive name (default: Lib<Name>)",
    )
    add_p.add_argument(
        "--project-root",
        default=None,
        help="project directory (default: cwd)",
    )
    add_p.add_argument(
        "--clang-arg",
        action="append",
        default=None,
        help="extra clang argument (repeatable, e.g. --clang-arg=-I/usr/include)",
    )
    add_p.add_argument(
        "--force",
        action="store_true",
        help="overwrite an existing bridge",
    )
    add_p.set_defaults(func=_cmd_add)

    list_p = sub.add_parser("list", help="show bridges in the current project")
    list_p.add_argument(
        "--project-root",
        default=None,
        help="project directory (default: cwd)",
    )
    list_p.set_defaults(func=_cmd_list)

    remove_p = sub.add_parser("remove", help="remove a bridge")
    remove_p.add_argument("lib_name", help="bridge name to remove")
    remove_p.add_argument(
        "--project-root",
        default=None,
        help="project directory (default: cwd)",
    )
    remove_p.add_argument(
        "--force",
        action="store_true",
        help="skip confirmation prompt",
    )
    remove_p.set_defaults(func=_cmd_remove)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not hasattr(args, "func"):
        parser.print_help()
        return 2

    try:
        return args.func(args)
    except ManifestError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
