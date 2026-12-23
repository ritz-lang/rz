# ritzgen

Parser generator for ritz1. It reads `grammars/ritz1.grammar` and emits the
three Ritz sources the compiler's front end is built from:

| Output | Contents |
|---|---|
| `tokens.ritz` | `TOK_*` constants, the `Token` struct, `token_new`, `tok_display_name` |
| `parser.ritz` | the recursive-descent parser, one `parse_<rule>` per grammar rule and a `try_parse_<rule>` per [entry rule](#entry-points) |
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

%soft
MATCH = "match"          # An identifier token one rule reads as a keyword

%memo
expr term                # Rules whose result is cached per position

%void
note_item                # Action fns that return nothing

%recovery
item = FN PUB STRUCT ;   # tokens to resynchronise to after a failed rule

%grammar
rule -> ReturnType
    : symbols { action }
    | symbols
    ;
```

A symbol is `NAME` (a terminal in capitals, a rule in lowercase), `NAME?`,
`NAME*`, `NAME+`, `&NAME` or `!NAME`; `ASI` and `NO_NEWLINE` are the two
zero-width markers of [the JavaScript extensions](#javascript-extensions). An action uses `$N` for the Nth
symbol's value, and `$N.field` for one of its fields; the generator renames
them to the captured locals.

The value of a rule's `x*` or `x+` is a `Vec` of its items' values, in
order, when an action reads it (`list : item* { list_of(p, $1) }`). The
loop stops at the first item that fails or returns 0, and rewinds that
item, so a list is read without recursion however long it is. An `x*` no
action reads keeps no values.

## PEG lookahead

`&NAME` (positive) and `!NAME` are syntactic predicates: they try the rule
or terminal at the cursor and then rewind, consuming nothing. A terminal is
just a kind test; a rule is called and `p.pos` restored.

```
with_item
    : expr AS star_target &separator { $1 }
    | expr
    ;
```

CPython writes `&(',' | ')' | ':')`; this grammar has no inline groups, so
name the alternatives as a helper rule (`separator`) and look ahead at it.
Lookahead may name a terminal or a rule, without `?`/`*`/`+`. Its value is
discarded, so `$N` must not reference it.

## Soft keywords

A soft keyword is a word the lexer emits as an identifier token that one rule
reads as a keyword. `%soft MATCH = "match"` makes `MATCH` a terminal with the
identifier token's id; the generated parser checks the token's text:

```
%soft NAME            # the token soft keywords are compared against; IDENT if omitted
MATCH = "match"
```

- `MATCH` in a rule emits `p_take_soft(p, "match")` / `p_expect_soft(...)`,
  which match a `NAME` whose text is exactly `match` and record `TOK_NAME` as
  expected when it is not.
- Any other `NAME` in any other rule still matches the word as a name, so
  `match x: ...` starts a match statement while `match = 1` and
  `print(match)` read `match` as an identifier. PEG's ordered alternatives
  and backtracking decide which rule applies.

The lexer never sees a soft keyword: it is not emitted into the keyword
table and it has no `TOK_` constant of its own. The base token must be
declared in `%tokens` (or be a ritz1 token), and the host lexer must emit it
for soft keyword text.

## Actions that return nothing

`%void` lists action functions that return nothing. An action calling one
is emitted as a statement, and the rule reports progress: in a rule with no
return type, `1` when the alternative consumed input; in a `-> bool` rule,
`true`. Use it for an action that only records what was parsed, so the
function need not invent a value for the parser to discard. A `*` or `+` over
a `bool` rule stops when it returns `false`:

```
%void
item_dispatch_fn

%grammar
module : item* ;
item -> bool
    : attrs fn_def { item_dispatch_fn(p, $2) }
    ;
```

## Actions that reject

An action written `{? ... }` returns an `Option` of the rule's type. `Some(v)`
is the rule's value; `None` rejects the alternative: the generated code sets
`p.error` and returns the rule's default, so the parser backtracks exactly as
if a symbol had failed to match. Use it when only the action can tell that the
input is not this alternative (a `sizeof` callee, a value-like type argument):

```
%grammar
postfix_op -> *PostfixOp
    : LT generic_args LPAREN call_args? RPAREN {? postfix_generic_call_list(p, $2, $4) }
    | LPAREN call_args? RPAREN { postfix_call(p, $2) }
    ;
```

emits, for the first alternative,

```ritz
    if not p.error
        match postfix_generic_call_list(p, result_a1_2, result_a1_4)
            Some(v) => return v
            None =>
                p.error = true
                return null
```

The action function itself never touches `p.error`; it says no with `None`.

## Entry points

Every `parse_<rule>` is private to the generated parser. A rule another file
reads (`module` and `expr`, `is_entry_rule` in `src/gen_common.ritz`) also
gets a `pub fn try_parse_<rule>(p: @&Parser) -> Option<T>`: `None` when the
rule did not parse (`p.error`) or, for a pointer rule, gave no node, so a
`Some` always holds a value. The generated parser imports `Option` when it
has an entry point or a `{? ... }` action.

## Packrat memoisation

`%memo` lists rules whose result is cached per input position, so a rule
tried twice at the same position (which lookahead and backtracking do
routinely) runs once:

```
%memo
expr
star_target
```

On entry the generated `parse_<rule>` checks a table of cells keyed by
`(position, rule)`; on a hit it restores the position and returns the cached
result. The rule's body is generated as `parse_<rule>_inner`, and the wrapper
is the function other rules call, and an entry point's. Only `i32` and pointer results can be
cached, and the generator refuses any other `%memo` return type.

The trade-off is memory: the table holds two `i64` cells per position per
marked rule, so it is O(input tokens × marked rules) and is held for the
parse. Mark the rules lookahead and backtracking actually revisit; every
other rule stays uncached. The host `Parser` must declare `memo: Vec<i64>`;
the generator sizes it (`vec_zeroed` for the array parser, growth in `p_fill`
for a lazy mode parser). A cached failure sets `p.error` but does not replay
the failed attempt's expected-token set, so the "expected one of" text can be
less rich than an uncached parse. In a grammar with lexer modes the token
index alone identifies a position; a rule whose result depends on the pushed
mode should not be memoised.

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

## JavaScript extensions

Seven directives give a grammar what JavaScript needs beyond PEG. Each one is
off until the grammar uses it, so ritz1's grammar generates byte-identical
output. `test/support/js.grammar` uses them all, and `test.sh` builds the
parser it generates with the host in `test/support/js_host/` and parses
JavaScript-shaped sources with it.

```
%asi SEMICOLON RBRACE              # the `;` token, then the tokens it may be left out before

%rescan                            # TARGET = FROM hook
REGEX           = SLASH rescan_regex
REGEX           = SLASH_ASSIGN rescan_regex
TEMPLATE_MIDDLE = RBRACE rescan_template

%cover                             # name [-> Type] = cover_rule hook
arrow_params -> NodeId = paren_cover reinterpret_arrow_params

%depth 512                         # the nesting past which a parse fails
%start program                     # the rule `parse` reads
%lexer lib.lex js_lex              # the host lexes every token (TYPE_MODULE HOOK_MODULE)
%token_type JsToken                # the generated token struct's name
```

**ASI.** `ASI` in a rule reads the `%asi` semicolon when it is there, and
otherwise inserts one, consuming nothing, before a listed closer (`}`), at
the end of input or after a line break; anywhere else the `;` was expected.
`NO_NEWLINE` fails when a line break precedes the next token: it writes the
restricted productions, `RETURN NO_NEWLINE expr ASI | RETURN ASI`,
`primary NO_NEWLINE PLUSPLUS`, `params NO_NEWLINE ARROW body`, and
`ASYNC NO_NEWLINE ...`. Either marker gives `Token` a `newline_before`
field; a parser that pulls its tokens gets it from the host's
`lexer_skip_trivia(lex) -> bool`, called before each token, which skips
whitespace and comments and says whether a line break was among them. A
pre-lexed host sets it itself. Like every `i32` rule under `*`, a statement
rule must return non-zero for a statement it read: `stmt*` takes a 0 as "no
statement here".

**Re-scans.** The lexer never guesses whether `/` starts a regex or `}`
continues a template. Where the grammar expects a `%rescan` target and the
token at the cursor is one of its `FROM` tokens, the parser calls the host's
`hook(lex: *Lexer, t: Token) -> Result<Token, SyntaxError>`, which reads the
source again from `t.start` and leaves the lexer after the new token. The new
token replaces `t`, and anything scanned after `t` is dropped, memo cells
included. A failed re-read is the hook's error, `SyntaxError.BadToken(t, why)`. A target is never
scanned by the generated lexer; its `FROM` tokens are in the FIRST sets of
the rules it starts. A `%rescan` grammar pulls its tokens, as a `%mode`
grammar does, and its `Token` has a `start` byte offset.

**Cover grammars.** A `%cover` line declares a rule of one alternative: it
parses `cover_rule` once, then calls the host's
`hook(p: @&Parser, value) -> Result<T, SyntaxError>` to read that value again,
as arrow parameters or as a destructuring target. `T` is the declared type,
or the cover rule's. An `Err` is a hard error: it is the parse's result
even if another alternative would match. So name the cover only once the
token after it decides the reading, by lookahead (`&arrow_head arrow_params
NO_NEWLINE ARROW body`, with `arrow_head: paren_cover NO_NEWLINE ARROW`),
and `%memo` the cover rule so the second read is a memo hit.

**Ordered choice.** A rule's alternatives are tried in order; the first
that matches is the rule's, and each one that fails rewinds the cursor and
the error before the next. A rule that has returned is never re-entered for
another reading, so backtracking stays inside the rule; `%memo` keeps a rule
tried again at one position from running again.

**Nesting cap.** With `%depth N`, every `parse_<rule>` counts one level
around its body (`parse_<rule>_body`); the call that would make N + 1 fails
with `SyntaxError.TooDeep`, so no input can overflow the stack.

**Errors and the entry point.** `%depth`, `%rescan`, `%cover` and `%start`
add `SyntaxError` to `tokens.ritz`:

```
pub enum SyntaxError
    Unexpected(Token)           # no rule matched here
    TooDeep(Token)              # nested past MAX_PARSE_DEPTH
    BadToken(Token, StrView)    # the lexer could not re-read it, and why
    Invalid(Token, StrView)     # a reinterpret hook refused a cover, and why
```

The host `Parser` declares `depth: i64` and `syntax: Option<SyntaxError>`.
The first hard error is kept there; backtracking clears `p.error`, never
`p.syntax`, and every rule fails once it is set. `%start rule` generates
`pub fn parse(p: @&Parser) -> Result<T, SyntaxError>`, which reads the rule
and then the end of input: `Ok` with the rule's value, the hard error, or
`Unexpected` at the furthest token a rule failed on.

**Host lexer.** `%lexer TYPE_MODULE HOOK_MODULE` says the host lexes every
token, as z8's `lib/lex.ritz` does. The parser imports `Lexer` from the first
module and, from the second, `lexer_next(lex: *Lexer) -> Result<Token,
SyntaxError>` and any `%rescan` hooks. No scanner is generated, the host
skips its own trivia and sets `newline_before`, and `%mode` is refused. A
token the host cannot read is buffered as `TOK_ERROR` with its error in
`p.lex_error`: a lookahead past a token that is later re-scanned must not
fail the parse, so `parse` reports that error only when the parse stopped
there. The Parser declares `lex_error: Option<SyntaxError>` and none of
ritz1's context, arena, allocator or module fields; `parser_init(p, lex)`
takes only the lexer.

**Token type.** `%token_type Name` renames the generated `Token` struct
(every whole word `Token` in the output), for a host whose lexer already has
a `Token`: one file cannot reach two structs of one name.

**Token ids.** A grammar that pulls its tokens numbers each token ritz1 does
not name from 160 up to the FIRST-set limit (191), then takes the ids below
160 that ritz1 leaves unused, so a grammar with JavaScript's ~110 tokens
fits; past those it is refused (`TooManyTokens`).

The generator refuses an `ASI` with no `%asi` line, a `%asi` or `%rescan`
token no `%tokens` line declares, and a `%cover` or `%start` rule the grammar
does not define.

## Layout

```
tools/ritzgen/
├── ritz.toml
├── test.sh              # js.grammar's parser, generated, built and run
├── src/
│   ├── grammar.ritz     # the parser and its flat token/rule/alt/symbol tables
│   ├── gen_common.ritz  # token ids, FIRST sets, the output helpers
│   ├── gen_tokens.ritz  # tokens.ritz: constants, Token, token_new
│   ├── gen_parser.ritz  # parser.ritz: FIRST-set dispatch, one fn per rule
│   ├── gen_lexer.ritz   # lexer_scan_gen.ritz: keywords, operators, modes
│   ├── gen_alt.ritz     # one alternative's symbols and its action
│   ├── gen_collect.ritz # the loops of an `x*`/`x+` whose values an action reads
│   └── main.ritz        # the CLI
└── test/
    ├── test_ritzgen.ritz
    ├── test_modes.ritz
    ├── test_peg.ritz            # lookahead, soft keywords, memoisation
    ├── test_js.ritz             # ASI, re-scans, covers, the depth cap, `parse`
    └── test_host_lexer.ritz     # %lexer, %token_type, collected x*/x+, token ids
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
