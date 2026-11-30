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

## Lexer modes

A language whose lexer depends on parser state — JavaScript's `/` (regex or
divide) and its nested template literals — declares the extra token sets as
named modes. A mode's tokens are those definitions that follow its `%mode`
line; definitions before any `%mode` are mode 0, the default set.

```
%mode REGEX
REGEX_BODY  = /[^\/\n]+/
REGEX_FLAGS = /[a-z]*/

%mode TEMPLATE
TEMPLATE_CHUNK = /[^`$]+/
TEMPLATE_TAIL  = "`"
```

A parser action switches modes with `push_mode(NAME)` or `pop_mode()`.
`DEFAULT` names mode 0. A mode switch is the whole action of a helper rule
with no return type, because it emits as a statement rather than a value:

```
regex_literal
    : SLASH push_regex REGEX_BODY SLASH REGEX_FLAGS pop_regex
    ;

push_regex
    : { push_mode(REGEX) }
    ;
pop_regex
    : { pop_mode() }
    ;
```

The template case nests: `BACKTICK push_template template`, and inside the
template `DOLLAR_LBRACE push_default expr RBRACE pop_default`, so the
expression between `${` and `}` is read in the default mode again. See
`test/support/modes.grammar` for the whole shape.

A grammar with modes generates a different pair of files from the one ritz1
consumes:

- `lexer_scan_gen.ritz` is a lazy scanner. `Lexer` holds the source position
  and a stack of pushed modes; `lexer_next` scans **one** token in the mode
  `lexer_current_mode` names, so nothing is scanned across a mode boundary
  before the parser has chosen the mode. Each mode's literal tokens are
  direct-coded. A mode's regex tokens are scanned by the host lexer's
  `lexer_regex_<TOKEN>` (the generated file `import lex`s it), which advances
  the same `Lexer` and returns `None` when its pattern does not match at the
  cursor. `%skip` tokens (whitespace, comments) are the host's, as they are
  in ritz1's lexer: it skips them before calling `lexer_next`.
- `parser.ritz` pulls tokens from that lexer (`p_fill`, `p_peek`) instead of
  indexing a pre-lexed array, and exposes `p_push_mode`/`p_pop_mode`. Its
  `parser_init` takes the `*Lexer` rather than a token array.

A grammar with modes also emits its own token ids: a token ritz1 does not
name gets the next free id from 160 up, in declaration order, so a mode
grammar needs no hand-written id table. A grammar **without** modes is
unchanged: it still targets ritz1's hand-written scanner and its token ids,
and `make -C projects/ritz regen-check` requires its output to be
byte-identical.

## Layout

```
tools/ritzgen/
├── ritz.toml
├── src/
│   ├── grammar.ritz     # the parser and its flat token/rule/alt/symbol tables
│   ├── gen_common.ritz  # token ids, FIRST sets, the output helpers
│   ├── gen_tokens.ritz  # tokens.ritz: constants, Token, token_new
│   ├── gen_parser.ritz  # parser.ritz: FIRST-set dispatch, one fn per rule
│   ├── gen_lexer.ritz   # lexer_scan_gen.ritz: keywords, operators, modes
│   ├── gen_alt.ritz     # one alternative's symbols and its action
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
