# Sage - JavaScript Engine

JavaScript engine written in Ritz.

---

## Project Overview

Sage is a standalone JavaScript engine providing parsing, compilation, and execution of JavaScript code.

### Responsibilities

- **Parsing** — JavaScript source to AST
- **Compilation** — AST to bytecode (and JIT)
- **Execution** — Bytecode interpreter
- **Runtime** — Built-in objects, garbage collection

### Non-Responsibilities

Sage does NOT handle:
- DOM APIs (provided by browser integration)
- HTML/CSS parsing (use Lexis)
- Rendering (use Iris)
- Network requests (use Valet)

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                 JavaScript Source                    │
└───────────────────────┬─────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────┐
│                    LEXER                             │
│              Tokenization                            │
└───────────────────────┬─────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────┐
│                    PARSER                            │
│                AST Generation                        │
└───────────────────────┬─────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────┐
│                   COMPILER                           │
│              Bytecode Generation                     │
└───────────────────────┬─────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────┐
│                 INTERPRETER                          │
│            Bytecode Execution + JIT                  │
└─────────────────────────────────────────────────────┘
```

---

## Ritz Coding Guidelines

Write Ritz from the rule book, not from memory and not from older code in
this project:

- [`.claude/rules/ritz.md`](../../.claude/rules/ritz.md), the core card: the
  syntax you will get wrong, how parameters, errors and ownership are
  written, the shape of a module, the comment rule.
- The topic pages it indexes under `.claude/skills/ritz/` (text, errors,
  ownership, types, numbers, design, performance, safety, async).
- [`projects/ritz/docs/STANDARD.md`](../ritz/docs/STANDARD.md), the rules
  themselves, and `/ritz-review` on your diff before you commit.

---

## Core Doctrines

### No Concessions Doctrine

> "Never make concessions for the language — we are MAKING the language."

If Ritz can't express something cleanly, fix Ritz. Don't work around limitations.

### Test-Driven Development

1. Write failing tests first
2. Implement to make tests pass
3. Refactor with confidence
4. All tests must pass before committing

---

## Project Structure

```
sage/
├── src/
│   ├── lexer.ritz         # Tokenization
│   ├── parser.ritz        # AST generation
│   ├── ast.ritz           # AST types
│   ├── compiler.ritz      # Bytecode generation
│   ├── bytecode.ritz      # Bytecode definitions
│   ├── vm.ritz            # Virtual machine
│   ├── runtime/
│   │   ├── object.ritz    # JS objects
│   │   ├── array.ritz     # JS arrays
│   │   ├── string.ritz    # JS strings
│   │   └── function.ritz  # JS functions
│   └── gc.ritz            # Garbage collector
├── tests/
└── ritz.toml
```

---

## Style Guidelines

- **Indentation:** 4 spaces (no tabs)
- **Line length:** 100 characters max
- **Naming:** `snake_case` for functions, `PascalCase` for types
- **Immutable by default:** Use `let`, only `var` when mutation needed
- **Use `defer`** for resource cleanup

---

*Part of the Ritz ecosystem. See `AGENTS.md` (repo root) for full guidelines.*
