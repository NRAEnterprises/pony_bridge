"""Tests for the OpenSSL discovery and raw-binding foundation."""

import json
from pathlib import Path

import pytest

from pony_bridge.emit_pony import emit_pony
from pony_bridge.frontends import FrontendError
from pony_bridge.frontends import openssl
from pony_bridge.header_parse import parse_header
from pony_bridge.manifest import BridgeManifest, HeaderRef, LibraryRef, read_manifest, write_manifest


def make_prefix(tmp_path: Path, *, ssl=True, crypto=True, static=False) -> Path:
    prefix = tmp_path / "openssl"
    include = prefix / "include" / "openssl"
    lib = prefix / "lib"
    include.mkdir(parents=True)
    lib.mkdir(parents=True)
    (include / "ssl.h").write_text("/* ssl */\n") if ssl else None
    (include / "crypto.h").write_text("/* crypto */\n") if crypto else None
    if ssl:
        (lib / ("libssl.a" if static else "libssl.so")).touch()
    if crypto:
        (lib / ("libcrypto.a" if static else "libcrypto.so")).touch()
    return prefix


def test_resolve_explicit_prefix(monkeypatch, tmp_path):
    prefix = make_prefix(tmp_path)
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    target = openssl.resolve(str(prefix))

    assert target.header_path.name == "openssl_facade.h"
    assert target.header_path.is_file()
    assert target.link_name == "ssl"
    assert target.link_names == ["ssl", "crypto"]
    assert target.search_paths == [(prefix / "lib").resolve()]
    assert any("OpenSSL 3.0.13" in note for note in target.notes)


def test_resolve_rejects_missing_crypto_header(monkeypatch, tmp_path):
    prefix = make_prefix(tmp_path, crypto=False)
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    with pytest.raises(FrontendError, match="crypto.h"):
        openssl.resolve(str(prefix))


def test_resolve_rejects_static_only(monkeypatch, tmp_path):
    prefix = make_prefix(tmp_path, static=True)
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    with pytest.raises(FrontendError, match="static-only"):
        openssl.resolve(str(prefix))


def test_resolve_rejects_unsupported_version(monkeypatch, tmp_path):
    prefix = make_prefix(tmp_path)
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "1.1.1")

    with pytest.raises(FrontendError, match="requires OpenSSL 3.x"):
        openssl.resolve(str(prefix))


def test_facade_parses_selected_declarations():
    parsed = parse_header(Path(__file__).parents[1] / "pony_bridge" / "openssl_facade.h")
    names = {function.name for function in parsed.functions}

    assert {"TLS_client_method", "SSL_CTX_new", "SSL_connect", "SSL_read", "SSL_write"} <= names
    assert "SSL_CTX" not in names
    assert not any("callback" in reason.lower() for _, reason in parsed.skipped)


def test_multiple_libraries_are_emitted_and_manifested(tmp_path):
    parsed = parse_header(Path(__file__).parents[1] / "pony_bridge" / "openssl_facade.h")
    source = emit_pony(parsed, "ssl", lib_names=["ssl", "crypto"])
    assert source.count('use "lib:ssl"') == 1
    assert source.count('use "lib:crypto"') == 1

    path = tmp_path / "bridge.json"
    manifest = BridgeManifest(
        name="openssl",
        pony_primitive="LibOpenSSL",
        library=LibraryRef(
            link_name="ssl",
            link_names=["ssl", "crypto"],
            search_paths=["/lib"],
        ),
        header=HeaderRef(name="openssl_facade.h", source_path="/facade.h"),
    )
    write_manifest(path, manifest)
    data = json.loads(path.read_text())
    assert data["library"]["link_names"] == ["ssl", "crypto"]
    assert read_manifest(path).library.link_names == ["ssl", "crypto"]
