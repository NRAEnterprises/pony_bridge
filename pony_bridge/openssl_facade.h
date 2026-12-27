/*
 * Reviewed OpenSSL 3.x facade for pony-bridge's raw FFI milestone.
 *
 * This intentionally avoids the full OpenSSL header graph, callbacks, BIOs,
 * provider internals, and deprecated compatibility APIs. Ownership and
 * verification policy belong to the reviewed Pony wrapper milestone.
 */
#ifndef PONY_BRIDGE_OPENSSL_FACADE_H
#define PONY_BRIDGE_OPENSSL_FACADE_H

#ifdef __cplusplus
extern "C" {
#endif

typedef struct ssl_ctx_st SSL_CTX;
typedef struct ssl_method_st SSL_METHOD;
typedef struct ssl_st SSL;
typedef struct x509_st X509;

const SSL_METHOD *TLS_client_method(void);
SSL_CTX *SSL_CTX_new(const SSL_METHOD *method);
void SSL_CTX_free(SSL_CTX *ctx);
SSL *SSL_new(SSL_CTX *ctx);
void SSL_free(SSL *ssl);
int SSL_set_fd(SSL *ssl, int fd);
/* SSL_set_tlsext_host_name is an OpenSSL macro over SSL_ctrl, so expose the
 * stable underlying function and pass SSL_CTRL_SET_TLSEXT_HOSTNAME (55) from
 * the Pony wrapper. */
long SSL_ctrl(SSL *ssl, int command, long larg, void *parg);
int SSL_connect(SSL *ssl);
int SSL_read(SSL *ssl, unsigned char *buffer, int length);
int SSL_write(SSL *ssl, const unsigned char *buffer, int length);
int SSL_shutdown(SSL *ssl);
int SSL_get_error(const SSL *ssl, int return_code);
int SSL_CTX_set_default_verify_paths(SSL_CTX *ctx);
int SSL_CTX_load_verify_locations(SSL_CTX *ctx, const char *file, const char *directory);
void SSL_CTX_set_verify(SSL_CTX *ctx, int mode, void *callback);
int SSL_set1_host(SSL *ssl, const char *hostname);
long SSL_get_verify_result(const SSL *ssl);
X509 *SSL_get1_peer_certificate(const SSL *ssl);
void X509_free(X509 *certificate);
unsigned long ERR_get_error(void);
void ERR_error_string_n(unsigned long err, char *buffer, unsigned long length);

#ifdef __cplusplus
}
#endif

#endif
