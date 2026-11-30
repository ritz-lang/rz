# Angelo - Font Rendering

Font loading and rendering for Prism.

---

## Project Overview

Angelo is a font library that handles loading, parsing, and rendering fonts. Built for Prism (the display server) but usable standalone.

### Responsibilities

- **Font Loading** — TrueType/OpenType parsing, font file discovery
- **Glyph Rendering** — Rasterization, hinting, antialiasing
- **Text Shaping** — Unicode handling, ligatures, kerning
- **Font Caching** — Glyph cache, font metric cache

### Non-Responsibilities

Angelo does NOT handle:
- Window management (use Prism)
- Layout/text wrapping (use Iris)
- UI widgets (separate libraries)

---

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                    PRISM / IRIS                      │
│               (Display / Rendering)                  │
└───────────────────────┬─────────────────────────────┘
                        │ (render text)
                        ▼
┌─────────────────────────────────────────────────────┐
│                     ANGELO                           │
│  ┌─────────────┐ ┌─────────────┐ ┌─────────────┐   │
│  │   Loader    │ │  Shaper     │ │ Rasterizer  │   │
│  │ TTF/OTF/etc │ │  Unicode    │ │   Glyphs    │   │
│  └─────────────┘ └─────────────┘ └─────────────┘   │
│  ┌─────────────────────────────────────────────┐   │
│  │              Glyph Cache                     │   │
│  └─────────────────────────────────────────────┘   │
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
angelo/
├── src/
│   ├── loader/
│   │   ├── ttf.ritz       # TrueType parser
│   │   ├── otf.ritz       # OpenType parser
│   │   └── discovery.ritz # Font file discovery
│   ├── shaper/
│   │   ├── unicode.ritz   # Unicode handling
│   │   ├── ligatures.ritz # Ligature substitution
│   │   └── kerning.ritz   # Kerning pairs
│   ├── raster/
│   │   ├── outline.ritz   # Outline rendering
│   │   ├── hinting.ritz   # Font hinting
│   │   └── antialias.ritz # Antialiasing
│   └── cache.ritz         # Glyph caching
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
