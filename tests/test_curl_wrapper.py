"""Static contract guards for the Pony libcurl ownership wrapper."""

from pathlib import Path

from pony_bridge.header_parse import parse_header


ROOT = Path(__file__).parents[1]
HEADER = (ROOT / "pony_bridge" / "curl_shim.h").read_text()
TYPES = (ROOT / "pony_bridge" / "curl_types.pony").read_text()
WRAPPER = (ROOT / "pony_bridge" / "curl_http.pony").read_text()


def test_shim_parses_to_a_pony_compatible_opaque_request_type():
    parsed = parse_header(ROOT / "pony_bridge" / "curl_shim.h")
    assert "PonyCurlRequest" in {struct.name for struct in parsed.structs}
    assert {"pony_curl_new", "pony_curl_perform", "pony_curl_free"} <= {
        function.name for function in parsed.functions
    }
    assert not parsed.skipped


def test_wrapper_owns_one_native_request_and_closes_idempotently():
    assert "var _request: Pointer[PonyCurlRequest] tag" in WRAPPER
    assert "LibCurl.pony_curl_new()" in WRAPPER
    assert "LibCurl.pony_curl_free(_request)" in WRAPPER
    assert "if not _closed then" in WRAPPER
    assert "fun _final()" in WRAPPER


def test_wrapper_enforces_limits_and_copies_response_bytes():
    assert "pony_curl_response_data" not in HEADER
    assert "pony_curl_error" not in HEADER
    assert "pony_curl_set_max_response_bytes" in WRAPPER
    assert "pony_curl_response_truncated" in WRAPPER
    assert "CurlResponseLimitError" in WRAPPER
    assert "pony_curl_copy_response" in WRAPPER
    assert "body.cpointer()" in WRAPPER
    assert "Array[U8] val" in TYPES


def test_wrapper_exposes_typed_native_errors_and_explicit_insecure_mode():
    assert "CurlError" in TYPES
    assert "CurlPerformResult" in TYPES
    assert "set_insecure_tls" in WRAPPER
    assert "pony_curl_copy_error" in WRAPPER
    assert "isolated worker" in WRAPPER
