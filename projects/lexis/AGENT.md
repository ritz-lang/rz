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
├── lib/
│   ├── lexis.ritz              # HtmlParser, css_parse, style engine entry points
│   ├── event.ritz              # EventSink trait and the DOM events
│   ├── html/
│   │   ├── token.ritz          # HTML tokens
│   │   ├── tokenizer.ritz      # HTML5 tokenizer state machine
│   │   ├── entities.ritz       # named character references (generated)
│   │   ├── categories.ritz     # element groups: scopes, end-tag kinds, headings
│   │   └── tree_builder.ritz   # insertion modes, emits DOM events
│   ├── css/                    # CSS tokenizer, parser, selectors, values
│   ├── dom/                    # tags, attributes, node info
│   └── style/                  # selector map, matching, bloom filter, cascade
├── src/main.ritz               # demo binary
├── test/                       # ./rz test lexis
├── tools/gen_entities.py       # writes lib/html/entities.ritz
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
