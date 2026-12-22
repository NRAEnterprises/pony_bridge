# Expand OpenSSL frontend coverage and resolve Pyright errors

## Summary

This pull request expands test coverage for the OpenSSL discovery frontend, hardens the expired-certificate TLS fixture, and resolves the remaining repository-wide Pyright errors.

The changes keep the existing bridge behavior intact while improving confidence in OpenSSL discovery, TLS test reliability, and static type checking.

## What changed

### OpenSSL frontend coverage

The OpenSSL frontend now has mocked tests for its discovery and defensive paths, including:

- `pkg-config` package fallback across OpenSSL package names.
- Parsing of `pkg-config` include, library, and link flags.
- `OPENSSL_HOME` and `OPENSSL_ROOT_DIR` precedence.
- Explicit installation-prefix discovery.
- Standard system-path fallback.
- Linux multiarch library paths.
- Missing or invalid OpenSSL prefixes.
- Filesystem resolution and directory-iteration failures.
- `pkg-config` command failures and unsuccessful flag probes.
- OpenSSL executable lookup and version probing.
- Unsupported or undetectable OpenSSL versions.
- Missing `ssl.h` and `crypto.h` headers.
- Missing shared `libssl` and `libcrypto` libraries.
- Static-only library rejection.
- Missing packaged facade and resolver error paths.

OpenSSL frontend coverage now reaches 100% for both statements and branches:

- 147 statements covered.
- 66 branches covered.
- 0 missed statements.
- 0 partial branches.

### TLS fixture reliability

The expired-certificate fixture now quotes filesystem paths written into the OpenSSL CA configuration. This prevents configuration parsing failures when pytest creates temporary directories containing spaces or other parsing-sensitive characters.

### Static typing fixes

The branch also resolves the repository-wide Pyright findings:

- The dynamic frontend loader now declares that it returns a resolver producing `ResolvedTarget` instances.
- The OpenSSL `pkg-config` tuple uses `Path` consistently for include and library search paths.
- The Python frontend explicitly checks that both the selected library path and library filename are available before deriving the linker name.
- The header parser isolates incomplete libclang enum stubs behind narrow compatibility aliases. The runtime enum API remains unchanged, while the rest of the parser stays statically typed.
- Test doubles and HTTP handler overrides use signatures accepted by Pyright.

## Why this change is needed

OpenSSL discovery contains several environment-dependent and failure-prone paths. The new tests exercise those paths without requiring every host configuration to be present in the test environment.

The fixture correction makes TLS security tests deterministic across temporary-directory layouts. The typing fixes make the frontend and parser contracts explicit and prevent regressions in CLI-to-frontend data flow.

## Verification

The following checks pass in the development environment:

```text
Pyright:        0 errors, 0 warnings
pytest:         89 passed
compileall:     passed
git diff --check: passed
```

The repository test command is:

```bash
python -m pytest tests/ -v
```

The static-analysis command is:

```bash
pyright pony_bridge tests
```

## Files changed

- `pony_bridge/frontends/__init__.py`
  - Types the dynamic frontend resolver boundary.
- `pony_bridge/frontends/openssl.py`
  - Corrects `pkg-config` path annotations.
- `pony_bridge/frontends/python.py`
  - Adds explicit library-name narrowing.
- `pony_bridge/header_parse.py`
  - Adds the narrow libclang enum-stub compatibility layer.
- `tests/test_frontend_openssl.py`
  - Adds the OpenSSL discovery and defensive-branch test suite.
- `tests/test_curl_integration.py`
  - Aligns the local HTTP handler override with the base-class signature.
- `tests/test_curl_security.py`
  - Hardens the expired-certificate fixture and aligns the TLS handler override.

## Review focus

Please review the following areas:

- Whether the OpenSSL discovery precedence matches the intended frontend contract.
- Whether the mocked failure cases adequately cover filesystem and subprocess behavior.
- Whether the libclang enum compatibility aliases are narrow enough and preserve runtime behavior.
- Whether the expired-certificate fixture remains portable across supported platforms.
- Whether the type annotations accurately describe the frontend and manifest pipeline.

## Compatibility and risk

- No public CLI syntax changes are introduced.
- No changes are made to the Pony output format.
- No changes are made to the OpenSSL linking policy.
- The frontend continues to require OpenSSL 3.x and shared `libssl` and `libcrypto` libraries.
- The libclang compatibility layer changes only how enum members are referenced by the type checker.

## Follow-up work

- [ ] Push the branch after GitHub authentication is restored.
- [ ] Confirm the pull request runs successfully on all CI Python versions.
- [ ] Add any platform-specific OpenSSL discovery coverage required by CI results.
- [ ] Merge after code-owner review.

## Commit range

The branch contains these commits beyond the base branch:

```text
4b83e0e Quote expired certificate fixture paths
0f96500 Test OpenSSL discovery precedence and pkg-config
a824ed5 Cover defensive OpenSSL frontend branches
5784f0d Reach full OpenSSL frontend coverage
42ae76d Clean up test typing for static analysis
42847d6 Fix CLI and OpenSSL frontend typing
3eb1277 Fix header parser and Python frontend typing
```

## Release notes

### Added

- Comprehensive mocked coverage for OpenSSL 3.x discovery, environment precedence, `pkg-config`, system paths, version detection, and defensive failures.

### Fixed

- Expired-certificate TLS fixtures now handle parsing-sensitive temporary paths correctly.
- Repository-wide Pyright errors in the CLI/frontend boundary, OpenSSL frontend, Python frontend, and libclang-backed header parser.

### Validation

- 89 tests pass.
- OpenSSL frontend statement and branch coverage is 100%.
- Pyright reports zero errors and zero warnings.
