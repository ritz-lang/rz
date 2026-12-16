# Tempest - Web Browser

Web browser written in Ritz.

---

## Project Overview

Tempest is a complete web browser built on the Ritz ecosystem. It consumes standalone components for rendering, JavaScript execution, and HTML/CSS parsing.

### Architecture

```
┌─────────────────────────────────────────────────────┐
│                     TEMPEST                          │
│              (Browser Shell & UI)                    │
│         Tabs, bookmarks, history, settings           │
└───────────────────────┬─────────────────────────────┘
                        │
        ┌───────────────┼───────────────┐
        │               │               │
        ▼               ▼               ▼
   ┌─────────┐    ┌─────────┐    ┌─────────┐
   │  IRIS   │    │   Z8    │    │  LEXIS  │
   │ Render  │    │   JS    │    │HTML/CSS │
   └─────────┘    └─────────┘    └─────────┘
        │               │               │
        └───────────────┴───────────────┘
                        │
        ┌───────────────┼───────────────┐
        │               │               │
        ▼               ▼               ▼
   ┌─────────┐    ┌─────────┐    ┌─────────┐
   │  VALET  │    │CRYPTOSEC│    │ SQUEEZE │
   │  HTTP   │    │  TLS    │    │  gzip   │
   └─────────┘    └─────────┘    └─────────┘
```

### Dependencies

- **Iris** — Rendering engine (layout, painting, compositing)
- **z8** — JavaScript engine (`lib/z8_bridge.ritz`)
- **Lexis** — HTML5 and CSS parser
- **Valet** — HTTP client for network requests
- **Cryptosec** — TLS 1.3 for HTTPS
- **Squeeze** — Content-Encoding (gzip, deflate)
- **Prism** — Display server integration (on Harland)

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

## Development Setup

```bash
export RITZ_PATH=~/dev/ritz-lang
cd $RITZ_PATH/tempest
```

### Building

```bash
make build
make test
```

### Project Structure

```
tempest/
├── src/
│   ├── main.ritz          # Entry point
│   ├── browser.ritz       # Browser shell
│   ├── tab.ritz           # Tab management
│   ├── history.ritz       # Navigation history
│   └── ui/                # User interface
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
