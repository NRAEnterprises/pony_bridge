"""Emit Pony FFI bindings from a ParsedHeader.

Produces a single .pony package containing:
- `use "lib:..."` (and optional `use "path:..."`) directives
- `use @func[...]` FFI declarations for every bound function
- `struct Foo` opaque markers for pointer targets
- A single `primitive <Name>` namespace exposing wrapper methods for
  every bound function and constant

Why the wrapper primitive: Pony's `use @` declarations are package-scoped.
Consumers importing the bindings package see the primitive's public
methods, not the raw FFI declarations. The wrapper is the public API.

Refused (recorded in comment at end of file):
- C names that collide with Pony keywords
- Any symbol the parser already skipped (recorded there too)
"""

from __future__ import annotations

from typing import Optional

from pony_bridge.header_parse import (
    BoundConstant,
    BoundFunction,
    ParsedHeader,
)


# Pony keywords, constructors, and capabilities that cannot be used as
# method or parameter names.
PONY_KEYWORDS = frozenset({
    "actor", "addressof", "and", "apply", "as", "be", "box", "break",
    "class", "compile_error", "compile_intrinsic", "consume", "continue",
    "create", "digestof", "do", "else", "elseif", "end", "false", "for",
    "fun", "if", "ifdef", "iftype", "in", "init", "interface", "is",
    "isnt", "iso", "let", "match", "new", "not", "null", "object", "or",
    "primitive", "recover", "ref", "repeat", "return", "struct", "tag",
    "then", "this", "trait", "true", "try", "trn", "type", "unreachable",
    "until", "use", "val", "var", "while", "with", "xor",
})


def _capitalize_lib(name: str) -> str:
    """Turn 'z' or 'go_bridge' into a valid Pony primitive name."""
    stripped = name[3:] if name.startswith("lib") else name
    if not stripped:
        return "Lib"
    parts = [part for part in stripped.replace("-", "_").split("_") if part]
    return "Lib" + "".join(part[0].upper() + part[1:] for part in parts)


def _pony_method_name(name: str) -> Optional[str]:
    """Map a C identifier to a valid Pony method identifier."""
    if not name or not name.isidentifier():
        return None
    if name.isupper():
        method = name.lower()
    else:
        method = name[0].lower() + name[1:] if name[0].isupper() else name
    if method in PONY_KEYWORDS:
        return None
    return method


def _sanitize_param_name(name: str, index: int) -> str:
    """Ensure parameter names are valid Pony identifiers."""
    if not name or name in PONY_KEYWORDS or not name.isidentifier():
        return f"arg{index}"
    if name.isupper():
        return name.lower()
    if name[0].isupper():
        return name[0].lower() + name[1:]
    return name


def _escape_pony_string(spelling: str) -> str:
    """Convert a C string literal token to a Pony string literal.

    Pony escape sequences match C for the common cases (\\n, \\t, \\r,
    \\\\, \\", \\0, \\xNN). Any C escape Pony doesn't recognise will
    fail to compile, which is caught at build time.
    """
    if not (spelling.startswith('"') and spelling.endswith('"')):
        raise ValueError(f"expected quoted literal, got: {spelling!r}")
    return spelling


def _emit_function(fn: BoundFunction) -> tuple[str, str, str]:
    """Return (ffi_decl, wrapper_method, skip_reason).

    If skip_reason is non-empty, ffi_decl and wrapper_method are ignored.
    """
    method_name = _pony_method_name(fn.name)
    if method_name is None:
        return ("", "", f"C name '{fn.name}' is not a valid Pony identifier")

    ffi_params: list[str] = []
    for i, (pname, ptype) in enumerate(fn.params):
        safe = _sanitize_param_name(pname, i)
        ffi_params.append(f"{safe}: {ptype}")

    ffi_decl = f"use @{fn.name}[{fn.return_type}]({', '.join(ffi_params)})"

    param_sig = ", ".join(ffi_params)
    arg_names = ", ".join(p.split(":")[0].strip() for p in ffi_params)

    if fn.return_type == "None":
        sig = f"  fun {method_name}({param_sig}) =>"
    else:
        sig = f"  fun {method_name}({param_sig}): {fn.return_type} =>"

    wrapper = f"{sig}\n    @{fn.name}({arg_names})"
    return (ffi_decl, wrapper, "")


def _emit_constant(const: BoundConstant) -> tuple[str, str]:
    """Return (method, skip_reason)."""
    method_name = _pony_method_name(const.name)
    if method_name is None:
        return ("", f"constant '{const.name}' is not a valid Pony identifier")

    if const.pony_type == "String":
        literal = _escape_pony_string(const.value)
        return (f"  fun {method_name}(): String val => {literal}", "")
    return (f"  fun {method_name}(): {const.pony_type} => {const.value}", "")


def emit_pony(
    header: ParsedHeader,
    lib_name: str,
    lib_path: Optional[str] = None,
    primitive_name: Optional[str] = None,
    lib_names: Optional[list[str]] = None,
) -> str:
    """Emit a complete Pony package source for the parsed header.

    lib_name:       primary link name without the 'lib' prefix (e.g. 'z')
    lib_path:       optional directory containing the library; adds use "path:..."
    primitive_name: optional override; default is 'Lib' + capitalised lib_name
    lib_names:      optional additional link names; duplicates are removed
    """
    if primitive_name is None:
        primitive_name = _capitalize_lib(lib_name)

    emitter_skips: list[tuple[str, str]] = []

    ffi_decls: list[str] = []
    wrappers: list[str] = []
    for fn in header.functions:
        ffi_decl, wrapper, reason = _emit_function(fn)
        if reason:
            emitter_skips.append((fn.name, reason))
            continue
        ffi_decls.append(ffi_decl)
        wrappers.append(wrapper)

    # Enum values become constants on the same namespace primitive.
    all_constants: list[BoundConstant] = list(header.constants)
    for enum in header.enums:
        for name, value in enum.values:
            all_constants.append(
                BoundConstant(name=name, value=str(value), pony_type="I32")
            )

    constant_methods: list[str] = []
    for const in all_constants:
        method, reason = _emit_constant(const)
        if reason:
            emitter_skips.append((const.name, reason))
            continue
        constant_methods.append(method)

    lines: list[str] = []
    lines.append("// Auto-generated by pony-bridge")
    lines.append(f"// Source header: {header.path.name}")
    lines.append(f"// Library: {lib_name}")
    lines.append("")

    if lib_path:
        lines.append(f'use "path:{lib_path}"')
    link_names = list(dict.fromkeys([lib_name, *(lib_names or [])]))
    for name in link_names:
        lines.append(f'use "lib:{name}"')
    lines.append("")

    if ffi_decls:
        lines.extend(ffi_decls)
        lines.append("")

    valid_structs: list[str] = []
    for s in header.structs:
        if not s.name.isidentifier() or not s.name[0].isalpha() or "_" in s.name:
            emitter_skips.append((s.name, "struct name is not valid in Pony v1"))
        elif s.name not in valid_structs:
            valid_structs.append(s.name)
    if valid_structs:
        for name in valid_structs:
            lines.append(f"struct {name}")
        lines.append("")

    lines.append(f"primitive {primitive_name}")
    for w in wrappers:
        lines.append(w)
    for c in constant_methods:
        lines.append(c)

    if not wrappers and not constant_methods:
        lines.append("  fun _empty() => None")

    lines.append("")

    all_skips = list(header.skipped) + emitter_skips
    if all_skips:
        lines.append("/*")
        lines.append("Not bound by pony-bridge v1:")
        for name, reason in all_skips:
            lines.append(f"  {name}: {reason}")
        lines.append("*/")
        lines.append("")

    return "\n".join(lines)
