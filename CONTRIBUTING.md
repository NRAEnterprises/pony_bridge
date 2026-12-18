# Contributing to pony-bridge

Contributions are welcome. This document explains what to expect and what is required before a contribution can be merged.

## Before you start

Open an issue first for anything larger than a one-line fix or typo correction. This avoids duplicated work and lets the maintainer confirm the change fits the project's scope before you spend time on it.

For bugs, include:

- The header being parsed (or a minimal reproduction of it)
- The exact `pony-bridge add ...` command
- The generated output, or the error if generation failed
- Python version and `libclang` version (`python -c "import clang; print(clang.__version__)"`)

## Scope

`pony-bridge` generates Pony FFI bindings for C-ABI libraries. Changes are in scope if they:

- Extend what can be bound (new C types, new declaration kinds)
- Improve correctness of emitted Pony code
- Add tests for existing behavior
- Fix a documented refusal that should not be refused

Changes that expand the tool into a different problem — runtime binding via `dlopen`, package registry, provisioning of native libraries — should be discussed in an issue first.

## Development

```sh
git clone https://github.com/<you>/pony-bridge.git
cd pony-bridge
pip install -e .
python -m pytest tests/
```

The tool is plain Python 3.10+. `libclang` is installed automatically as a dependency.

## Pull requests

- One logical change per PR. Keep the diff focused.
- Include tests for the behavior you add or fix.
- Follow the existing code style: type hints on public functions, no dead code, no commented-out blocks.
- Do not include generated `bridges/` directories or `__pycache__` in the PR.
- Rebase against `main` if it has moved forward.
- Update `README.md` if the change affects documented behavior.

## Contributor License Agreement

Every contribution must be accompanied by agreement to the following CLA. This is a one-time agreement; you do not need to repeat it for subsequent PRs.

By submitting a pull request, you agree that:

1. **You retain copyright** of your contribution.
2. **You grant the project maintainer a perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable license** to reproduce, prepare derivative works of, publicly display, publicly perform, sublicense, and distribute your contribution and any derivative works in source or object form.
3. **You grant the maintainer the right to relicense** your contribution under any license terms, including commercial or proprietary terms, without additional notice or payment to you.
4. **You confirm the contribution is original work** or that you have the right to submit it under these terms, and that it does not, to your knowledge, infringe any third party's rights.

The project is published under the MIT License (see `LICENSE`). The CLA does not change the rights of downstream users — it keeps open the option for the maintainer to offer a separately-licensed commercial tier in the future.

## Reporting security issues

Do not open a public issue for security problems. Contact the maintainer directly (see `pyproject.toml` for contact information) so a fix can be released before disclosure.

## Code of conduct

Contributors are expected to be direct and respectful. Technical disagreement is fine; personal attacks are not. The maintainer may close or lock issues that turn unproductive without further discussion.
