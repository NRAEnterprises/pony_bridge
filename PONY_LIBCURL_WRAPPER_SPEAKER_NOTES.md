# Pony LibCurl Wrapper
## Speaker Notes and Delivery Script

**Deck:** Pony LibCurl Wrapper Overview  
**Audience:** Pony bridge maintainers and reviewers  
**Suggested length:** 8–10 minutes

## Opening

Today’s overview covers the Pony libcurl wrapper implemented in pull request #1. The objective is not to expose libcurl directly to Pony. It is to create a narrow, predictable bridge that preserves Pony ownership while providing a useful HTTP client. I’ll cover the implementation layers, the safety boundary, the current validation status, the review findings, and the recommended next steps.

## Slide 1 — Pony LibCurl Wrapper

This project extends Pony’s ecosystem through language and dependency bridges. The libcurl work follows that model: a small native adapter supplies functionality that would be awkward and unsafe to bind wholesale. The design emphasis is deliberate containment. Pony callers should receive a typed request/result API, not a mirror of libcurl’s internal option surface.

**Transition:** Let’s start with the three layers that make that containment possible.

## Slide 2 — Implementation summary

The implementation has three layers.

First, the fixed-signature C shim hides libcurl’s variadic option API and exposes named operations for URLs, methods, timeouts, certificate files, and response limits. Variadic setters remain private to the C implementation.

Second, the binding generator consumes only that small public header. Pony therefore does not see callback types, option constants, or borrowed native pointers.

Third, `CurlRequest` owns one opaque request handle, translates native results into typed Pony values, and makes `close()` idempotent. This separation is the main architectural decision in the pull request: the unsafe and library-specific details stop at the C boundary.

**Transition:** The next slide shows which safety properties are enforced at that boundary rather than left to callers.

## Slide 3 — Safe native boundary

There are four important constraints.

The public surface has no variadic functions. Response data is bounded by a one-megabyte default cap and the transfer aborts when the configured limit is exceeded. TLS peer and hostname verification are enabled during request creation, while insecure mode requires an explicit call. Finally, ownership is deterministic: one request owns one easy handle, `close()` releases it once, and finalization is only a last-resort safety net.

The broader principle is that misuse should be visible in the API and native contract, rather than depending on every Pony caller to remember libcurl’s rules.

**Transition:** With that design in place, here is the current state of pull request #1.

## Slide 4 — Pull request #1 status

The pull request is open from `feat/openssl-tls-wrapper` into `main` with the wrapper implementation and subsequent integration and security hardening. The validation result at this stage is 59 passing tests with no skipped tests. That includes Python-side contract tests, native compilation, Pony package compilation, live local HTTP integration, TLS verification, the deterministic native redaction harness, and the expired-certificate case.

The two live tests target bounded behavior directly. A slow local endpoint must trip the total timeout rather than wait for the server, and an endpoint returning 8192 bytes must stop at a configured 128-byte cap. The native build was verified with libcurl 8.5.0, and the Pony package compiles with ponyc 0.78.2.

**Transition:** The remaining work is mostly about failure paths and security policy.

## Slide 5 — Security and test review findings

The TLS failure matrix now covers an untrusted chain, an expired certificate, a wrong hostname, and a valid certificate supplied through an explicit CA file. The CA-file path preserves hostname verification; it does not turn certificate trust into a hostname trust bypass.

Insecure TLS should remain a clearly visible opt-in. Redirects are currently disabled, which is a safe default. If redirects are enabled later, they need an HTTP/HTTPS scheme allowlist and a maximum count. Error text also needs redaction coverage so credentials and query tokens cannot be copied into application logs.

Error text is now tested with a native harness that proves every duplicate URL occurrence is replaced, in addition to the live libcurl defense-in-depth check. There are additional hardening items: process-wide global initialization should be made idempotent and reviewed for concurrent callers, threaded use should consider `CURLOPT_NOSIGNAL`, and response-size conversions should be checked on 32-bit targets.

**Transition:** The next slide turns those findings into an implementation order.

## Slide 6 — Next steps

The recommended sequence is hardening first, then scope growth.

Step one completes the TLS failure matrix and makes verification behavior part of continuous integration. Step two defines redirect and protocol policy before redirects are enabled. Step three can move `perform` into an isolated worker with cancellation and a bounded join.

Request bodies, streaming, cookies, proxies, authentication, and multi-interface support are useful future capabilities, but they should wait until the ownership and security contracts are stable.

## Closing

The current wrapper is a strong narrow foundation: fixed signatures, bounded output, default TLS verification, and explicit ownership. The immediate priority is to make failure behavior just as deliberate as the success path. Once the TLS, redirect, redaction, and concurrency policies are pinned by tests, the bridge can expand without widening the unsafe native surface.

# Technical Appendix — `pony_curl_redact_error`

The implementation in `pony_bridge/curl_shim.c` is currently:

```c
static void pony_curl_redact_error(PonyCurlRequest *request) {
  char *match;
  char *end;
  size_t replacement_length;

  if (request == NULL || request->url == NULL || request->error[0] == 0) return;
  match = strstr(request->error, request->url);
  if (match == NULL) return;

  replacement_length = strlen("[redacted URL]");
  end = match + strlen(request->url);
  if (replacement_length > (size_t)(end - match)) return;
  memcpy(match, "[redacted URL]", replacement_length);
  memmove(match + replacement_length, end, strlen(end) + 1);
}
```

It is called immediately after `curl_easy_perform()` and before the result is returned:

```c
result = curl_easy_perform(request->easy);
pony_curl_redact_error(request);
if (result != CURLE_OK) return (int)result;
```

### What it does

1. Returns without touching the buffer for a null request, missing URL, or empty error.
2. Searches the fixed libcurl error buffer for the exact URL stored by `pony_curl_set_url`.
3. Replaces the complete URL — including userinfo, path, and query string — with `[redacted URL]`.
4. Uses `memmove` to close the gap and preserve the remainder of the error message.

### Review caveats

The sanitizer is intentionally small, but it is not a complete URL parser. It redacts every exact full-URL match in the error buffer. If libcurl normalizes or reformats the URL before placing it in the error buffer, the exact match may not be found. The runtime test alone can pass when libcurl never echoes the URL, which is why the native harness proves the sanitizer directly.

A stronger follow-up would avoid relying on libcurl’s free-form error text: copy only a controlled `CURLcode`-based message, or implement bounded redaction of URL-like spans and test with an injected/native error-buffer fixture. The current test is still useful as a regression check for the common case and ensures the known credential and query-token strings are absent from the copied error.

# Security Test Review

## Strengths

- The tests use a real compiled shared shim rather than a mock.
- TLS tests use a real local TLS socket and exercise libcurl’s verification path.
- The CA-file success test proves that trust can be explicitly configured.
- The wrong-hostname test proves that `CURLOPT_SSL_VERIFYHOST` remains active after a CA override.
- The insecure-mode test makes the opt-in behavior explicit and checks the resulting HTTP response.
- Every request and server is cleaned up in `finally` blocks.

## Gaps and recommended improvements

- The expired-certificate test now uses an `openssl ca` fixture with explicit `notBefore` and `notAfter` values, so expiry is deterministic rather than dependent on a `-days 0` timing race.
- The redaction test includes a native harness that injects error-buffer text and verifies every duplicate URL is removed; the live libcurl check remains as defense in depth because libcurl does not always echo the URL.
- Add assertions that the redacted message retains a useful non-secret diagnostic and contains `[redacted URL]` when the URL is present.
- Avoid importing private helpers from another test module if the suite will be packaged or run under a different pytest import mode. Move shared build/configuration helpers into `tests/conftest.py` or a small test-support module.
- `ROOT` is used by the native harness build path and should remain.
- Consider asserting that all TLS failures return no successful HTTP response and that the error buffer remains bounded and copyable.
