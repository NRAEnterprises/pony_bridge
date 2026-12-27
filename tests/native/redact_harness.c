/* Deterministic unit harness for pony_curl_redact_error.
 *
 * The shim's runtime error text comes from libcurl, which does not always echo
 * the request URL. Including the implementation here gives the test direct
 * access to the static sanitizer so redaction can be proven rather than
 * inferred from whatever message libcurl happened to produce.
 */
#include <stdio.h>
#include <string.h>

#include "curl_shim.c"

static int failures = 0;

static void expect(int condition, const char *label) {
  if (condition) {
    printf("ok %s\n", label);
  } else {
    printf("FAIL %s\n", label);
    failures++;
  }
}

int main(void) {
  struct PonyCurlRequest request;
  const char *url = "http://alice:password@example.test/private?access_token=top-secret";

  /* Full URL echoed mid-message. */
  memset(&request, 0, sizeof(request));
  request.url = (char *)url;
  strcpy(request.error, "Could not connect to http://alice:password@example.test/private?access_token=top-secret now");
  pony_curl_redact_error(&request);
  expect(strcmp(request.error, "Could not connect to [redacted URL] now") == 0,
         "replaces the whole url with the placeholder");
  expect(strstr(request.error, "password") == NULL, "credential pair removed");
  expect(strstr(request.error, "top-secret") == NULL, "query token removed");
  expect(strstr(request.error, "example.test") == NULL, "host removed with the url");

  /* URL at the end of the message exercises the NUL move. */
  memset(&request, 0, sizeof(request));
  request.url = (char *)url;
  strcpy(request.error, "failed for http://alice:password@example.test/private?access_token=top-secret");
  pony_curl_redact_error(&request);
  expect(strcmp(request.error, "failed for [redacted URL]") == 0,
         "handles a url that terminates the message");

  /* Message that never mentions the URL. */
  memset(&request, 0, sizeof(request));
  request.url = (char *)url;
  strcpy(request.error, "Could not resolve host: example.test");
  pony_curl_redact_error(&request);
  expect(strcmp(request.error, "Could not resolve host: example.test") == 0,
         "leaves unrelated messages untouched");

  /* Missing URL pointer. */
  memset(&request, 0, sizeof(request));
  strcpy(request.error, "plain failure");
  pony_curl_redact_error(&request);
  expect(strcmp(request.error, "plain failure") == 0, "null url is safe");

  /* Empty error buffer. */
  memset(&request, 0, sizeof(request));
  request.url = (char *)url;
  pony_curl_redact_error(&request);
  expect(request.error[0] == 0, "empty error stays empty");

  /* URL shorter than the placeholder is left alone by design. */
  memset(&request, 0, sizeof(request));
  request.url = (char *)"http://a";
  strcpy(request.error, "x http://a y");
  pony_curl_redact_error(&request);
  expect(strcmp(request.error, "x http://a y") == 0,
         "short url is not rewritten");

  /* Every duplicate occurrence must be replaced. */
  memset(&request, 0, sizeof(request));
  request.url = (char *)url;
  strcpy(request.error, "first http://alice:password@example.test/private?access_token=top-secret and second http://alice:password@example.test/private?access_token=top-secret");
  pony_curl_redact_error(&request);
  expect(strcmp(request.error, "first [redacted URL] and second [redacted URL]") == 0,
         "all duplicate occurrences are replaced");
  expect(strstr(request.error, "password") == NULL, "duplicate credentials removed");
  expect(strstr(request.error, "top-secret") == NULL, "duplicate query token removed");

  if (failures != 0) {
    printf("%d expectation(s) failed\n", failures);
    return 1;
  }
  printf("all redaction expectations passed\n");
  return 0;
}
