# ritz-lint

AI-powered Ritz code reviewer that catches "C developer code in Ritz clothing".

## What It Catches

Whole files, against the rule book: its prompt is built at run time from
`.claude/rules/ritz.md` (the core card) and `projects/ritz/docs/REVIEW.md`
(the checklist), so it cannot drift from them. Each issue names the REVIEW.md
item it breaks and the Ritz to write instead.

To review a *change*, use `/ritz-review` or the pull-request bot
(`.claude/skills/ritz-review/`): they read a diff in tiers, from the
structure down to single lines. This tool is the pre-commit form of the same
rules for whole files.

## Requirements

- `claude` CLI installed and authenticated

## Usage

```bash
# Lint a file
python ritz_lint.py handler.ritz

# Lint a directory
python ritz_lint.py src/

# JSON output (for CI)
python ritz_lint.py src/ --json

# No color (for pipes)
python ritz_lint.py src/ --no-color
```

## Exit Codes

| Code | Meaning |
|------|---------|
| 0 | No issues (or only suggestions) |
| 1 | Warnings found |
| 2 | Errors found |

## Example Output

```
⚠ handler.ritz:5: [no-raw-pointers]
  Function parameter uses raw pointer instead of borrow
  fn process(data: *Data)
  → fn process(data: Data)  # const borrow

⚠ handler.ritz:12: [no-c-strings]
  Unnecessary c"" prefix, use StrView default
  print(c"Hello\n")
  → print("Hello\n")

→ handler.ritz:25: [prefer-keywords]
  Use keyword operators for readability
  if a && b || !c
  → if a and b or not c

Checked 1 file(s): 3 issue(s)
  2 warning(s), 1 suggestion(s)
```

## Integration

### Pre-commit Hook

```yaml
# .pre-commit-config.yaml
repos:
  - repo: local
    hooks:
      - id: ritz-lint
        name: ritz-lint
        entry: python projects/ritz/tools/ritz-lint/ritz_lint.py
        language: python
        files: \.ritz$
        additional_dependencies: [anthropic]
```

### CI

ritz-lint does not run in CI (AGAST #1838). It calls the `claude` CLI, which
CI runners do not have, so the old `lint-all` job always exited 0 and gated
nothing. Run it locally or through the pre-commit hook below.

## Pre-commit Hook

Install automatic linting on every commit:

```bash
projects/ritz/tools/ritz-lint/install-hook.sh   # from a ritz-lang checkout
```

To bypass (not recommended):
```bash
git commit --no-verify
```

## How It Works

1. Collects all `.ritz` files from the target path
2. Sends code to Claude (via `claude` CLI) with the rule book as its system prompt
3. Parses the structured JSON response
4. Outputs formatted lint results with harsh but helpful feedback

The system prompt is the rule book as it stands in the checkout.

## Cost

Uses your Claude Max subscription via the `claude` CLI — no additional API costs.
