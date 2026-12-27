// Reviewed OpenSSL 3.x wrapper. Copy this file into the generated openssl
// package beside openssl.pony. It deliberately excludes callbacks, BIOs, and
// actor scheduling; blocking connect/read/write must run in an isolated worker.

class ref _OpenSSLContextState
  var ptr: Pointer[SslCtxSt] tag
  var users: USize = 0
  var closing: Bool = false

  new create(ptr': Pointer[SslCtxSt] tag) =>
    ptr = ptr'

  fun ref acquire(): Bool =>
    if closing or ptr.is_null() then
      false
    else
      users = users + 1
      true
    end

  fun ref release() =>
    if users > 0 then users = users - 1 end
    if closing and (users == 0) then _free() end

  fun ref close() =>
    closing = true
    if users == 0 then _free() end

  fun ref _free() =>
    if not ptr.is_null() then
      LibOpenssl.sSL_CTX_free(ptr)
      ptr = Pointer[SslCtxSt]
    end

  fun _final() =>
    if not ptr.is_null() then LibOpenssl.sSL_CTX_free(ptr) end

primitive _TlsErrorFactory
  fun from_queue(operation: String val, code: I32): TlsError =>
    let queue_code = LibOpenssl.eRR_get_error()
    if queue_code == 0 then
      TlsError(operation, code, "OpenSSL error queue was empty")
    else
      let buffer = recover iso Array[U8].init(0, 256) end
      LibOpenssl.eRR_error_string_n(queue_code, buffer.cpointer(), buffer.size().u64())
      let terminus = try buffer.find(0)? else buffer.size() end
      buffer.trim_in_place(0, terminus)
      let message: String val = String.from_iso_array(consume buffer)
      TlsError(operation, code, message)
    end

  fun io(operation: String val, code: I32): TlsIoError =>
    let tls_error = from_queue(operation, code)
    TlsIoError(tls_error.operation, tls_error.code, tls_error.message)

class OpenSSLContext
  let _state: _OpenSSLContextState

  new create(use_default_trust: Bool = true) ? =>
    let method = LibOpenssl.tLS_client_method()
    if method.is_null() then error end
    let ctx = LibOpenssl.sSL_CTX_new(method)
    if ctx.is_null() then error end

    _state = _OpenSSLContextState(ctx)
    if use_default_trust and (LibOpenssl.sSL_CTX_set_default_verify_paths(ctx) != 1) then
      _state.close()
      error
    end

    // SSL_VERIFY_PEER is 0x01. A null callback retains OpenSSL's default
    // verification callback; verification is never disabled by this wrapper.
    LibOpenssl.sSL_CTX_set_verify(ctx, OpenSSLVerify.peer(), OpenSSLVerify.no_callback())

  fun ref load_verify_locations(file: (String val | None), directory: (String val | None)): (None | TlsError) =>
    if _state.closing or _state.ptr.is_null() then
      return TlsError("SSL_CTX_load_verify_locations", -1, "context is closed")
    end
    let file_ptr = match file
    | let value: String val => value.cstring()
    else Pointer[U8]
    end
    let directory_ptr = match directory
    | let value: String val => value.cstring()
    else Pointer[U8]
    end
    if LibOpenssl.sSL_CTX_load_verify_locations(_state.ptr, file_ptr, directory_ptr) != 1 then
      _TlsErrorFactory.from_queue("SSL_CTX_load_verify_locations", -1)
    else
      None
    end

  fun box is_closed(): Bool => _state.closing or _state.ptr.is_null()

  fun ref close() => _state.close()

  fun ref _acquire(): Bool => _state.acquire()

  fun ref _release() => _state.release()

  fun _pointer(): Pointer[SslCtxSt] tag => _state.ptr

class OpenSSLConnection
  let _context: OpenSSLContext
  var _ssl: Pointer[SslSt] tag
  var _closed: Bool = false
  var _handshaken: Bool = false
  let _fd: I32

  new create(context: OpenSSLContext, fd: I32, hostname: String val) ? =>
    if not context._acquire() then error end
    _context = context
    _fd = fd
    _ssl = LibOpenssl.sSL_new(context._pointer())
    if _ssl.is_null() then
      context._release()
      error
    end

    if LibOpenssl.sSL_set_fd(_ssl, fd) != 1 then
      LibOpenssl.sSL_free(_ssl)
      _ssl = Pointer[SslSt]
      context._release()
      error
    end

    if LibOpenssl.sSL_set1_host(_ssl, hostname.cstring()) != 1 then
      LibOpenssl.sSL_free(_ssl)
      _ssl = Pointer[SslSt]
      context._release()
      error
    end

    // Hostname verification and SNI are separate OpenSSL operations. Send the
    // hostname in the ClientHello before SSL_connect starts the handshake.
    if LibOpenssl.sSL_ctrl(_ssl, OpenSSLControl.set_tlsext_host_name(), 0,
      hostname.cstring()) != 1 then
      LibOpenssl.sSL_free(_ssl)
      _ssl = Pointer[SslSt]
      context._release()
      error
    end

  fun ref connect(): (TlsReady | TlsWantRead | TlsWantWrite | TlsError) =>
    if _closed or _ssl.is_null() then
      return TlsError("SSL_connect", -1, "connection is closed")
    end
    let rc = LibOpenssl.sSL_connect(_ssl)
    if rc == 1 then
      _handshaken = true
      TlsReady
    else
      _handshake_error(rc)
    end

  fun ref _handshake_error(rc: I32): (TlsWantRead | TlsWantWrite | TlsError) =>
    let code = LibOpenssl.sSL_get_error(_ssl, rc)
    if code == OpenSSLError.want_read() then
      TlsWantRead
    elseif code == OpenSSLError.want_write() then
      TlsWantWrite
    else
      _TlsErrorFactory.from_queue("SSL_connect", code)
    end

  fun box certificate_verified(): Bool =>
    if not _handshaken or _closed or _ssl.is_null() then false
    else
      let certificate = LibOpenssl.sSL_get1_peer_certificate(_ssl)
      if certificate.is_null() then
        false
      else
        LibOpenssl.x509_free(certificate)
        LibOpenssl.sSL_get_verify_result(_ssl) == OpenSSLVerifyResult.ok()
      end
    end

  fun box verify_result(): I64 =>
    if _closed or _ssl.is_null() or not _handshaken then -1
    else LibOpenssl.sSL_get_verify_result(_ssl)
    end

  fun ref write(data: ByteSeq): (USize | TlsWantRead | TlsWantWrite | TlsIoError) =>
    if _closed or _ssl.is_null() then
      return TlsIoError("SSL_write", -1, "connection is closed")
    end
    if data.size() > I32.max_value().usize() then
      return TlsIoError("SSL_write", -1, "payload exceeds OpenSSL I32 limit")
    end
    if data.size() == 0 then return 0 end
    let rc = LibOpenssl.sSL_write(_ssl, data.cpointer(), data.size().i32())
    if rc > 0 then
      rc.usize()
    else
      _io_error("SSL_write", rc)
    end

  fun ref read(max_bytes: USize): (Array[U8] val | TlsWantRead | TlsWantWrite | TlsIoError) =>
    if _closed or _ssl.is_null() then
      return TlsIoError("SSL_read", -1, "connection is closed")
    end
    if (max_bytes == 0) or (max_bytes > I32.max_value().usize()) then
      return TlsIoError("SSL_read", -1, "read size must fit in a positive I32")
    end
    let buffer = recover iso Array[U8].init(0, max_bytes) end
    let rc = LibOpenssl.sSL_read(_ssl, buffer.cpointer(), max_bytes.i32())
    if rc > 0 then
      buffer.trim_in_place(0, rc.usize())
      consume buffer
    else
      _io_error("SSL_read", rc)
    end

  fun ref _io_error(operation: String val, rc: I32): (TlsWantRead | TlsWantWrite | TlsIoError) =>
    let code = LibOpenssl.sSL_get_error(_ssl, rc)
    if code == OpenSSLError.want_read() then
      TlsWantRead
    elseif code == OpenSSLError.want_write() then
      TlsWantWrite
    else
      _TlsErrorFactory.io(operation, code)
    end

  fun ref shutdown(): (Bool | TlsError) =>
    if _closed or _ssl.is_null() then
      return true
    end
    let rc = LibOpenssl.sSL_shutdown(_ssl)
    if rc >= 0 then true else _TlsErrorFactory.from_queue("SSL_shutdown", rc) end

  fun ref close() =>
    if not _closed then
      _closed = true
      if not _ssl.is_null() then
        LibOpenssl.sSL_free(_ssl)
        _ssl = Pointer[SslSt]
      end
      _context._release()
    end

  fun box is_closed(): Bool => _closed or _ssl.is_null()

  fun _final() =>
    if not _ssl.is_null() then
      LibOpenssl.sSL_free(_ssl)
      _ssl = Pointer[SslSt]
      _context._release()
    end
