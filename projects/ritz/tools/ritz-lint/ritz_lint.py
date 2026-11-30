#!/usr/bin/env python3
"""
ritz-lint: AI-powered Ritz code reviewer

Uses Claude (via claude CLI) to review Ritz code for idiomatic patterns,
catching "C developer code in Ritz clothing".

Usage:
    python ritz_lint.py <file_or_directory>
    python ritz_lint.py src/
    python ritz_lint.py handler.ritz

Requires:
    claude CLI installed and authenticated (uses Claude Max subscription)
"""

import sys
import json
import argparse
import subprocess
from pathlib import Path

# The rules are not kept in this file: the prompt is built from the rule
# book the rest of the tree is held to, so it cannot drift from it.
REPO_ROOT = Path(__file__).resolve().parents[4]
RULE_SOURCES = (
    ".claude/rules/ritz.md",                    # the core card
    "projects/ritz/docs/REVIEW.md",             # what a review rejects
)

OUTPUT_CONTRACT = '''## Output

You are reviewing whole files, not a diff. Report each place the code breaks
the rules above, as one JSON object and nothing else:

```json
{
  "issues": [
    {
      "line": 42,
      "severity": "error",
      "rule": "A5 / S-RESULT-1",
      "message": "`parse_port` returns -1 and writes through `out`",
      "code": "fn parse_port(s: *u8, len: i64, out: *i64) -> i32",
      "suggestion": "fn parse_port(text: StrView) -> Result<i64, PortError>"
    }
  ],
  "summary": {"files": 1, "warnings": 3, "suggestions": 2}
}
```

`rule` is the REVIEW.md item, with the STANDARD.md rule when one backs it.
Severity: **error** for a Part A, B or E item, and a Part F item input can
reach; **warning** for Parts D and P; **suggestion** for Part C. `suggestion`
is valid Ritz: no `::`, no closures, no nested patterns, no `&&`. Say what to
write instead; do not hedge and do not praise.
'''


def system_prompt() -> str:
    """The reviewer's instructions: the rule book as it is now, then the output form."""
    parts = ["You review Ritz code against the project's rule book, which follows. "
             "Ritz is not C and not Rust; hold the code to these rules exactly."]
    for rel in RULE_SOURCES:
        parts.append(f"# {rel}\n\n{(REPO_ROOT / rel).read_text()}")
    parts.append(OUTPUT_CONTRACT)
    return "\n\n".join(parts)


def collect_ritz_files(path: Path) -> list[Path]:
    """Collect all .ritz files from path (file or directory)."""
    if path.is_file():
        if path.suffix == '.ritz':
            return [path]
        return []

    files = []
    for f in path.rglob('*.ritz'):
        # Skip build directories and tests (optional)
        if 'build/' not in str(f) and '/target/' not in str(f):
            files.append(f)
    return sorted(files)


def review_code(files: list[Path]) -> dict:
    """Send code to Claude CLI for review."""
    import tempfile

    # Build the code content
    code_parts = []
    for f in files:
        try:
            content = f.read_text()
            code_parts.append(f"## File: {f}\n\n```ritz\n{content}\n```")
        except Exception as e:
            print(f"Warning: Could not read {f}: {e}", file=sys.stderr)

    if not code_parts:
        return {"issues": [], "summary": {"files": 0, "warnings": 0, "suggestions": 0}}

    code_content = "\n\n".join(code_parts)

    user_prompt = f"""Review the following Ritz code for non-idiomatic patterns.

{code_content}

Output your findings as a JSON object with the format specified in your instructions. Output ONLY the JSON, no other text."""

    # Write prompt to temp file to avoid argument list too long
    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as tf:
        tf.write(user_prompt)
        prompt_file = tf.name

    # Call claude CLI with prompt via stdin
    try:
        with open(prompt_file, 'r') as pf:
            result = subprocess.run(
                [
                    "claude",
                    "--print",  # Print response and exit (no interactive mode)
                    "--output-format", "text",  # Plain text output
                    "--model", "sonnet",  # Use Sonnet for speed/cost balance
                    "--system-prompt", system_prompt(),
                    "-",  # Read prompt from stdin
                ],
                stdin=pf,
                capture_output=True,
                text=True,
                timeout=300,  # 5 minute timeout for large batches
            )
    except FileNotFoundError:
        print("Error: 'claude' CLI not found. Install it with: npm install -g @anthropic-ai/claude-code", file=sys.stderr)
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print("Error: Claude CLI timed out", file=sys.stderr)
        sys.exit(1)
    finally:
        # Clean up temp file
        import os
        try:
            os.unlink(prompt_file)
        except:
            pass

    if result.returncode != 0:
        print(f"Error: Claude CLI failed: {result.stderr}", file=sys.stderr)
        sys.exit(1)

    response_text = result.stdout.strip()

    # Try to parse JSON (handle markdown code blocks)
    if "```json" in response_text:
        json_start = response_text.find("```json") + 7
        json_end = response_text.find("```", json_start)
        response_text = response_text[json_start:json_end].strip()
    elif "```" in response_text:
        json_start = response_text.find("```") + 3
        json_end = response_text.find("```", json_start)
        response_text = response_text[json_start:json_end].strip()

    try:
        return json.loads(response_text)
    except json.JSONDecodeError:
        # Return raw response if JSON parsing fails
        return {
            "issues": [{"severity": "error", "message": f"Failed to parse response: {response_text[:500]}"}],
            "summary": {"files": len(files), "warnings": 0, "suggestions": 0}
        }


def format_output(result: dict, use_color: bool = True) -> str:
    """Format the lint results for terminal output."""

    # ANSI colors
    if use_color:
        RED = "\033[91m"
        YELLOW = "\033[93m"
        BLUE = "\033[94m"
        GREEN = "\033[92m"
        GRAY = "\033[90m"
        RESET = "\033[0m"
        BOLD = "\033[1m"
    else:
        RED = YELLOW = BLUE = GREEN = GRAY = RESET = BOLD = ""

    lines = []

    issues = result.get("issues", [])
    for issue in issues:
        severity = issue.get("severity", "warning")

        if severity == "error":
            color = RED
            icon = "✗"
        elif severity == "warning":
            color = YELLOW
            icon = "⚠"
        else:
            color = BLUE
            icon = "→"

        # File and line
        file_info = ""
        if "file" in issue:
            file_info = f"{issue['file']}:"
        if "line" in issue:
            file_info += f"{issue['line']}:"

        # Rule name
        rule = issue.get("rule", "style")

        lines.append(f"{color}{icon}{RESET} {BOLD}{file_info}{RESET} {color}[{rule}]{RESET}")
        lines.append(f"  {issue.get('message', 'No message')}")

        if "code" in issue:
            lines.append(f"  {GRAY}{issue['code']}{RESET}")

        if "suggestion" in issue:
            lines.append(f"  {GREEN}→ {issue['suggestion']}{RESET}")

        lines.append("")

    # Summary
    summary = result.get("summary", {})
    files_count = summary.get("files", 0)
    warnings = summary.get("warnings", 0)
    suggestions = summary.get("suggestions", 0)
    errors = summary.get("errors", 0)

    if errors > 0:
        status_color = RED
    elif warnings > 0:
        status_color = YELLOW
    else:
        status_color = GREEN

    total_issues = errors + warnings + suggestions
    lines.append(f"{status_color}Checked {files_count} file(s): {total_issues} issue(s){RESET}")
    if total_issues > 0:
        parts = []
        if errors > 0:
            parts.append(f"{errors} error(s)")
        if warnings > 0:
            parts.append(f"{warnings} warning(s)")
        if suggestions > 0:
            parts.append(f"{suggestions} suggestion(s)")
        lines.append(f"  {', '.join(parts)}")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="AI-powered Ritz code linter (uses Claude CLI)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    ritz_lint.py src/
    ritz_lint.py handler.ritz
    ritz_lint.py . --json

Requires:
    claude CLI installed and authenticated (uses your Claude Max subscription)
        """
    )
    parser.add_argument("path", type=Path, help="File or directory to lint")
    parser.add_argument("--json", action="store_true", help="Output raw JSON")
    parser.add_argument("--no-color", action="store_true", help="Disable colored output")

    args = parser.parse_args()

    # Collect files
    if not args.path.exists():
        print(f"Error: Path does not exist: {args.path}", file=sys.stderr)
        sys.exit(1)

    files = collect_ritz_files(args.path)
    if not files:
        print(f"No .ritz files found in {args.path}", file=sys.stderr)
        sys.exit(0)

    print(f"Reviewing {len(files)} file(s)...", file=sys.stderr)

    # Review code in batches to avoid token limits
    BATCH_SIZE = 10  # Files per batch
    all_issues = []
    total_warnings = 0
    total_errors = 0
    total_suggestions = 0

    for i in range(0, len(files), BATCH_SIZE):
        batch = files[i:i + BATCH_SIZE]
        batch_num = i // BATCH_SIZE + 1
        total_batches = (len(files) + BATCH_SIZE - 1) // BATCH_SIZE
        print(f"  Batch {batch_num}/{total_batches}: {len(batch)} files...", file=sys.stderr)

        batch_result = review_code(batch)
        all_issues.extend(batch_result.get("issues", []))
        summary = batch_result.get("summary", {})
        total_warnings += summary.get("warnings", 0)
        total_errors += summary.get("errors", 0)
        total_suggestions += summary.get("suggestions", 0)

    result = {
        "issues": all_issues,
        "summary": {
            "files": len(files),
            "warnings": total_warnings,
            "errors": total_errors,
            "suggestions": total_suggestions,
        }
    }

    # Output
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        use_color = not args.no_color and sys.stdout.isatty()
        print(format_output(result, use_color))

    # Exit code based on issues
    issues = result.get("issues", [])
    has_errors = any(i.get("severity") == "error" for i in issues)
    has_warnings = any(i.get("severity") == "warning" for i in issues)

    if has_errors:
        sys.exit(2)
    elif has_warnings:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()
