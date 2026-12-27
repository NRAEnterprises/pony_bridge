"""Review guards for the fixed-signature libcurl shim boundary."""

import shutil
import shlex
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).parents[1]
HEADER = ROOT / "pony_bridge" / "curl_shim.h"
SOURCE = ROOT / "pony_bridge" / "curl_shim.c"


def test_public_header_exposes_only_fixed_signature_operations():
    header = HEADER.read_text()
    assert "..." not in header
    assert "curl_easy_setopt" not in header
    assert "curl_easy_getinfo" not in header
    assert "CURLOPT_" not in header
    assert "PonyCurlRequest" in header
    assert "pony_curl_set_max_response_bytes" in header
    assert "pony_curl_copy_response" in header
    assert "pony_curl_copy_error" in header
    assert "pony_curl_set_insecure_tls" in header
    assert "pony_curl_set_request_body" in header


def test_shim_enforces_bounded_output_and_safe_tls_defaults():
    source = SOURCE.read_text()
    assert "CURLOPT_WRITEFUNCTION" in source
    assert "pony_curl_write_callback" in source
    assert "buffer->limit" in source
    assert "buffer->truncated = 1" in source
    assert "CURLOPT_SSL_VERIFYPEER, 1L" in source
    assert "CURLOPT_SSL_VERIFYHOST, 2L" in source
    assert "CURLOPT_NOSIGNAL" in source
    assert "CURLOPT_PROTOCOLS_STR" in source
    assert "CURLOPT_REDIR_PROTOCOLS_STR" in source
    assert '"http,https"' in source
    assert "pony_curl_valid_method" in source
    assert "PONY_CURL_DEFAULT_MAX_REQUEST" in source
    assert "CURLOPT_POSTFIELDSIZE" in source
    assert "CURLOPT_SSL_VERIFYPEER,\n                       request->insecure_tls ? 0L : 1L" in source
    assert "timeout_ms > (unsigned long)LONG_MAX" in source
    assert "bytes_per_second > (unsigned long)LONG_MAX" in source
    assert "pony_curl_copy_response" in source
    assert "pony_curl_copy_error" in source
    assert "length >= (size_t)capacity" in source
    assert "curl_easy_cleanup(request->easy)" in source
    assert "free(request->response.data)" in source


def test_shim_source_has_no_public_variadic_declaration():
    source = SOURCE.read_text()
    assert "..." not in source
    # Variadic libcurl calls are permitted only inside this implementation;
    # none can cross the header boundary checked above.
    assert source.count("curl_easy_setopt(") >= 1


def test_global_init_is_serialized_and_idempotent():
    source = SOURCE.read_text()
    assert "atomic_compare_exchange_strong" in source
    assert "atomic_store(&pony_curl_global_state" in source


def test_perform_invokes_error_redaction_after_the_transfer():
    """libcurl does not always echo the request URL, so the end-to-end test
    cannot prove the sanitizer ran. Guard the call site statically."""
    source = SOURCE.read_text()
    perform = source.index("int pony_curl_perform(")
    body = source[perform : source.index("\n}\n", perform)]
    assert "pony_curl_redact_error(request);" in body
    assert body.index("curl_easy_perform(request->easy);") < body.index(
        "pony_curl_redact_error(request);"
    )


def test_c_shim_compiles_when_libcurl_sdk_is_installed():
    compiler = shutil.which("cc")
    if compiler is None:
        compiler = shutil.which("gcc")
    if compiler is None:
        compiler = shutil.which("clang")
    if compiler is None:
        pytest.skip("no C compiler available for libcurl shim compilation")
        return

    pkg_config = shutil.which("pkg-config")
    cflags: list[str] = []
    if pkg_config is not None:
        probe = subprocess.run(
            [pkg_config, "--cflags", "libcurl"],
            text=True,
            capture_output=True,
            check=False,
        )
        if probe.returncode == 0:
            cflags = shlex.split(probe.stdout)

    if not cflags and not Path("/usr/include/curl/curl.h").exists():
        pytest.skip("libcurl development headers are unavailable (install libcurl dev SDK)")

    result = subprocess.run(
        [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-fsyntax-only", *cflags, str(SOURCE)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
