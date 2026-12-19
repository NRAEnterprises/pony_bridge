"""Tests for pony_bridge.emit_pony.

Constructs ParsedHeader objects by hand (no libclang needed) and verifies
the emitted Pony source. Covers FFI declarations, wrapper primitive,
constants, structs, and emitter-level skips for Pony keyword collisions.
"""

from pathlib import Path

from pony_bridge.emit_pony import emit_pony
from pony_bridge.header_parse import (
    BoundConstant,
    BoundEnumType,
    BoundFunction,
    BoundStruct,
    ParsedHeader,
)


def make_header(**kwargs) -> ParsedHeader:
    return ParsedHeader(
        path=kwargs.get("path", Path("test.h")),
        functions=kwargs.get("functions", []),
        structs=kwargs.get("structs", []),
        constants=kwargs.get("constants", []),
        enums=kwargs.get("enums", []),
        skipped=kwargs.get("skipped", []),
    )


class TestEmitBasics:
    def test_simple_function(self):
        header = make_header(functions=[
            BoundFunction(name="add", return_type="I32",
                          params=[("a", "I32"), ("b", "I32")])
        ])
        source = emit_pony(header, lib_name="test")
        assert 'use "lib:test"' in source
        assert "use @add[I32](a: I32, b: I32)" in source
        assert "primitive LibTest" in source
        assert "fun add(a: I32, b: I32): I32 =>" in source
        assert "@add(a, b)" in source

    def test_void_return(self):
        header = make_header(functions=[
            BoundFunction(name="shutdown", return_type="None", params=[])
        ])
        source = emit_pony(header, lib_name="test")
        assert "use @shutdown[None]()" in source
        assert "fun shutdown() =>" in source

    def test_lib_path(self):
        header = make_header(functions=[
            BoundFunction(name="x", return_type="I32", params=[])
        ])
        source = emit_pony(header, lib_name="foo", lib_path="/opt/foo/lib")
        assert 'use "path:/opt/foo/lib"' in source

    def test_primitive_name_override(self):
        header = make_header(functions=[
            BoundFunction(name="x", return_type="I32", params=[])
        ])
        source = emit_pony(header, lib_name="foo", primitive_name="CustomLib")
        assert "primitive CustomLib" in source


class TestEmitConstants:
    def test_int_constant(self):
        header = make_header(constants=[
            BoundConstant(name="VERSION", value="3", pony_type="I32")
        ])
        source = emit_pony(header, lib_name="test")
        assert "fun version(): I32 => 3" in source

    def test_string_constant(self):
        header = make_header(constants=[
            BoundConstant(name="NAME", value='"hello"', pony_type="String")
        ])
        source = emit_pony(header, lib_name="test")
        assert 'fun name(): String val => "hello"' in source

    def test_enum_values_become_constants(self):
        header = make_header(enums=[
            BoundEnumType(name="color", values=[("RED", 0), ("BLUE", 1)])
        ])
        source = emit_pony(header, lib_name="test")
        assert "fun red(): I32 => 0" in source
        assert "fun blue(): I32 => 1" in source


class TestEmitStructs:
    def test_opaque_struct(self):
        header = make_header(structs=[BoundStruct(name="context", opaque=True)])
        source = emit_pony(header, lib_name="test")
        assert "struct context" in source

    def test_duplicate_structs_are_emitted_once(self):
        header = make_header(structs=[
            BoundStruct(name="Fts5Tokenizer", opaque=True),
            BoundStruct(name="Fts5Tokenizer", opaque=True),
        ])
        source = emit_pony(header, lib_name="test")
        assert source.count("struct Fts5Tokenizer") == 1


class TestEmitSkips:
    def test_pony_keyword_function_skipped(self):
        header = make_header(functions=[
            BoundFunction(name="match", return_type="I32", params=[])
        ])
        source = emit_pony(header, lib_name="test")
        assert "match" in source          # listed in skipped comment
        assert "use @match[" not in source  # not bound

    def test_keyword_param_names_sanitized(self):
        header = make_header(functions=[
            BoundFunction(name="fn", return_type="I32",
                          params=[("this", "I32"), ("var", "I32")])
        ])
        source = emit_pony(header, lib_name="test")
        assert "arg0: I32" in source
        assert "arg1: I32" in source

    def test_uppercase_param_names_are_lowercased(self):
        header = make_header(functions=[
            BoundFunction(name="read", return_type="I32",
                          params=[("N", "I32"), ("P", "Pointer[None] tag")])
        ])
        source = emit_pony(header, lib_name="test")
        assert "use @read[I32](n: I32, p: Pointer[None] tag)" in source
        assert "fun read(n: I32, p: Pointer[None] tag): I32" in source
