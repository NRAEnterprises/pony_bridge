"""Security regression tests for curl error redaction and TLS verification."""

from __future__ import annotations

import ctypes
import http.server
import shutil
import socketserver
import ssl
import subprocess
import threading
from pathlib import Path

import pytest

from test_curl_integration import _configure_library, curl_shim_library

ROOT = Path(__file__).parents[1]
HARNESS = ROOT / "tests" / "native" / "redact_harness.c"


class _TlsHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
        body = b"secure ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


@pytest.fixture(scope="module")
def tls_certificate(tmp_path_factory):
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("openssl is required for local TLS verification tests")
        return None

    directory = tmp_path_factory.mktemp("curl-tls")
    key = directory / "server.key"
    cert = directory / "server.crt"
    command = [
        openssl,
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(key),
        "-out",
        str(cert),
        "-days",
        "2",
        "-subj",
        "/CN=localhost",
        "-addext",
        "subjectAltName=DNS:localhost",
    ]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        pytest.fail(f"could not create local TLS certificate:\n{result.stderr}")
    return cert, key


def _start_tls_server(cert: Path, key: Path):
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _TlsHandler)
    server.daemon_threads = True
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=cert, keyfile=key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _generate_expired_certificate(openssl: str, directory: Path):
    key = directory / "expired.key"
    request = directory / "expired.csr"
    cert = directory / "expired.crt"
    config = directory / "expired-openssl.cnf"

    def config_path(path: Path) -> str:
        value = str(path).replace("\\", "\\\\").replace('"', '\\"')
        return f'"{value}"'

    command = [
        openssl,
        "req",
        "-new",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        str(key),
        "-out",
        str(request),
        "-subj",
        "/CN=localhost",
    ]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        pytest.fail(f"could not create expired-certificate key request:\n{result.stderr}")

    new_certs = directory / "newcerts"
    new_certs.mkdir()
    (directory / "index.txt").write_text("")
    (directory / "serial").write_text("1000\n")
    config.write_text(
        f"""[ ca ]
default_ca = local_ca
[ local_ca ]
database = {config_path(directory / 'index.txt')}
serial = {config_path(directory / 'serial')}
new_certs_dir = {config_path(new_certs)}
default_md = sha256
policy = policy_any
[ policy_any ]
commonName = supplied
[ v3_req ]
subjectAltName = DNS:localhost
"""
    )
    command = [
        openssl,
        "ca",
        "-selfsign",
        "-batch",
        "-config",
        str(config),
        "-in",
        str(request),
        "-keyfile",
        str(key),
        "-out",
        str(cert),
        "-startdate",
        "20000101000000Z",
        "-enddate",
        "20000102000000Z",
        "-extensions",
        "v3_req",
    ]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        pytest.fail(f"could not create expired certificate:\n{result.stderr}")
    return cert, key


def _copy_error(library, request) -> str:
    error = ctypes.create_string_buffer(512)
    assert library.pony_curl_copy_error(request, error, len(error)) == 0
    return error.value.decode("utf-8", errors="replace")


def _new_tls_request(library, port: int):
    request = library.pony_curl_new()
    assert request
    assert library.pony_curl_set_url(request, f"https://localhost:{port}/".encode()) == 0
    assert library.pony_curl_set_method(request, b"GET") == 0
    return request


def test_curl_error_redacts_credentials_and_query_tokens(curl_shim_library):
    """End-to-end guard: no secret may reach the copied error buffer.

    libcurl does not always echo the request URL, so this test cannot prove the
    sanitizer executed. It is a defense-in-depth check on the real error path;
    test_redaction_harness_replaces_credentials_and_tokens proves the sanitizer
    itself against injected error text.
    """
    library = curl_shim_library
    _configure_library(library)
    assert library.pony_curl_global_init() == 0
    request = library.pony_curl_new()
    assert request
    secret_url = b"http://alice:password@127.0.0.1:1/private?access_token=top-secret"
    try:
        assert library.pony_curl_set_url(request, secret_url) == 0
        assert library.pony_curl_set_method(request, b"GET") == 0
        assert library.pony_curl_perform(request) != 0
        error = _copy_error(library, request)
        assert b"alice:password" not in error.encode()
        assert b"access_token=top-secret" not in error.encode()
        assert secret_url.decode() not in error
    finally:
        library.pony_curl_free(request)


def test_redaction_harness_replaces_credentials_and_tokens(tmp_path):
    compiler = shutil.which("cc")
    if compiler is None:
        compiler = shutil.which("gcc")
    if compiler is None:
        compiler = shutil.which("clang")
    pkg_config = shutil.which("pkg-config")
    if compiler is None:
        pytest.skip("C compiler and pkg-config are required for the redaction harness")
        return
    if pkg_config is None:
        pytest.skip("C compiler and pkg-config are required for the redaction harness")
        return

    cflags = subprocess.run(
        [pkg_config, "--cflags", "libcurl"], text=True, capture_output=True, check=False
    )
    libs = subprocess.run(
        [pkg_config, "--libs", "libcurl"], text=True, capture_output=True, check=False
    )
    if cflags.returncode != 0 or libs.returncode != 0:
        pytest.skip("libcurl development SDK is unavailable for the redaction harness")

    binary = tmp_path / "redact_harness"
    command = [compiler, "-std=c11", "-Wall", "-Wextra"]
    command += cflags.stdout.split()
    command += ["-I", str(ROOT / "pony_bridge"), str(HARNESS), "-o", str(binary)]
    command += libs.stdout.split()
    build = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)
    assert build.returncode == 0, build.stderr

    run = subprocess.run([str(binary)], text=True, capture_output=True, check=False)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "all redaction expectations passed" in run.stdout


def test_tls_default_rejects_untrusted_certificate(curl_shim_library, tls_certificate):
    library = curl_shim_library
    _configure_library(library)
    assert library.pony_curl_global_init() == 0
    server = _start_tls_server(*tls_certificate)
    request = _new_tls_request(library, server.server_address[1])
    try:
        assert library.pony_curl_perform(request) != 0
    finally:
        library.pony_curl_free(request)
        server.shutdown()
        server.server_close()


def test_tls_ca_file_allows_valid_hostname(curl_shim_library, tls_certificate):
    library = curl_shim_library
    _configure_library(library)
    assert library.pony_curl_global_init() == 0
    cert, _key = tls_certificate
    server = _start_tls_server(cert, _key)
    request = _new_tls_request(library, server.server_address[1])
    try:
        assert library.pony_curl_set_ca_file(request, str(cert).encode()) == 0
        assert library.pony_curl_perform(request) == 0
        assert library.pony_curl_http_status(request) == 200
    finally:
        library.pony_curl_free(request)
        server.shutdown()
        server.server_close()


def test_tls_ca_file_still_rejects_wrong_hostname(curl_shim_library, tls_certificate):
    library = curl_shim_library
    _configure_library(library)
    assert library.pony_curl_global_init() == 0
    cert, _key = tls_certificate
    server = _start_tls_server(cert, _key)
    request = library.pony_curl_new()
    assert request
    try:
        url = f"https://127.0.0.1:{server.server_address[1]}/".encode()
        assert library.pony_curl_set_url(request, url) == 0
        assert library.pony_curl_set_method(request, b"GET") == 0
        assert library.pony_curl_set_ca_file(request, str(cert).encode()) == 0
        assert library.pony_curl_perform(request) != 0
    finally:
        library.pony_curl_free(request)
        server.shutdown()
        server.server_close()


def test_tls_insecure_mode_is_explicit_opt_in(curl_shim_library, tls_certificate):
    library = curl_shim_library
    _configure_library(library)
    assert library.pony_curl_global_init() == 0
    server = _start_tls_server(*tls_certificate)
    request = _new_tls_request(library, server.server_address[1])
    try:
        assert library.pony_curl_set_insecure_tls(request, 1) == 0
        assert library.pony_curl_perform(request) == 0
        assert library.pony_curl_http_status(request) == 200
    finally:
        library.pony_curl_free(request)
        server.shutdown()
        server.server_close()


def test_tls_expired_certificate_is_rejected(curl_shim_library, tmp_path):
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("openssl is required for local TLS verification tests")
        return
    cert, key = _generate_expired_certificate(openssl, tmp_path)
    library = curl_shim_library
    _configure_library(library)
    assert library.pony_curl_global_init() == 0
    server = _start_tls_server(cert, key)
    request = _new_tls_request(library, server.server_address[1])
    try:
        assert library.pony_curl_set_ca_file(request, str(cert).encode()) == 0
        assert library.pony_curl_perform(request) != 0
    finally:
        library.pony_curl_free(request)
        server.shutdown()
        server.server_close()
