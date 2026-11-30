# ritzgen

Parser generator for ritz1. It reads `grammars/ritz1.grammar` and emits the
three Ritz sources the compiler's front end is built from:

| Output | Contents |
|---|---|
| `tokens.ritz` | `TOK_*` constants, the `Token` struct, `token_new`, `tok_display_name` |
| `parser.ritz` | the recursive-descent parser, one `parse_<rule>` per grammar rule |
| `lexer_scan_gen.ritz` | direct-coded keyword lookup and longest-match operator scanner |

The generator is written in Ritz. `make -C projects/ritz regen-check` builds
it with the bootstrap compiler, runs it against the grammar and fails if a
committed generated file differs.

## Usage

```bash
make -C projects/ritz regen-check           # build, generate, diff

# Or run it directly:
python3 build.py build tools/ritzgen
tools/ritzgen/build/debug/ritzgen grammars/ritz1.grammar --output-dir <dir>
```

`--output-dir` defaults to `.`; `--monolithic` and `--verbose` are accepted
and change nothing (the only output shape ritz1 consumes is the monolithic
one).

## Grammar format

```
%tokens
KEYWORD = "literal"      # Exact string match
IDENT = /[a-zA-Z_]+/     # Regex source, verbatim

%skip
WHITESPACE = /[ \t]+/    # Tokens the lexer discards

%recovery
item = FN PUB STRUCT ;   # tokens to resynchronise to after a failed rule

%grammar
rule -> ReturnType
    : symbols { action }
    | symbols
    ;
```

A symbol is `NAME` (a terminal in capitals, a rule in lowercase), `NAME?`,
`NAME*` or `NAME+`. An action uses `$N` for the Nth symbol's value, and
`$N.field` for one of its fields; the generator renames them to the captured
locals.

## Layout

```
tools/ritzgen/
├── ritz.toml
├── src/
│   ├── grammar.ritz     # the parser and its flat token/rule/alt/symbol tables
│   ├── generator.ritz   # FIRST sets and the three emitters
│   └── main.ritz        # the CLI
└── test/test_ritzgen.ritz
```

The grammar model is flat: a rule names a range of alternatives, an
alternative a range of symbols, and one `Grammar` owns four `Vec`s. Every
value is a copy type, so nothing is linked by pointer and there is no
per-type cleanup.

## What the parser dispatch does

Each alternative of a multi-alternative rule is guarded by the FIRST set of
the token it can begin with, tested as one bit in a 3×`u64` set
(`p_first_has`). Where two alternatives share a first token, the token after
it is compared too (`la2`), and a skipped alternative records what it would
have expected so the located "expected one of: ..." diagnostic is unchanged.
A `%recovery` rule emits a skip-forward loop that reports the dropped item
and returns progress, so one malformed item cannot silently truncate the
parse.

The regex tokens the grammar declares (`IDENT`, `NUMBER`, `FLOAT`, `STRING`,
`CHAR`, `CSTRING`, `WHITESPACE`, `COMMENT`) are scanned by hand in
`ritz1/src/lexer.ritz`; the generator refuses a grammar whose pattern differs
from the one that code implements.
