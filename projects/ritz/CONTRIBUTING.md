# Contributing to Ritz

Welcome to the Ritz language project! This document describes our development process, including test-driven development practices, verification requirements, and multi-project coordination.

## Table of Contents

1. [Development Philosophy](#development-philosophy)
2. [Compiler Roles](#compiler-roles)
3. [Multi-Project Ecosystem](#multi-project-ecosystem)
4. [Submodule Workflow](#submodule-workflow)
5. [Test-Driven Development](#test-driven-development)
6. [Verification Pipeline](#verification-pipeline)
7. [Code Style](#code-style)
8. [Commit Guidelines](#commit-guidelines)
9. [Pull Request Process](#pull-request-process)

---

## Development Philosophy

The Ritz project follows strict principles documented in `docs/DOCTRINE.md`:

### No Concessions Doctrine

> "Never make concessions for the language - we are MAKING the language."

- Fix language issues at the root, don't work around them
- If something doesn't work, it's a bug to be fixed
- No special cases for "known broken" patterns

### Ghost Doctrine

> "Warnings are the ghosts of future production outages."

- Fix anomalies when discovered, not later
- Track issues properly in GitHub
- Test flakiness must be investigated immediately

---

## Compiler Roles

Ritz is written in Ritz. Each of the three compilers has one job:

| Compiler | Role |
|----------|------|
| **ritz1** | The default compiler. `rz build`, `rz test` and `rz run` use it when no `--compiler` is named, and so do CI's `build-all` and `test-all`. It is what ships. |
| **ritz1_bootstrap** | The stage-1 compiler: ritz1's source built by the bootstrap seed. It exists to build ritz1, and the regression suite checks it accepts exactly what ritz1 accepts. |
| **ritz0** | Bootstrap only: it builds stage-1 from a clean tree, and it is the gate's differential oracle (the matrix runs every `[[test]]` under all three compilers). Name it with `--compiler ritz0`. |

The rules that follow from this:

- **A language feature lands in ritz1 first**, or in ritz1 and ritz0 in the
  same change. It is never ritz0-only. ritz1's own source uses it only once
  the bootstrap seed compiles it (see [`docs/RELEASE.md`](docs/RELEASE.md)).
- **A ritz0 change is a bootstrap fix**: one the bootstrap or the oracle
  needs. A ritz0-only bug that blocks neither is tracked under AGAST #3787,
  not fixed by default.
- **A ritz1-first feature's matrix test that ritz0 can't compile** is
  excused in `known-failures/` with an entry scoped to ritz0, citing the
  ticket that brings ritz0 level or retires the gap. A file ritz0 can't build
  is keyed by the file; one fn that builds but misbehaves, by `file::fn`
  ([`known-failures/README.md`](../../known-failures/README.md)):

  ```toml
  [[entry]]
  gate     = "matrix"
  compiler = "ritz0"
  unit     = "test_feature"
  reason   = "ritz1-first: ritz0 does not parse the feature yet"
  agast    = 1234
  ```

  Never a skip, and never a ritz1 test moved somewhere ritz0 doesn't run.

---

## Multi-Project Ecosystem

The Ritz ecosystem consists of multiple projects that depend on the core language:

| Project | Description | Repository |
|---------|-------------|------------|
| **langdev** | Core Ritz language (ritz0, ritz1, ritzlib) | `ritz-lang/ritz` |
| **valet** | High-performance HTTP server | `nevelis/valet` |
| **cryptosec** | Cryptographic & security libraries | `nevelis/cryptosec` |

### Project Independence

Each project should:
1. Add `ritz-lang/ritz` as a Git submodule
2. Maintain its own copy of the Ritz compiler
3. Coordinate language patches via the submodule workflow

---

## Submodule Workflow

Projects that need language changes follow this workflow:

### Setting Up a Submodule

```bash
# In your project root
git submodule add https://github.com/ritz-lang/ritz.git ritz
git commit -m "Add ritz language as submodule"
```

### Making Language Patches

When you need to patch the Ritz language:

```bash
# 1. Enter the submodule
cd ritz

# 2. Create a feature branch
git checkout -b my-feature-patch

# 3. Make changes, following TDD process (see below)
# ... write tests, implement, verify ...

# 4. Commit changes
git commit -m "feat: Add X feature for Y use case"

# 5. Push to your fork
git push origin my-feature-patch

# 6. Create PR to ritz-lang/ritz main branch
# 7. In parent project, update submodule reference
cd ..
git add ritz
git commit -m "Update ritz submodule to feature branch"
```

### Rebasing Submodule Branches

When upstream `ritz-lang/ritz` merges your PR or has new changes:

```bash
cd ritz

# Fetch latest from upstream
git fetch origin

# Rebase your patches onto main
git checkout my-feature-patch
git rebase origin/main

# If all your patches are merged:
git checkout main
git pull origin main

# Update parent project
cd ..
git add ritz
git commit -m "Update ritz submodule to latest main"
```

---

## Test-Driven Development

All Ritz development follows strict TDD. See `docs/TESTING.md` for test syntax.

### TDD Cycle

```
1. SPEC    → Define the behavior in a test
2. FAIL    → Run test, verify it fails for the right reason
3. IMPL    → Write minimal code to pass the test
4. PASS    → Run test, verify it passes
5. REFAC   → Clean up while tests stay green
6. VERIFY  → Run full verification pipeline
7. COMMIT  → Document the change
```

### Test Levels

| Level | Features | Examples |
|-------|----------|----------|
| 1 | Basic programs | exit codes, arithmetic, print |
| 2 | Functions | params, returns, recursion |
| 3 | Control flow | if/else, while, break |
| 4 | Structs | fields, pointers, methods |
| 5 | Imports | single, multi, ritzlib |
| 6 | Generics | Vec<T>, generic functions |

### Running Tests

```bash
# Full test suite
make test

# Unit tests only (ritz0 Python tests)
make unit

# Language tests (.ritz files)
make ritz

# Build the stage-1 compiler (ritz1 correctness is gated by `make matrix`)
make ritz1_bootstrap

# Build and test all examples
make examples

# Test individual example
make test-hello
make test-05_cat
```

### Cross-Compiler Tests (Regression Matrix)

Every `[[test]]` fn in `ritz0/test/*.ritz` runs under ritz0, ritz1 and
ritz1 in the gate. A program that must behave the same on every
compiler goes there:

```bash
make matrix          # ritz1 only, incremental
make matrix-full     # all three compilers
```

(`test/dual_compiler/` used to document a `run_tests.sh` that never existed.
Nothing ran it, and one of its cases rotted unnoticed. It was deleted by
AGAST #4573; the matrix covers every case it had.)

---

## Verification Pipeline

Before any code can be merged, it must pass the full verification pipeline.

### Quick Verification (Local Development)

```bash
# Run during active development
make test
```

### Full Verification (Before PR)

```bash
# Complete regression suite (all 4 stages)
make regression

# Quick mode (skip self-hosted bootstrap)
make regression-quick
```

### Regression Stages

| Stage | Description | What it Tests |
|-------|-------------|---------------|
| 1 | Compile examples with ritz0 | Python compiler correctness |
| 2 | Compile ritz1 with ritz0 | Self-hosted compiler builds |
| 3 | Compile examples with ritz1 | Self-hosted produces same output |
| 4 | Self-hosted bootstrap | ritz1 compiles itself correctly |

### Memory Verification

Use valgrind to check for memory leaks:

```bash
# Run valgrind on Tier 1 examples
make valgrind
```

This runs:
```bash
valgrind --error-exitcode=1 --leak-check=full -q <binary>
```

**Valgrind Requirements:**
- Exit code 0 (no errors detected)
- No memory leaks
- No invalid memory access
- No uninitialized value usage

### Adding Valgrind Checks

For new examples, add valgrind verification:

```bash
# In example's test.sh
#!/bin/bash
set -e

# Do NOT build here. The regression harness builds the example before
# invoking test.sh, and the binary is already sitting in the example
# directory. Every real test.sh under examples/ just runs it.

# Run with valgrind
valgrind --error-exitcode=1 --leak-check=full -q ./myprogram "$@"

# Verify output
./myprogram | diff - expected_output.txt
```

To build an example by hand while iterating, from `projects/ritz`:

```bash
RITZ_PATH=$PWD python3 build.py build examples/tier3_coreutils/21_ls
```

### CI Expectations

All PRs must:
1. Pass `make test` (all tests green)
2. Pass `make regression-quick` (stages 1-3)
3. Pass `make valgrind` (no memory leaks)
4. Have no compiler warnings

For significant changes, also run `make regression` (full 4-stage).

### Releasing (tags)

The train gate runs the `train` tier: everything CI runs on a push to `main`,
except ritz0's Tier-1 boot, the full ritz0 unit suite, the ritz0/key seed
cross-check and the bootstrap from the tree's release seed (ritz0 is the
bootstrap and the oracle now, not the compiler that ships — the selfhosted-os job
already boots harland built by ritz1_bootstrap and ritz1, and the train gate
still runs the ritz0 unit suite's likely-first pre-pass over the recently
changed files; the release-seed bootstrap SKIPs on a tree whose default
seed is not a release, as main's is not).

A tag or release requires the `release` tier, which adds those four steps back.
On the tagged SHA, run it locally and require it green before publishing:

```bash
make -C projects/ritz ci-local ARGS="--tier release --job build-all --job test-all --job tools-tests --job toolchain --job compiler-suites --job selfhosted-build --job selfhosted-test --job selfhosted-os"
```

Pushing the tag runs the same tier in CI: `main.yml` gates the release-only
steps (their `if:` names a tag or a release dispatch) and the workflow's
`workflow_dispatch` accepts a `tier` of `release`. A green `release` run on the
tagged SHA is a release gate, not the train gate.

A compiler release (`ritz1-v1`, ...) is also a seed: the next release's tree
builds from it with no ritz0. Cutting one, publishing its toolchain and
pointing a release branch at it is [`docs/RELEASE.md`](docs/RELEASE.md).

---

## Code Style

### Ritz Code Style

```ritz
# Function definitions - expression body for simple functions
fn add(a: i32, b: i32) -> i32 = a + b

# Block body for complex functions
fn process(input: &Span<u8>) -> Result<Output, Error>
    let parsed = parse(input)?
    let validated = validate(parsed)?
    Ok(transform(validated))

# Naming conventions
fn snake_case_functions()
struct PascalCaseTypes
let snake_case_variables
const SCREAMING_SNAKE_CONSTANTS

# Line length: 100 characters max
# Indentation: 4 spaces (enforced by lexer)
```

### Python Code Style (ritz0)

```python
# Follow PEP 8
# Use type hints
def compile_expr(self, expr: Expr, ctx: Context) -> str:
    ...

# Docstrings for public functions
def emit_function(self, func: FuncDef) -> None:
    """Emit LLVM IR for a function definition."""
    ...
```

### Test File Conventions

Each test has a `.ritz` file and optional `.expected` file:

```
test_foo.ritz      # Source code
test_foo.expected  # Expected output format:
                   # stdout lines...
                   # EXIT:<code>
```

---

## Commit Guidelines

### Commit Message Format

```
<scope>: <type> <description>

[optional body]

[optional footer]
```

**Scopes:** `ritz0`, `ritz1`, `ritzlib`, `docs`, `examples`, `test`

**Types:**
- `feat` - New feature
- `fix` - Bug fix
- `refactor` - Code restructuring
- `docs` - Documentation only
- `test` - Test additions/changes
- `perf` - Performance improvement

### Examples

```
ritz1: feat Add pub visibility modifier

Implements pub keyword for export visibility:
- Lexer recognizes pub token
- Parser handles pub fn, pub struct, pub enum
- AST nodes track visibility

ritzlib: fix Memory leak in Vec::pop

The internal buffer was not being freed when
the last element was popped and capacity > 16.

Fixes #123
```

### Commit Checklist

Before committing:
- [ ] Tests pass (`make test`)
- [ ] No new warnings
- [ ] Code follows style guide
- [ ] Commit message is descriptive
- [ ] Related issue referenced (if applicable)

---

## Pull Request Process

### Creating a PR

1. **Fork the repository** (for external contributors)

2. **Create a feature branch**
   ```bash
   git checkout -b feat-description
   ```

3. **Develop using TDD**
   - Write failing tests
   - Implement
   - Verify all tests pass

4. **Run full verification**
   ```bash
   make test
   make regression-quick
   make valgrind
   ```

5. **Push and create PR**
   ```bash
   git push origin feat-description
   ```

### PR Requirements

- [ ] Clear description of changes
- [ ] Tests for new functionality
- [ ] All CI checks pass
- [ ] Documentation updated (if API changes)
- [ ] No merge conflicts with main

### PR Template

```markdown
## Summary

Brief description of what this PR does.

## Changes

- Added X
- Fixed Y
- Updated Z

## Test Plan

- [ ] New tests added for feature
- [ ] `make test` passes
- [ ] `make regression-quick` passes
- [ ] `make valgrind` passes

## Related Issues

Fixes #123
```

### Review Process

1. Maintainer reviews code
2. CI runs verification pipeline
3. Address feedback
4. Squash commits if requested
5. Merge when approved

---

## Getting Help

- **Issues:** Create a GitHub issue for bugs or feature requests
- **Discussions:** Use GitHub Discussions for questions
- **Documentation:** See `docs/` directory for detailed guides

### Key Documentation

| Document | Purpose |
|----------|---------|
| `docs/RITZ_NOT_C.md` | Write Ritz, not C (start here) |
| `docs/LANGUAGE_SPEC.md` | Language specification |
| `docs/DOCTRINE.md` | Development principles |
| `docs/TESTING.md` | Test syntax and practices |
| `docs/BOOTSTRAP.md` | Self-hosting strategy |
| `docs/RITZLIB.md` | Standard library reference |

---

*Last updated: 2026-01-13*
