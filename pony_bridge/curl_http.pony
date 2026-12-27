// Pony ownership wrapper for the reviewed fixed-signature libcurl shim.
//
// The generated raw package must expose primitive LibCurl from curl_shim.h.
// Blocking perform must run in an isolated worker; this class does not add
// scheduler or cancellation integration.

class ref CurlRequest
  var _request: Pointer[PonyCurlRequest] tag
  var _closed: Bool = false
  var _max_response: U64

  new create(max_response_bytes: U64 = 1048576) ? =>
    if max_response_bytes == 0 then error end
    if LibCurl.pony_curl_global_init() != 0 then error end

    let native = LibCurl.pony_curl_new()
    if native.is_null() then error end
    _request = native
    _max_response = max_response_bytes

    if LibCurl.pony_curl_set_max_response_bytes(_request, max_response_bytes) != 0 then
      LibCurl.pony_curl_free(_request)
      _request = Pointer[PonyCurlRequest]
      error
    end

  fun ref set_url(url: String val): (None | CurlError) =>
    _set_string("pony_curl_set_url", LibCurl.pony_curl_set_url(_request, url.cstring()))

  fun ref set_method(method: String val): (None | CurlError) =>
    _set_string("pony_curl_set_method", LibCurl.pony_curl_set_method(_request, method.cstring()))

  fun ref set_request_body(body: ByteSeq): (None | CurlError) =>
    _set_result("pony_curl_set_request_body",
      LibCurl.pony_curl_set_request_body(_request, body.cpointer(), body.size().u64()))

  fun ref set_timeout_ms(timeout_ms: U64): (None | CurlError) =>
    _set_result("pony_curl_set_timeout_ms", LibCurl.pony_curl_set_timeout_ms(_request, timeout_ms))

  fun ref set_connect_timeout_ms(timeout_ms: U64): (None | CurlError) =>
    _set_result("pony_curl_set_connect_timeout_ms", LibCurl.pony_curl_set_connect_timeout_ms(_request, timeout_ms))

  fun ref set_low_speed(bytes_per_second: U64, duration_seconds: U64): (None | CurlError) =>
    _set_result("pony_curl_set_low_speed", LibCurl.pony_curl_set_low_speed(_request, bytes_per_second, duration_seconds))

  fun ref set_ca_file(path: String val): (None | CurlError) =>
    _set_string("pony_curl_set_ca_file", LibCurl.pony_curl_set_ca_file(_request, path.cstring()))

  fun ref set_insecure_tls(enabled: Bool): (None | CurlError) =>
    _set_result("pony_curl_set_insecure_tls", LibCurl.pony_curl_set_insecure_tls(_request, if enabled then 1 else 0 end))

  fun ref perform(): CurlPerformResult =>
    if _closed or _request.is_null() then
      return CurlError("pony_curl_perform", -1, "request is closed")
    end

    let code = LibCurl.pony_curl_perform(_request)
    if LibCurl.pony_curl_response_truncated(_request) != 0 then
      return CurlResponseLimitError(_max_response)
    end
    if code != 0 then
      return _native_error("pony_curl_perform", code)
    end

    let size = LibCurl.pony_curl_response_size(_request)
    let body = recover iso Array[U8].init(0, size.usize()) end
    if LibCurl.pony_curl_copy_response(_request, body.cpointer(), size) != 0 then
      return CurlError("pony_curl_copy_response", -1, "response copy failed")
    end
    CurlResponse(LibCurl.pony_curl_http_status(_request), consume body)

  fun ref close() =>
    if not _closed then
      _closed = true
      if not _request.is_null() then
        LibCurl.pony_curl_free(_request)
        _request = Pointer[PonyCurlRequest]
      end
    end

  fun box is_closed(): Bool => _closed or _request.is_null()

  fun _set_string(operation: String val, code: I32): (None | CurlError) =>
    _set_result(operation, code)

  fun _set_result(operation: String val, code: I32): (None | CurlError) =>
    if _closed or _request.is_null() then
      CurlError(operation, -1, "request is closed")
    elseif code == 0 then
      None
    else
      _native_error(operation, code)
    end

  fun _native_error(operation: String val, code: I32): CurlError =>
    let buffer = recover iso Array[U8].init(0, 256) end
    let message =
      if LibCurl.pony_curl_copy_error(_request, buffer.cpointer(), buffer.size().u64()) == 0 then
        let terminus = try buffer.find(0)? else buffer.size() end
        buffer.trim_in_place(0, terminus)
        String.from_iso_array(consume buffer)
      else
        "libcurl error message unavailable"
      end
    CurlError(operation, code, message)

  fun _final() =>
    if not _request.is_null() then LibCurl.pony_curl_free(_request) end
