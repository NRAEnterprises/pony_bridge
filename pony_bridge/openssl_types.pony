// Types used by the reviewed OpenSSL 3.x Pony wrapper.
// These files are copied into the generated bridges/openssl package next to
// openssl.pony. Raw pointers never leave OpenSSLConnection.

primitive OpenSSLVerify
  fun peer(): I32 => 1
  fun no_callback(): Pointer[None] => Pointer[None]

primitive OpenSSLError
  fun none(): I32 => 0
  fun ssl(): I32 => 1
  fun want_read(): I32 => 2
  fun want_write(): I32 => 3
  fun syscall(): I32 => 5

primitive OpenSSLVerifyResult
  fun ok(): I64 => 0

primitive OpenSSLControl
  // SSL_CTRL_SET_TLSEXT_HOSTNAME from OpenSSL tls1.h.
  fun set_tlsext_host_name(): I32 => 55

primitive TlsReady
primitive TlsWantRead
primitive TlsWantWrite

class val TlsError
  let operation: String val
  let code: I32
  let message: String val

  new val create(operation': String val, code': I32, message': String val) =>
    operation = operation'
    code = code'
    message = message'

class val TlsIoError
  let operation: String val
  let code: I32
  let message: String val

  new val create(operation': String val, code': I32, message': String val) =>
    operation = operation'
    code = code'
    message = message'
