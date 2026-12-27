"""Live local-server tests for timeout and response-limit shim behavior."""

from __future__ import annotations

import ctypes
import http.server
import shutil
import socketserver
import subprocess
import threading
import time
from pathlib import Path

import pytest


ROOT = Path(__file__).parents[1]
SOURCE = ROOT / "pony_bridge" / "curl_shim.c"


class _IntegrationHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path == "/slow":
            time.sleep(0.5)
            body = b"slow response"
        elif self.path == "/large":
            body = b"x" * 8192
        else:
            body = b"ok"

        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


@pytest.fixture(scope="module")
def curl_shim_library(tmp_path_factory):
    compiler = shutil.which("cc")
    if compiler is None:
        compiler = shutil.which("gcc")
    if compiler is None:
        compiler = shutil.which("clang")
    pkg_config = shutil.which("pkg-config")
    if compiler is None:
        pytest.skip("C compiler and pkg-config are required for live libcurl integration")
        return None
    if pkg_config is None:
        pytest.skip("C compiler and pkg-config are required for live libcurl integration")
        return None

    cflags = subprocess.run(
        [pkg_config, "--cflags", "libcurl"],
        text=True,
        capture_output=True,
        check=False,
    )
    libs = subprocess.run(
        [pkg_config, "--libs", "libcurl"],
        text=True,
        capture_output=True,
        check=False,
    )
    if cflags.returncode != 0 or libs.returncode != 0:
        pytest.skip("libcurl development SDK is unavailable for live integration")

    output = tmp_path_factory.mktemp("curl-shim") / "libcurl_shim.so"
    command = [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC"]
    command += cflags.stdout.split()
    command += [str(SOURCE), "-o", str(output)]
    command += libs.stdout.split()
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        pytest.fail(f"libcurl shim shared build failed:\n{result.stderr}")
    return ctypes.CDLL(str(output))


def _configure_library(library):
    library.pony_curl_global_init.argtypes = []
    library.pony_curl_global_init.restype = ctypes.c_int
    library.pony_curl_new.argtypes = []
    library.pony_curl_new.restype = ctypes.c_void_p
    library.pony_curl_free.argtypes = [ctypes.c_void_p]
    library.pony_curl_free.restype = None
    library.pony_curl_set_url.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    library.pony_curl_set_url.restype = ctypes.c_int
    library.pony_curl_set_method.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    library.pony_curl_set_method.restype = ctypes.c_int
    library.pony_curl_set_timeout_ms.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    library.pony_curl_set_timeout_ms.restype = ctypes.c_int
    library.pony_curl_set_connect_timeout_ms.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    library.pony_curl_set_connect_timeout_ms.restype = ctypes.c_int
    library.pony_curl_set_low_speed.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
    ]
    library.pony_curl_set_low_speed.restype = ctypes.c_int
    library.pony_curl_set_ca_file.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    library.pony_curl_set_ca_file.restype = ctypes.c_int
    library.pony_curl_set_max_response_bytes.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    library.pony_curl_set_max_response_bytes.restype = ctypes.c_int
    library.pony_curl_set_insecure_tls.argtypes = [ctypes.c_void_p, ctypes.c_int]
    library.pony_curl_set_insecure_tls.restype = ctypes.c_int
    library.pony_curl_perform.argtypes = [ctypes.c_void_p]
    library.pony_curl_perform.restype = ctypes.c_int
    library.pony_curl_http_status.argtypes = [ctypes.c_void_p]
    library.pony_curl_http_status.restype = ctypes.c_long
    library.pony_curl_response_size.argtypes = [ctypes.c_void_p]
    library.pony_curl_response_size.restype = ctypes.c_ulong
    library.pony_curl_copy_response.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_ulong,
    ]
    library.pony_curl_copy_response.restype = ctypes.c_int
    library.pony_curl_response_truncated.argtypes = [ctypes.c_void_p]
    library.pony_curl_response_truncated.restype = ctypes.c_int
    library.pony_curl_copy_error.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_ulong,
    ]
    library.pony_curl_copy_error.restype = ctypes.c_int


def _start_server():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _IntegrationHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_live_timeout_aborts_slow_local_request(curl_shim_library):
    library = curl_shim_library
    _configure_library(library)
    assert library.pony_curl_global_init() == 0
    server = _start_server()
    request = library.pony_curl_new()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/slow".encode()
        assert request
        assert library.pony_curl_set_url(request, url) == 0
        assert library.pony_curl_set_method(request, b"GET") == 0
        assert library.pony_curl_set_timeout_ms(request, 100) == 0
        started = time.monotonic()
        result = library.pony_curl_perform(request)
        elapsed = time.monotonic() - started
        assert result != 0
        assert elapsed < 0.45
    finally:
        library.pony_curl_free(request)
        server.shutdown()
        server.server_close()


def test_live_response_limit_aborts_large_local_response(curl_shim_library):
    library = curl_shim_library
    _configure_library(library)
    assert library.pony_curl_global_init() == 0
    server = _start_server()
    request = library.pony_curl_new()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/large".encode()
        assert request
        assert library.pony_curl_set_url(request, url) == 0
        assert library.pony_curl_set_method(request, b"GET") == 0
        assert library.pony_curl_set_max_response_bytes(request, 128) == 0
        result = library.pony_curl_perform(request)
        assert result != 0
        assert library.pony_curl_response_truncated(request) == 1
        assert library.pony_curl_response_size(request) <= 128
    finally:
        library.pony_curl_free(request)
        server.shutdown()
        server.server_close()
