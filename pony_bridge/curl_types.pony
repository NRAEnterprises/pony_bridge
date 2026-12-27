// Typed results for the fixed-signature libcurl request wrapper.
// Copy this file into the generated bridges/curl package beside curl_shim.pony.

class val CurlError
  let operation: String val
  let code: I32
  let message: String val

  new val create(operation': String val, code': I32, message': String val) =>
    operation = operation'
    code = code'
    message = message'

class val CurlResponseLimitError
  let limit: U64
  let message: String val

  new val create(limit': U64) =>
    limit = limit'
    message = "libcurl response exceeded configured limit of " + limit.string() + " bytes"

class val CurlResponse
  let status: I64
  let body: Array[U8] val

  new val create(status': I64, body': Array[U8] val) =>
    status = status'
    body = body'

type CurlPerformResult is (CurlResponse | CurlError | CurlResponseLimitError)
