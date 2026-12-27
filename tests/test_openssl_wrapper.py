"""Static review guards for the reviewed OpenSSL Pony wrapper."""

from pathlib import Path


ROOT = Path(__file__).parents[1]
WRAPPER = (ROOT / "pony_bridge" / "openssl_tls.pony").read_text()
TYPES = (ROOT / "pony_bridge" / "openssl_types.pony").read_text()
FACADE = (ROOT / "pony_bridge" / "openssl_facade.h").read_text()


def test_context_and_connection_have_explicit_release_paths():
    assert "fun ref close()" in WRAPPER
    assert "sSL_free(_ssl)" in WRAPPER
    assert "sSL_CTX_free(ptr)" in WRAPPER
    assert "_context._release()" in WRAPPER
    assert "_ssl = Pointer[SslSt]" in WRAPPER


def test_verification_is_enabled_and_hostname_is_configured():
    assert "OpenSSLVerify.peer()" in WRAPPER
    assert "sSL_CTX_set_verify" in WRAPPER
    assert "sSL_set1_host" in WRAPPER
    assert "sSL_ctrl" in WRAPPER
    assert "set_tlsext_host_name" in WRAPPER
    assert "certificate_verified" in WRAPPER
    assert "sSL_get_verify_result" in WRAPPER


def test_handshake_exposes_retry_states_and_captures_errors():
    assert "TlsWantRead" in WRAPPER
    assert "TlsWantWrite" in WRAPPER
    assert "sSL_get_error" in WRAPPER
    assert "eRR_get_error" in WRAPPER
    assert "eRR_error_string_n" in WRAPPER


def test_scope_excludes_callbacks_and_custom_bios():
    assert "custom_bio" not in WRAPPER
    assert "SSL_CTX_set_verify" in FACADE
    assert "void *callback" in FACADE
    assert "TlsError" in TYPES


def test_io_and_finalization_do_not_hide_failure_or_leak_context_users():
    assert "if data.size() == 0 then return 0 end" in WRAPPER
    assert "if rc > 0 then" in WRAPPER
    assert "fun _final()" in WRAPPER
    assert "_context._release()" in WRAPPER[WRAPPER.index("fun _final()"):]


def test_trust_mode_and_verification_result_are_explicit():
    assert "use_default_trust: Bool = true" in WRAPPER
    assert "use_default_trust and" in WRAPPER
    assert "or not _handshaken" in WRAPPER
