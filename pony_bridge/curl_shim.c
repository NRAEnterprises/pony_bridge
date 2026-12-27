#include "curl_shim.h"

#include <curl/curl.h>
#include <stdatomic.h>
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define PONY_CURL_DEFAULT_MAX_RESPONSE (1024UL * 1024UL)
#define PONY_CURL_DEFAULT_MAX_REQUEST (1024UL * 1024UL)
#define PONY_CURL_ERROR_SIZE CURL_ERROR_SIZE

static atomic_int pony_curl_global_state;

typedef struct pony_curl_buffer {
  unsigned char *data;
  size_t size;
  size_t capacity;
  size_t limit;
  int truncated;
} PonyCurlBuffer;

struct PonyCurlRequest {
  CURL *easy;
  char *url;
  char *method;
  unsigned char *request_body;
  size_t request_body_size;
  char *ca_file;
  PonyCurlBuffer response;
  char error[PONY_CURL_ERROR_SIZE];
  long http_status;
  unsigned long timeout_ms;
  unsigned long connect_timeout_ms;
  unsigned long low_speed_bytes;
  unsigned long low_speed_seconds;
  int insecure_tls;
};

static int pony_curl_copy_string(char **destination, const char *source) {
  char *copy;
  size_t length;

  if (source == NULL) return 1;
  length = strlen(source);
  copy = (char *)malloc(length + 1);
  if (copy == NULL) return 0;
  memcpy(copy, source, length + 1);
  free(*destination);
  *destination = copy;
  return 1;
}

static int pony_curl_valid_method(const char *method) {
  const unsigned char *cursor = (const unsigned char *)method;
  if (cursor == NULL || *cursor == 0) return 0;
  while (*cursor != 0) {
    unsigned char value = *cursor++;
    if (value < 0x21 || value > 0x7e) return 0;
  }
  return 1;
}

static void pony_curl_buffer_reset(PonyCurlBuffer *buffer) {
  buffer->size = 0;
  buffer->truncated = 0;
  if (buffer->data != NULL) buffer->data[0] = 0;
}

static void pony_curl_redact_error(PonyCurlRequest *request) {
  char *match;
  char *end;
  size_t url_length;
  size_t replacement_length;

  if (request == NULL || request->url == NULL || request->error[0] == 0) return;
  url_length = strlen(request->url);
  replacement_length = strlen("[redacted URL]");
  if (replacement_length > url_length) return;

  match = strstr(request->error, request->url);
  while (match != NULL) {
    end = match + url_length;
    memmove(match + replacement_length, end, strlen(end) + 1);
    memcpy(match, "[redacted URL]", replacement_length);
    match = strstr(match + replacement_length, request->url);
  }
}

static size_t pony_curl_write_callback(char *incoming, size_t size, size_t count,
                                       void *userdata) {
  PonyCurlBuffer *buffer = (PonyCurlBuffer *)userdata;
  size_t incoming_size = size * count;
  size_t available;
  unsigned char *resized;

  if (incoming_size == 0) return 0;
  if (buffer->size >= buffer->limit) {
    buffer->truncated = 1;
    return 0;
  }

  available = buffer->limit - buffer->size;
  if (incoming_size > available) {
    incoming_size = available;
    buffer->truncated = 1;
  }

  if (incoming_size == 0) return 0;
  if (buffer->size > SIZE_MAX - incoming_size - 1) return 0;
  resized = (unsigned char *)realloc(buffer->data, buffer->size + incoming_size + 1);
  if (resized == NULL) return 0;
  buffer->data = resized;
  memcpy(buffer->data + buffer->size, incoming, incoming_size);
  buffer->size += incoming_size;
  buffer->data[buffer->size] = 0;

  /* Returning less than the offered chunk makes libcurl abort the transfer,
   * which is intentional when the configured response limit is exceeded. */
  return (buffer->truncated && incoming_size < size * count) ? 0 : size * count;
}

int pony_curl_global_init(void) {
  int expected = 0;
  int state;
  if (atomic_compare_exchange_strong(&pony_curl_global_state, &expected, 1)) {
    int result = (int)curl_global_init(CURL_GLOBAL_DEFAULT);
    atomic_store(&pony_curl_global_state, result == CURLE_OK ? 2 : -1);
    return result;
  }
  do {
    state = atomic_load(&pony_curl_global_state);
  } while (state == 1);
  return state == 2 ? CURLE_OK : CURLE_FAILED_INIT;
}

PonyCurlRequest *pony_curl_new(void) {
  PonyCurlRequest *request = (PonyCurlRequest *)calloc(1, sizeof(*request));
  if (request == NULL) return NULL;

  request->easy = curl_easy_init();
  request->response.limit = PONY_CURL_DEFAULT_MAX_RESPONSE;
  request->error[0] = 0;
  request->insecure_tls = 0;
  if (request->easy == NULL) {
    free(request);
    return NULL;
  }

  curl_easy_setopt(request->easy, CURLOPT_ERRORBUFFER, request->error);
  curl_easy_setopt(request->easy, CURLOPT_WRITEFUNCTION, pony_curl_write_callback);
  curl_easy_setopt(request->easy, CURLOPT_WRITEDATA, &request->response);
  curl_easy_setopt(request->easy, CURLOPT_FOLLOWLOCATION, 0L);
  curl_easy_setopt(request->easy, CURLOPT_NOSIGNAL, 1L);
  curl_easy_setopt(request->easy, CURLOPT_PROTOCOLS_STR, "http,https");
  curl_easy_setopt(request->easy, CURLOPT_REDIR_PROTOCOLS_STR, "http,https");
  curl_easy_setopt(request->easy, CURLOPT_SSL_VERIFYPEER, 1L);
  curl_easy_setopt(request->easy, CURLOPT_SSL_VERIFYHOST, 2L);
  return request;
}

void pony_curl_free(PonyCurlRequest *request) {
  if (request == NULL) return;
  if (request->easy != NULL) curl_easy_cleanup(request->easy);
  free(request->url);
  free(request->method);
  free(request->request_body);
  free(request->ca_file);
  free(request->response.data);
  free(request);
}

int pony_curl_set_url(PonyCurlRequest *request, const char *url) {
  if (request == NULL || request->easy == NULL || url == NULL) return 1;
  if (!pony_curl_copy_string(&request->url, url)) return 1;
  return (int)curl_easy_setopt(request->easy, CURLOPT_URL, request->url);
}

int pony_curl_set_method(PonyCurlRequest *request, const char *method) {
  if (request == NULL || request->easy == NULL || method == NULL) return 1;
  if (!pony_curl_valid_method(method)) return 1;
  if (!pony_curl_copy_string(&request->method, method)) return 1;
  return (int)curl_easy_setopt(request->easy, CURLOPT_CUSTOMREQUEST, request->method);
}

int pony_curl_set_request_body(PonyCurlRequest *request, const unsigned char *body,
                               unsigned long size) {
  unsigned char *copy = NULL;
  if (request == NULL || request->easy == NULL || size > PONY_CURL_DEFAULT_MAX_REQUEST ||
      size > (unsigned long)LONG_MAX || (size > 0 && body == NULL)) return 1;
  if (size > 0) {
    copy = (unsigned char *)malloc((size_t)size);
    if (copy == NULL) return 1;
    memcpy(copy, body, (size_t)size);
  }
  free(request->request_body);
  request->request_body = copy;
  request->request_body_size = (size_t)size;
  if (curl_easy_setopt(request->easy, CURLOPT_POSTFIELDS, request->request_body) != CURLE_OK)
    return 1;
  return (int)curl_easy_setopt(request->easy, CURLOPT_POSTFIELDSIZE, (long)size);
}

int pony_curl_set_timeout_ms(PonyCurlRequest *request, unsigned long timeout_ms) {
  if (request == NULL || request->easy == NULL) return 1;
  if (timeout_ms > (unsigned long)LONG_MAX) return 1;
  request->timeout_ms = timeout_ms;
  return (int)curl_easy_setopt(request->easy, CURLOPT_TIMEOUT_MS, timeout_ms);
}

int pony_curl_set_connect_timeout_ms(PonyCurlRequest *request, unsigned long timeout_ms) {
  if (request == NULL || request->easy == NULL) return 1;
  if (timeout_ms > (unsigned long)LONG_MAX) return 1;
  request->connect_timeout_ms = timeout_ms;
  return (int)curl_easy_setopt(request->easy, CURLOPT_CONNECTTIMEOUT_MS, timeout_ms);
}

int pony_curl_set_low_speed(PonyCurlRequest *request, unsigned long bytes_per_second,
                            unsigned long duration_seconds) {
  if (request == NULL || request->easy == NULL) return 1;
  if (bytes_per_second > (unsigned long)LONG_MAX ||
      duration_seconds > (unsigned long)LONG_MAX) return 1;
  request->low_speed_bytes = bytes_per_second;
  request->low_speed_seconds = duration_seconds;
  if (curl_easy_setopt(request->easy, CURLOPT_LOW_SPEED_LIMIT, bytes_per_second) != CURLE_OK)
    return 1;
  return (int)curl_easy_setopt(request->easy, CURLOPT_LOW_SPEED_TIME, duration_seconds);
}

int pony_curl_set_ca_file(PonyCurlRequest *request, const char *path) {
  if (request == NULL || request->easy == NULL || path == NULL) return 1;
  if (!pony_curl_copy_string(&request->ca_file, path)) return 1;
  return (int)curl_easy_setopt(request->easy, CURLOPT_CAINFO, request->ca_file);
}

int pony_curl_set_max_response_bytes(PonyCurlRequest *request, unsigned long limit) {
  if (request == NULL || request->easy == NULL || limit == 0) return 1;
  request->response.limit = limit;
  if (request->response.size > limit) {
    request->response.size = limit;
    request->response.truncated = 1;
  }
  return CURLE_OK;
}

int pony_curl_set_insecure_tls(PonyCurlRequest *request, int enabled) {
  if (request == NULL || request->easy == NULL) return 1;
  request->insecure_tls = enabled != 0;
  if (curl_easy_setopt(request->easy, CURLOPT_SSL_VERIFYPEER,
                       request->insecure_tls ? 0L : 1L) != CURLE_OK)
    return 1;
  return (int)curl_easy_setopt(request->easy, CURLOPT_SSL_VERIFYHOST,
                               request->insecure_tls ? 0L : 2L);
}

int pony_curl_perform(PonyCurlRequest *request) {
  CURLcode result;
  if (request == NULL || request->easy == NULL) return CURLE_FAILED_INIT;
  pony_curl_buffer_reset(&request->response);
  request->http_status = 0;
  request->error[0] = 0;
  result = curl_easy_perform(request->easy);
  pony_curl_redact_error(request);
  if (result != CURLE_OK) return (int)result;
  if (curl_easy_getinfo(request->easy, CURLINFO_RESPONSE_CODE, &request->http_status) != CURLE_OK)
    return CURLE_HTTP_RETURNED_ERROR;
  return CURLE_OK;
}

long pony_curl_http_status(const PonyCurlRequest *request) {
  return request == NULL ? 0 : request->http_status;
}

unsigned long pony_curl_response_size(const PonyCurlRequest *request) {
  return request == NULL ? 0 : (unsigned long)request->response.size;
}

int pony_curl_copy_response(const PonyCurlRequest *request, unsigned char *destination,
                            unsigned long capacity) {
  if (request == NULL || request->response.size > (size_t)capacity) return 1;
  if (request->response.size > 0 && destination == NULL) return 1;
  if (request->response.size > 0)
    memcpy(destination, request->response.data, request->response.size);
  return 0;
}

int pony_curl_response_truncated(const PonyCurlRequest *request) {
  return request == NULL ? 0 : request->response.truncated;
}

int pony_curl_copy_error(const PonyCurlRequest *request, unsigned char *destination,
                         unsigned long capacity) {
  const char *source = request == NULL ? "invalid request" : request->error;
  size_t length = strlen(source);
  if (capacity == 0 || length >= (size_t)capacity || destination == NULL) return 1;
  memcpy(destination, source, length + 1);
  return 0;
}
