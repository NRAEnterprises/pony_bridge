/*
 * Fixed-signature libcurl boundary for pony-bridge.
 *
 * libcurl's variadic configuration and inspection APIs are intentionally not
 * exposed here. The implementation may use them internally, but Pony sees
 * only typed operations with explicit ownership and bounded output.
 */
#ifndef PONY_BRIDGE_CURL_SHIM_H
#define PONY_BRIDGE_CURL_SHIM_H

#ifdef __cplusplus
extern "C" {
#endif

typedef struct PonyCurlRequest PonyCurlRequest;

/* Idempotent process-wide initialization; safe to call from concurrent request
 * constructors. There is intentionally no global cleanup function: libcurl
 * documents global cleanup as process-wide and unsafe to coordinate with
 * concurrent requests. */
int pony_curl_global_init(void);

PonyCurlRequest *pony_curl_new(void);
void pony_curl_free(PonyCurlRequest *request);

int pony_curl_set_url(PonyCurlRequest *request, const char *url);
int pony_curl_set_method(PonyCurlRequest *request, const char *method);
int pony_curl_set_request_body(PonyCurlRequest *request, const unsigned char *body,
                               unsigned long size);
int pony_curl_set_timeout_ms(PonyCurlRequest *request, unsigned long timeout_ms);
int pony_curl_set_connect_timeout_ms(PonyCurlRequest *request, unsigned long timeout_ms);
int pony_curl_set_low_speed(PonyCurlRequest *request, unsigned long bytes_per_second,
                            unsigned long duration_seconds);
int pony_curl_set_ca_file(PonyCurlRequest *request, const char *path);
int pony_curl_set_max_response_bytes(PonyCurlRequest *request, unsigned long limit);

/* Insecure TLS is an explicit opt-in and must be surfaced as such by any
 * higher-level wrapper. The default is peer and hostname verification on. */
int pony_curl_set_insecure_tls(PonyCurlRequest *request, int enabled);

int pony_curl_perform(PonyCurlRequest *request);
long pony_curl_http_status(const PonyCurlRequest *request);
unsigned long pony_curl_response_size(const PonyCurlRequest *request);
int pony_curl_copy_response(const PonyCurlRequest *request, unsigned char *destination,
                            unsigned long capacity);
int pony_curl_response_truncated(const PonyCurlRequest *request);
int pony_curl_copy_error(const PonyCurlRequest *request, unsigned char *destination,
                         unsigned long capacity);

#ifdef __cplusplus
}
#endif

#endif
