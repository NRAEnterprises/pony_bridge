"""Parse C headers via libclang into a Pony-bindable declaration set.

v1 scope:
- Functions and opaque pointer types
- Integer, floating-point, and pointer return/parameter types
- Simple #define integer and single-literal string constants
- Enum definitions

Refused (recorded in ParsedHeader.skipped with a reason):
- Variadic functions
- By-value struct passing or return
- Function pointers / callbacks
- Function-like macros and expression macros
- C++ mangled symbols
- Static or internal-linkage declarations

Platform assumption: LP64 integer widths (Linux, macOS). On Windows LLP64
`long` is 32-bit; bindings generated against a Windows library may need
manual adjustment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from clang import cindex as ci


# libclang exposes these enum members at runtime, but the bundled type stubs
# omit many of them. Keep the compatibility escape hatch limited to the enum
# classes; the parser's own data and control flow remain typed normally.
_TypeKind: Any = ci.TypeKind
_LinkageKind: Any = ci.LinkageKind
_CursorKind: Any = ci.CursorKind
_TokenKind: Any = ci.TokenKind


__all__ = [
    "BoundConstant",
    "BoundEnumType",
    "BoundFunction",
    "BoundStruct",
    "ParsedHeader",
    "ParseError",
    "parse_header",
]


class ParseError(Exception):
    """Raised when a header cannot be parsed at all (missing file, syntax errors)."""


@dataclass
class BoundFunction:
    name: str
    return_type: str
    params: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class BoundStruct:
    name: str
    opaque: bool = True


@dataclass
class BoundConstant:
    name: str
    value: str
    pony_type: str  # "I32", "I64", "U32", "U64", "String"


@dataclass
class BoundEnumType:
    name: str
    values: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class ParsedHeader:
    path: Path
    functions: list[BoundFunction] = field(default_factory=list)
    structs: list[BoundStruct] = field(default_factory=list)
    constants: list[BoundConstant] = field(default_factory=list)
    enums: list[BoundEnumType] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)


# Fixed-width mapping for scalar C types. `long`/`unsigned long` assume LP64.
_TYPE_MAP: dict[ci.TypeKind, str] = {
    _TypeKind.VOID: "None",
    _TypeKind.BOOL: "Bool",
    _TypeKind.SCHAR: "I8",
    _TypeKind.UCHAR: "U8",
    _TypeKind.CHAR_S: "I8",
    _TypeKind.CHAR_U: "U8",
    _TypeKind.SHORT: "I16",
    _TypeKind.USHORT: "U16",
    _TypeKind.INT: "I32",
    _TypeKind.UINT: "U32",
    _TypeKind.LONG: "I64",
    _TypeKind.ULONG: "U64",
    _TypeKind.LONGLONG: "I64",
    _TypeKind.ULONGLONG: "U64",
    _TypeKind.FLOAT: "F32",
    _TypeKind.DOUBLE: "F64",
}

_CHAR_KINDS = (
    _TypeKind.SCHAR,
    _TypeKind.UCHAR,
    _TypeKind.CHAR_S,
    _TypeKind.CHAR_U,
)


def _pony_struct_name(name: str) -> str:
    """Map a C record tag to the valid Pony name used by opaque pointers."""
    parts = [part for part in name.replace("-", "_").split("_") if part]
    normalized = "".join(part[0].upper() + part[1:] for part in parts)
    if not normalized:
        normalized = "Anon"
    if not normalized[0].isalpha():
        normalized = "Anon" + normalized
    return normalized


def _same_file(loc_file: Optional[ci.File], header_path: Path) -> bool:
    if loc_file is None:
        return False
    try:
        return Path(loc_file.name).resolve() == header_path.resolve()
    except OSError:
        return False


def _map_type(t: ci.Type) -> str:
    """Map a libclang Type to a Pony FFI type string. Raises ParseError on anything out of scope."""
    canonical = t.get_canonical()
    kind = canonical.kind

    mapped = _TYPE_MAP.get(kind)
    if mapped is not None:
        return mapped

    if kind == _TypeKind.POINTER:
        pointee = canonical.get_pointee().get_canonical()
        pkind = pointee.kind
        if pkind == _TypeKind.VOID:
            return "Pointer[None] tag"
        if pkind in _CHAR_KINDS:
            return "Pointer[U8] tag"
        if pkind == _TypeKind.RECORD:
            name = pointee.get_declaration().spelling
            if name:
                return f"Pointer[{_pony_struct_name(name)}] tag"
            raise ParseError(f"anonymous struct pointer: {canonical.spelling}")
        raise ParseError(f"unsupported pointer target: {pointee.spelling}")

    if kind == _TypeKind.RECORD:
        raise ParseError(f"by-value struct not supported in v1: {canonical.spelling}")

    if kind in (_TypeKind.FUNCTIONPROTO, _TypeKind.FUNCTIONNOPROTO):
        raise ParseError("function pointer not supported in v1")

    if kind == _TypeKind.LONGDOUBLE:
        raise ParseError("long double not supported")

    if kind == _TypeKind.ENUM:
        raise ParseError(f"enum type {canonical.spelling} not supported as function type in v1")

    raise ParseError(f"unmapped type kind {kind.name} ({canonical.spelling})")


def _is_mangled(name: str, cursor: ci.Cursor) -> bool:
    mangled = cursor.mangled_name or ""
    return mangled.startswith("_Z") or "::" in (cursor.get_usr() or "")


def _handle_function(cursor: ci.Cursor, result: ParsedHeader, seen: set[str]) -> None:
    name = cursor.spelling
    if not name or name in seen:
        return

    if cursor.linkage not in (
        _LinkageKind.EXTERNAL,
        _LinkageKind.UNIQUE_EXTERNAL,
    ):
        result.skipped.append((name, f"linkage {cursor.linkage.name} is not external"))
        return

    if _is_mangled(name, cursor):
        result.skipped.append((name, "C++ mangled symbol not supported in v1"))
        return

    if cursor.type.is_function_variadic():
        result.skipped.append((name, "variadic function not supported in v1"))
        return

    try:
        return_type = _map_type(cursor.result_type)
    except ParseError as exc:
        result.skipped.append((name, f"return type: {exc}"))
        return

    params: list[tuple[str, str]] = []
    try:
        for arg in cursor.get_arguments():
            pname = arg.spelling or f"arg{len(params)}"
            ptype = _map_type(arg.type)
            params.append((pname, ptype))
    except ParseError as exc:
        result.skipped.append((name, f"parameter: {exc}"))
        return

    result.functions.append(BoundFunction(name=name, return_type=return_type, params=params))
    seen.add(name)


def _handle_struct(cursor: ci.Cursor, result: ParsedHeader, seen: set[str]) -> None:
    name = cursor.spelling
    if not name or name in seen:
        return
    # Forward declarations and full definitions both register the type name once.
    result.structs.append(BoundStruct(name=_pony_struct_name(name), opaque=True))
    seen.add(name)


def _handle_enum(cursor: ci.Cursor, result: ParsedHeader, seen: set[str]) -> None:
    name = cursor.spelling
    if not name or name in seen:
        return
    values: list[tuple[str, int]] = []
    for child in cursor.get_children():
        if child.kind == _CursorKind.ENUM_CONSTANT_DECL:
            values.append((child.spelling, child.enum_value))
    if values:
        result.enums.append(BoundEnumType(name=name, values=values))
        seen.add(name)


def _handle_macro(cursor: ci.Cursor, result: ParsedHeader, seen: set[str]) -> None:
    name = cursor.spelling
    if not name or name in seen:
        return
    tokens = list(cursor.get_tokens())
    if len(tokens) < 2:
        return  # empty macro; skip silently

    body_first = tokens[1]
    if body_first.kind == _TokenKind.PUNCTUATION and body_first.spelling == "(":
        result.skipped.append((name, "function-like macro not supported"))
        return

    body = " ".join(tok.spelling for tok in tokens[1:]).strip()

    # Single integer literal, optional trailing U/L suffixes
    candidate = body.rstrip("uUlL")
    if candidate.lstrip("-").isdigit():
        try:
            value = int(candidate)
        except ValueError:
            return
        pony_type = "I32" if -(2 ** 31) <= value < 2 ** 31 else "I64"
        result.constants.append(BoundConstant(name=name, value=str(value), pony_type=pony_type))
        seen.add(name)
        return

    # Single string literal (adjacent-literal concatenation refused in v1)
    if len(tokens) == 2 and tokens[1].kind == _TokenKind.LITERAL:
        spelling = tokens[1].spelling
        if spelling.startswith('"') and spelling.endswith('"'):
            result.constants.append(BoundConstant(name=name, value=spelling, pony_type="String"))
            seen.add(name)
        return


def _visit(cursor: ci.Cursor, result: ParsedHeader, header_path: Path, seen: set[str]) -> None:
    for child in cursor.get_children():
        if not _same_file(child.location.file, header_path):
            _visit(child, result, header_path, seen)
            continue

        kind = child.kind
        if kind == _CursorKind.FUNCTION_DECL:
            _handle_function(child, result, seen)
        elif kind == _CursorKind.STRUCT_DECL:
            _handle_struct(child, result, seen)
        elif kind == _CursorKind.ENUM_DECL:
            _handle_enum(child, result, seen)
        elif kind == _CursorKind.MACRO_DEFINITION:
            _handle_macro(child, result, seen)

        _visit(child, result, header_path, seen)


def parse_header(path: Path, clang_args: Optional[list[str]] = None) -> ParsedHeader:
    """Parse a C header into a ParsedHeader. Raises ParseError on syntax errors or missing file."""
    path = Path(path)
    if not path.is_file():
        raise ParseError(f"header not found: {path}")

    index = ci.Index.create()
    args = list(clang_args) if clang_args else ["-x", "c"]

    try:
        tu = index.parse(
            str(path),
            args=args,
            options=ci.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD,
        )
    except ci.TranslationUnitLoadError as exc:
        raise ParseError(f"libclang failed to parse {path}: {exc}") from exc

    for diag in tu.diagnostics:
        if diag.severity >= ci.Diagnostic.Error:
            loc = diag.location
            where = f"{loc.file.name}:{loc.line}" if loc.file else "?"
            raise ParseError(f"{where}: {diag.spelling}")

    result = ParsedHeader(path=path)
    _visit(tu.cursor, result, path, set())
    return result
