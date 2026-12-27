"""Conditional generated-package compilation tests for the Pony compiler gate."""

from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

from pony_bridge.cli import main


ROOT = Path(__file__).parents[1]
CURL_HEADER = ROOT / "pony_bridge" / "curl_shim.h"
CURL_SOURCE = ROOT / "pony_bridge" / "curl_shim.c"
OPENSSL_TYPES = ROOT / "pony_bridge" / "openssl_types.pony"
OPENSSL_TLS = ROOT / "pony_bridge" / "openssl_tls.pony"


def _required_tool(name: str, reason: str) -> str:
    tool = shutil.which(name)
    if tool is None:
        pytest.skip(reason)
    return tool


def _pkg_config(package: str, flag: str) -> list[str]:
    pkg_config = _required_tool(
        "pkg-config", "pkg-config is required for the ponyc integration gate"
    )
    result = subprocess.run(
        [pkg_config, flag, package],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"{package} development metadata is unavailable")
    return shlex.split(result.stdout)


def _compile_with_ponyc(ponyc: str, project: Path, output: Path) -> None:
    result = subprocess.run(
        [ponyc, "-o", str(output), str(project)],
        cwd=project,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _write_main(project: Path, package_name: str, body: str) -> None:
    (project / "main.pony").write_text(
        f'use "bridges/{package_name}"\n\nactor Main\n  new create(env: Env) =>\n{body}\n',
        encoding="utf-8",
    )


def test_generated_openssl_and_curl_packages_compile_with_ponyc(tmp_path: Path) -> None:
    """Compile raw bindings and wrapper support in a clean temporary project.

    The test skips with an actionable reason when ponyc or a native SDK is not
    installed. CI should provision ponyc to turn this conditional gate into a
    required integration check.
    """
    ponyc = _required_tool(
        "ponyc", "ponyc is required for the generated-package integration gate"
    )
    compiler = _required_tool(
        "cc", "cc is required to build the libcurl shim for the ponyc gate"
    )
    curl_cflags = _pkg_config("libcurl", "--cflags")
    curl_libs = _pkg_config("libcurl", "--libs")

    curl_native = tmp_path / "curl-native"
    curl_native.mkdir()
    curl_library = curl_native / "libcurl_shim.so"
    build = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-shared",
            "-fPIC",
            *curl_cflags,
            str(CURL_SOURCE),
            "-o",
            str(curl_library),
            *curl_libs,
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert build.returncode == 0, build.stdout + build.stderr

    project = tmp_path / "project"
    project.mkdir()
    assert (
        main(
            [
                "add",
                "curl_shim",
                "--header",
                str(CURL_HEADER),
                "--lib-path",
                str(curl_native),
                "--project-root",
                str(project),
            ]
        )
        == 0
    )
    _write_main(
        project,
        "curl_shim",
        "    let _ = LibCurl_shim.pony_curl_global_init()",
    )
    _compile_with_ponyc(ponyc, project, tmp_path / "curl-bin")

    openssl_project = tmp_path / "openssl-project"
    openssl_project.mkdir()
    assert (
        main(
            [
                "add",
                "openssl",
                "--frontend",
                "openssl",
                "--project-root",
                str(openssl_project),
            ]
        )
        == 0
    )
    openssl_bridge = openssl_project / "bridges" / "openssl"
    shutil.copy2(OPENSSL_TYPES, openssl_bridge / OPENSSL_TYPES.name)
    shutil.copy2(OPENSSL_TLS, openssl_bridge / OPENSSL_TLS.name)
    _write_main(
        openssl_project,
        "openssl",
        "    try\n      let context = OpenSSLContext()?\n      context.close()\n    end",
    )
    _compile_with_ponyc(ponyc, openssl_project, tmp_path / "openssl-bin")
