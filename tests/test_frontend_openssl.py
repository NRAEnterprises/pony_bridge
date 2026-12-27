"""Tests for the OpenSSL discovery and raw-binding foundation."""

import json
import subprocess
from pathlib import Path
from typing import Iterable, cast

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


def _completed(returncode=0, stdout=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


def test_pkg_config_uses_first_working_package_and_parses_flags(monkeypatch, tmp_path):
    include = tmp_path / "include"
    lib = tmp_path / "lib"
    include.mkdir()
    lib.mkdir()
    calls = []

    monkeypatch.setattr(openssl.shutil, "which", lambda name: "/usr/bin/pkg-config")

    def fake_run(command, label):
        calls.append(command)
        package = command[2]
        if command[1] == "--modversion":
            return _completed(0 if package == "libssl" else 1, "3.0.13\n")
        return _completed(0, f"-I{include} -L{lib} -lssl -lcrypto -lz\n")

    monkeypatch.setattr(openssl, "_run", fake_run)
    monkeypatch.setattr(openssl, "_system_dirs", lambda: ([], []))

    result = openssl._pkg_config()

    assert result is not None
    include_dirs, lib_dirs, link_names, method = result
    assert include_dirs == [include.resolve()]
    assert lib_dirs == [lib.resolve()]
    assert link_names == ["ssl", "crypto", "z"]
    assert method == "pkg-config libssl (3.0.13)"
    assert calls[:2] == [
        ["/usr/bin/pkg-config", "--modversion", "openssl"],
        ["/usr/bin/pkg-config", "--modversion", "libssl"],
    ]


def test_pkg_config_falls_back_to_system_dirs_when_flags_are_absent(monkeypatch, tmp_path):
    system_include = tmp_path / "system-include"
    system_lib = tmp_path / "system-lib"
    system_include.mkdir()
    system_lib.mkdir()
    monkeypatch.setattr(openssl.shutil, "which", lambda name: "/usr/bin/pkg-config")
    monkeypatch.setattr(openssl, "_system_dirs", lambda: ([system_include], [system_lib]))

    def fake_run(command, label):
        if command[1] == "--modversion":
            return _completed(0, "3.2.1\n")
        return _completed(0, "\n")

    monkeypatch.setattr(openssl, "_run", fake_run)

    result = openssl._pkg_config()

    assert result is not None
    include_dirs, lib_dirs, link_names, method = result
    assert include_dirs == [system_include.resolve()]
    assert lib_dirs == [system_lib.resolve()]
    assert link_names == []
    assert method == "pkg-config openssl (3.2.1)"


def test_pkg_config_returns_none_when_all_packages_fail(monkeypatch):
    monkeypatch.setattr(openssl.shutil, "which", lambda name: "/usr/bin/pkg-config")
    monkeypatch.setattr(openssl, "_run", lambda command, label: _completed(1))

    assert openssl._pkg_config() is None


def test_pkg_config_returns_none_without_executable(monkeypatch):
    monkeypatch.setattr(openssl.shutil, "which", lambda name: None)

    assert openssl._pkg_config() is None


def test_pkg_config_skips_package_when_flags_probe_fails(monkeypatch):
    monkeypatch.setattr(openssl.shutil, "which", lambda name: "/usr/bin/pkg-config")

    def fake_run(command, label):
        if command[1] == "--modversion":
            return _completed(0, "3.0.13\n")
        return _completed(1)

    monkeypatch.setattr(openssl, "_run", fake_run)

    assert openssl._pkg_config() is None


def test_resolve_prefers_openssl_home_over_root_dir(monkeypatch, tmp_path):
    home = make_prefix(tmp_path / "home")
    root = make_prefix(tmp_path / "root")
    monkeypatch.setenv("OPENSSL_HOME", str(home))
    monkeypatch.setenv("OPENSSL_ROOT_DIR", str(root))
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    target = openssl.resolve()

    assert any(f"OPENSSL_HOME={home.resolve()}" in note for note in target.notes)
    assert target.search_paths == [(home / "lib").resolve()]


def test_resolve_uses_root_dir_when_home_is_invalid(monkeypatch, tmp_path):
    root = make_prefix(tmp_path / "root")
    monkeypatch.setenv("OPENSSL_HOME", str(tmp_path / "missing-home"))
    monkeypatch.setenv("OPENSSL_ROOT_DIR", str(root))
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    target = openssl.resolve()

    assert any(f"OPENSSL_ROOT_DIR={root.resolve()}" in note for note in target.notes)
    assert target.search_paths == [(root / "lib").resolve()]


def test_resolve_falls_back_to_pkg_config_after_invalid_environment(monkeypatch, tmp_path):
    pkg_prefix = make_prefix(tmp_path / "pkg")
    include_dirs, lib_dirs = openssl._prefix_dirs(pkg_prefix)
    monkeypatch.setenv("OPENSSL_HOME", str(tmp_path / "missing-home"))
    monkeypatch.setenv("OPENSSL_ROOT_DIR", str(tmp_path / "missing-root"))
    monkeypatch.setattr(
        openssl,
        "_pkg_config",
        lambda: (include_dirs, lib_dirs, ["ssl", "crypto"], "pkg-config openssl (3.0.13)"),
    )
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    target = openssl.resolve()

    assert any("Discovery: pkg-config openssl (3.0.13)" in note for note in target.notes)
    assert target.search_paths == [(pkg_prefix / "lib").resolve()]


def test_resolve_uses_standard_paths_when_environment_and_pkg_config_fail(monkeypatch, tmp_path):
    prefix = make_prefix(tmp_path / "system")
    include_dirs, lib_dirs = openssl._prefix_dirs(prefix)
    monkeypatch.delenv("OPENSSL_HOME", raising=False)
    monkeypatch.delenv("OPENSSL_ROOT_DIR", raising=False)
    monkeypatch.setattr(openssl, "_pkg_config", lambda: None)
    monkeypatch.setattr(openssl, "_system_dirs", lambda: (include_dirs, lib_dirs))
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    target = openssl.resolve()

    assert any("Discovery: standard system paths" in note for note in target.notes)
    assert target.search_paths == [(prefix / "lib").resolve()]


def test_unique_paths_skips_resolution_errors(tmp_path):
    class BrokenPath:
        def expanduser(self):
            return self

        def resolve(self):
            raise OSError("broken path")

    valid = tmp_path / "valid"
    valid.mkdir()

    paths = cast(Iterable[Path], [BrokenPath(), valid, valid])
    assert openssl._unique_paths(paths) == [valid.resolve()]


@pytest.mark.parametrize("error", [OSError("missing executable"), subprocess.SubprocessError("failed")])
def test_run_wraps_subprocess_errors(monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(openssl.subprocess, "run", fail)

    with pytest.raises(FrontendError, match="could not run probe"):
        openssl._run(["probe"], "probe")


@pytest.mark.parametrize(
    ("machine", "expected"),
    [
        ("aarch64", "aarch64-linux-gnu"),
        ("arm64", "aarch64-linux-gnu"),
        ("x86_64", "x86_64-linux-gnu"),
        ("amd64", "x86_64-linux-gnu"),
        ("riscv64", None),
    ],
)
def test_system_dirs_handles_known_and_unknown_architectures(monkeypatch, machine, expected):
    monkeypatch.setattr(openssl.platform, "machine", lambda: machine)
    monkeypatch.setattr(openssl, "_unique_paths", lambda paths: list(paths))

    include_dirs, lib_dirs = openssl._system_dirs()

    assert include_dirs == [Path("/usr/local/include"), Path("/usr/include")]
    if expected is None:
        assert lib_dirs == [Path("/usr/lib"), Path("/usr/local/lib"), Path("/lib")]
    else:
        assert lib_dirs[:2] == [Path("/usr/lib") / expected, Path("/lib") / expected]
        assert lib_dirs[2:] == [Path("/usr/lib"), Path("/usr/local/lib"), Path("/lib")]


def test_find_shared_skips_unreadable_directory():
    class UnreadableDirectory:
        def iterdir(self):
            raise OSError("permission denied")

    lib_dirs = cast(Iterable[Path], [UnreadableDirectory()])
    assert openssl._find_shared(lib_dirs, "ssl") is None


def test_openssl_version_uses_prefix_executable(monkeypatch, tmp_path):
    executable = tmp_path / "bin" / "openssl"
    executable.parent.mkdir()
    executable.touch()
    monkeypatch.setattr(openssl, "_run", lambda command, label: _completed(0, "OpenSSL 3.2.1\n"))

    assert openssl._openssl_version(tmp_path) == "3.2.1"


def test_openssl_version_uses_path_executable(monkeypatch, tmp_path):
    executable = tmp_path / "openssl"
    executable.touch()
    monkeypatch.setattr(openssl.shutil, "which", lambda name: str(executable))
    monkeypatch.setattr(openssl, "_run", lambda command, label: _completed(0, "OpenSSL 3.0.13\n"))

    assert openssl._openssl_version() == "3.0.13"


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [("OpenSSL 1.1.1\n", "1.1.1"), ("not an OpenSSL version\n", "unknown")],
)
def test_openssl_version_returns_unknown_for_unsupported_or_malformed_output(
    monkeypatch, tmp_path, stdout, expected
):
    executable = tmp_path / "openssl"
    executable.touch()
    monkeypatch.setattr(openssl.shutil, "which", lambda name: str(executable))
    monkeypatch.setattr(openssl, "_run", lambda command, label: _completed(0, stdout))

    assert openssl._openssl_version() == expected


def test_openssl_version_returns_unknown_when_command_fails(monkeypatch, tmp_path):
    executable = tmp_path / "openssl"
    executable.touch()
    monkeypatch.setattr(openssl.shutil, "which", lambda name: str(executable))
    monkeypatch.setattr(openssl, "_run", lambda command, label: _completed(1))

    assert openssl._openssl_version() == "unknown"


def test_openssl_version_returns_unknown_when_probe_raises(monkeypatch, tmp_path):
    executable = tmp_path / "openssl"
    executable.touch()
    monkeypatch.setattr(openssl.shutil, "which", lambda name: str(executable))

    def fail(command, label):
        raise FrontendError("probe failed")

    monkeypatch.setattr(openssl, "_run", fail)

    with pytest.raises(FrontendError, match="probe failed"):
        openssl._openssl_version()


def test_openssl_version_returns_unknown_without_executable(monkeypatch):
    monkeypatch.setattr(openssl.shutil, "which", lambda name: None)

    assert openssl._openssl_version() == "unknown"


def test_openssl_version_skips_missing_prefix_executable(monkeypatch, tmp_path):
    monkeypatch.setattr(openssl.shutil, "which", lambda name: None)

    assert openssl._openssl_version(tmp_path) == "unknown"


def test_resolve_rejects_missing_explicit_prefix(tmp_path):
    with pytest.raises(FrontendError, match="prefix not found"):
        openssl.resolve(str(tmp_path / "missing"))


def test_resolve_rejects_missing_ssl_header(monkeypatch, tmp_path):
    prefix = make_prefix(tmp_path, ssl=False)
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    with pytest.raises(FrontendError, match="ssl.h"):
        openssl.resolve(str(prefix))


def test_resolve_rejects_missing_shared_crypto_library(monkeypatch, tmp_path):
    prefix = make_prefix(tmp_path)
    (prefix / "lib" / "libcrypto.so").unlink()
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    with pytest.raises(FrontendError, match="libcrypto"):
        openssl.resolve(str(prefix))


def test_resolve_rejects_missing_packaged_facade(monkeypatch, tmp_path):
    prefix = make_prefix(tmp_path)
    original_is_file = Path.is_file

    def missing_facade(path):
        if path.name == "openssl_facade.h":
            return False
        return original_is_file(path)

    monkeypatch.setattr(Path, "is_file", missing_facade)
    monkeypatch.setattr(openssl, "_openssl_version", lambda prefix=None: "3.0.13")

    with pytest.raises(FrontendError, match="facade is missing"):
        openssl.resolve(str(prefix))
