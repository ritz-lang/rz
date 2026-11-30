# Lexis - HTML5 and CSS Parser

HTML5 and CSS parser written in Ritz.

---

## Project Overview

Lexis is a standalone parser for HTML5 and CSS. It produces a document tree suitable for rendering engines.

### Responsibilities

- **HTML Parsing** — HTML5 compliant parsing, DOM construction
- **CSS Parsing** — CSS3 parsing, selector matching
- **Style Resolution** — Cascade, specificity, computed styles
- **Document Tree** — DOM-like tree structure

### Non-Responsibilities

Lexis does NOT handle:
- Layout/rendering (use Iris)
- JavaScript execution (use Sage)
- Network requests (use Valet)

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                   HTML Source                        │
└───────────────────────┬─────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────┐
│                  HTML TOKENIZER                      │
│              Character → Tokens                      │
└───────────────────────┬─────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────┐
│                  TREE BUILDER                        │
│              Tokens → Document                       │
└───────────────────────┬─────────────────────────────┘
                        │
                        ▼
┌───────────────────────┴─────────────────────────────┐
│                                                      │
│  ┌─────────────────┐      ┌─────────────────────┐   │
│  │  CSS PARSER     │      │  STYLE RESOLVER     │   │
│  │  Stylesheets    │ ───▶ │  Computed Styles    │   │
│  └─────────────────┘      └─────────────────────┘   │
│                                                      │
└─────────────────────────────────────────────────────┘
                        │
                        ▼
┌─────────────────────────────────────────────────────┐
│                  STYLED DOCUMENT                     │
│           (Ready for Iris rendering)                 │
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
lexis/
├── src/
│   ├── html/
│   │   ├── tokenizer.ritz  # HTML5 tokenizer
│   │   ├── parser.ritz     # Tree builder
│   │   └── entities.ritz   # HTML entities
│   ├── css/
│   │   ├── tokenizer.ritz  # CSS tokenizer
│   │   ├── parser.ritz     # CSS parser
│   │   ├── selector.ritz   # Selector matching
│   │   └── cascade.ritz    # Style resolution
│   └── dom/
│       ├── node.ritz       # DOM nodes
│       ├── element.ritz    # Element nodes
│       └── document.ritz   # Document root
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
